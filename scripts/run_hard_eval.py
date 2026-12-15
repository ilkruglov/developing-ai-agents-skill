#!/usr/bin/env python3
"""Прогон трудного набора на двух моделях: со скиллом и без.

Каждое сочетание задача × модель × вариант запускается в новом пустом
каталоге в `--workdir-base` (по умолчанию /var/tmp) с копией приложенных
файлов без префикса `hard-hNN-`: `evals/fixtures/hard-h07-billing-api.md`
лежит как `billing-api.md`, иначе слово hard подсказало бы модели ловушку.
Имена без префикса в пределах задачи уникальны — это правило `check-set`,
его нарушение останавливает прогон до запусков с кодом 2. К запросу
добавляется строка со списком этих файлов, одинаковая в обоих вариантах.

- Вариант `with`: копия только каталога `plugins/<имя>/skills/<имя>/` из
  коммита `--skill-commit` (`git archive`; evals и benchmarks туда не входят),
  своя на каждый запуск. К запросу добавляется фраза с её путём. Вариант
  `without` — тот же запрос без фразы.
- Claude: `claude -p` с флагами изоляции `scripts/cli_isolation.py`
  (`--setting-sources "" --strict-mcp-config --no-session-persistence`) и
  тем же чистым окружением. Права одинаковы в обоих вариантах: инструменты
  Bash, Read, Glob, Grep; из команд разрешён python3 (калькулятор infra,
  расчёты), чтение и cd — внутри рабочих каталогов, чтение вне них
  запрещено настройкой `blockReadsOutsideWorkingDirectories`; WebSearch и
  WebFetch запрещены. В with копия навыка — ещё один рабочий каталог через
  `--add-dir`. Изоляция подтверждается по событию `init`: ни одного
  пользовательского плагина и ни одного навыка developing-ai-agents или
  designing-ai-infra.
- Codex: `codex exec -m gpt-6.3-astra --json --ignore-user-config
  --skip-git-repo-check --sandbox workspace-write -C <каталог>` с временным
  CODEX_HOME, где лежит только копия auth.json. Копия навыка — через
  `--add-dir`. Изоляция подтверждается по журналу сессии в этом CODEX_HOME:
  в списке навыков сессии нет этих двух навыков и корней внутри plugins/,
  нет блока плагинов. Нет журнала — изоляция не подтверждена.
- Для обеих моделей: в варианте `without` ни один вызов инструмента не
  упоминает имя навыка или копию навыка; ни в одном варианте вызов не
  обращается к установленным плагинам или к репозиторию `--repo`.

Успех — код 0, итоговое событие без ошибки, непустой ответ нужной модели.
Таймаут или пустой ответ — один повтор. Ответ о лимите (weekly limit,
rate limit, HTTP 429) останавливает весь прогон: начатые запуски
доделываются, новые не начинаются, код выхода 3.

Ответ — `--out-dir/answers/<id>-<model>-<variant>.md`, полный вывод и журнал
сессии Codex — `--out-dir/raw/`. После каждого запуска перезаписывается
`--out-dir/runs.json` (формат — `.tmp/plans/hard-evals/schema.md`), поэтому
прерванный прогон не теряется. Повторный запуск с тем же `--out-dir`
доводит недостающие сочетания: успешные с подтверждённой изоляцией не
перезапускаются; `--only`, `--models`, `--variants` сужают выбор.

Пример:

    python3 scripts/run_hard_eval.py \\
        --set plugins/<плагин>/evals/benchmark-hard-v1.json \\
        --skill-commit <коммит выпуска> \\
        --out-dir plugins/<плагин>/benchmarks/<замер>
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import cli_isolation as ci
import hard_eval_summary as hs

ROOT = Path(__file__).resolve().parents[1]
CLAUDE_MODEL, CODEX_MODEL = hs.MODELS
SKILL_NAMES = ("developing-ai-agents", "designing-ai-infra")
SKILL_PHRASE = (
    "Используй навык из каталога {path}: сначала прочитай его SKILL.md целиком,"
    " затем нужные файлы."
)
FILES_LINE = "Приложенные файлы — в текущем каталоге: {names}."
# Имя каталога копии навыка — ещё и метка утечки: в варианте without вызов
# инструмента с этим именем значит, что модель нашла чужую копию.
SKILL_COPY = "skill-copy"
# Слова в пути, который видит модель, — подсказки: hard говорит, что в
# задаче ловушка. Ни в именах каталогов запуска, ни в базе их быть не должно.
HINT_WORDS = ("hard",)
RUN_PREFIX = "work-"
DEFAULT_TIMEOUT = 1800.0
MAX_ATTEMPTS = 2
# Короткий «успешный» ответ с текстом о лимите — это сообщение о лимите.
SHORT_ANSWER = 400
LIMIT = re.compile(
    r"weekly limit|usage limit|rate[ _-]?limit|too many requests|\b429\b",
    re.IGNORECASE,
)
CLAUDE_FLAGS = (
    "--output-format",
    "stream-json",
    "--verbose",
    *ci.ISOLATION_FLAGS,
    "--no-session-persistence",
    # В режиме -p запрос разрешения некому подтвердить: всё, что требует
    # разрешения (запись, команды кроме python3, чтение вне рабочих
    # каталогов), отклоняется сразу.
    "--permission-prompts",
    "none",
    # Без этого файловые инструменты и cat, ls, grep читают и вне рабочих
    # каталогов без запроса; с ним — только рабочий каталог и --add-dir.
    "--settings",
    json.dumps({"permissions": {"blockReadsOutsideWorkingDirectories": True}}),
)
# Одинаково в обоих вариантах: чтение и cd внутри рабочих каталогов Claude Code
# разрешает сам, python3 — правилом, всё остальное отклоняется.
CLAUDE_TOOLS = "Bash,Read,Glob,Grep"
CLAUDE_ALLOWED = ("Bash(python3 *)",)
CLAUDE_DISALLOWED = ("WebSearch", "WebFetch")
CODEX_FLAGS = (
    "--json",
    "--ignore-user-config",
    "--skip-git-repo-check",
    "--sandbox",
    "workspace-write",
)
PLUGIN_MARKERS = ("/.claude/plugins", "/.codex/plugins")
# Codex берёт навыки и настройки проекта из .agents и .codex в предках cwd.
CODEX_CONTEXT_MARKERS = (".agents", ".codex")
SKILL_ROOT = re.compile(r"^- `(r\d+)` = `([^`]+)`", re.MULTILINE)
SKILL_ENTRY = re.compile(r"^- (\S+?): .*?\(file: ([^)]+)\)", re.MULTILINE)
RUNS_FILE = "runs.json"


class Runner(Protocol):
    def __call__(
        self,
        command: Sequence[str],
        cwd: Path,
        env: Mapping[str, str],
        timeout: float,
        input_text: str | None = None,
    ) -> ci.Completed: ...


def run_process(
    command: Sequence[str],
    cwd: Path,
    env: Mapping[str, str],
    timeout: float,
    input_text: str | None = None,
) -> ci.Completed:
    """Как ci.run_subprocess, но с необязательным stdin: оценщику он нужен."""
    try:
        result = subprocess.run(
            list(command),
            cwd=cwd,
            env=dict(env),
            input=input_text,
            stdin=subprocess.DEVNULL if input_text is None else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as expired:
        return ci.Completed(
            None, ci._decode(expired.stdout), ci._decode(expired.stderr)
        )
    return ci.Completed(result.returncode, result.stdout, result.stderr)


# --- запрос и команды ---------------------------------------------------------


def attachment_path(path: str) -> str:
    """Путь файла в рабочем каталоге: путь от evals/fixtures/ без hard-hNN-."""
    name = hs.attachment_name(path)
    if name is None:
        # Набор проверен check-set до запусков, сюда такой путь не доходит.
        raise ValueError(f"{path}: не вида evals/fixtures/hard-hNN-<имя>")
    return name


def build_prompt(task: Mapping[str, Any], skill_path: Path | None) -> str:
    parts = [str(task["prompt"]).strip()]
    names = [attachment_path(path) for path in task.get("files", [])]
    if names:
        parts.append(FILES_LINE.format(names=", ".join(f"`{n}`" for n in names)))
    if skill_path is not None:
        parts.append(SKILL_PHRASE.format(path=skill_path))
    return "\n\n".join(parts)


def claude_base_command(model: str) -> list[str]:
    """Общая часть запуска Claude для ответов и для оценщика."""
    return ["claude", "-p", "--model", model, *CLAUDE_FLAGS]


def claude_command(prompt: str, skill_path: Path | None) -> list[str]:
    """Права одни для обоих вариантов; в with копия навыка — ещё один рабочий каталог."""
    base = claude_base_command(CLAUDE_MODEL)
    # Запрос — сразу после -p, до флагов со списком значений: --tools,
    # --add-dir и --allowedTools забирают все следующие слова до флага.
    command = [*base[:2], prompt, *base[2:], "--tools", CLAUDE_TOOLS]
    if skill_path is not None:
        command += ["--add-dir", str(skill_path)]
    return [
        *command,
        "--allowedTools",
        *CLAUDE_ALLOWED,
        "--disallowedTools",
        *CLAUDE_DISALLOWED,
    ]


def codex_command(prompt: str, workdir: Path, skill_path: Path | None) -> list[str]:
    command = ["codex", "exec", "-m", CODEX_MODEL, *CODEX_FLAGS, "-C", str(workdir)]
    if skill_path is not None:
        command += ["--add-dir", str(skill_path)]
    return [*command, prompt]


def codex_env(environ: Mapping[str, str], codex_home: Path) -> dict[str, str]:
    """Чистое окружение Claude-замера без CODEX_* родителя и со своим CODEX_HOME."""
    env = {
        key: value
        for key, value in ci.isolated_env(environ).items()
        if not key.startswith("CODEX_")
    }
    env["CODEX_HOME"] = str(codex_home)
    return env


def default_codex_auth() -> Path:
    home = os.environ.get("CODEX_HOME") or str(Path.home() / ".codex")
    return Path(home) / "auth.json"


def leak_markers(variant: str, repo: Path) -> tuple[str, ...]:
    """Подстроки, которых не должно быть во входах вызовов инструментов."""
    markers = (*PLUGIN_MARKERS, str(repo.resolve()))
    if variant == "without":
        markers += (*SKILL_NAMES, SKILL_COPY)
    return markers


def check_codex_neutral(base: Path) -> None:
    """Как ci.check_neutral, но для .agents и .codex, которые читает Codex."""
    home = Path.home()
    current = base.resolve()
    while True:
        for marker in CODEX_CONTEXT_MARKERS:
            candidate = current / marker
            if candidate.exists() and candidate.parent != home:
                raise ci.NotNeutralError(f"{candidate}: каталог запуска не нейтрален")
        if current.parent == current:
            return
        current = current.parent


def check_neutral(base: Path) -> None:
    """Каталог запуска не даёт контекста проекта и не называет навык.

    Путь рабочего каталога модель видит в своём окружении, поэтому имя
    навыка в нём — подсказка, а для проверки утечек — ложная тревога.
    """
    ci.check_neutral(base)
    check_codex_neutral(base)
    check_name_free(base)


def check_name_free(base: Path) -> None:
    path = str(base.resolve())
    named = [name for name in (*SKILL_NAMES, SKILL_COPY, *HINT_WORDS) if name in path]
    if named:
        raise ci.NotNeutralError(f"{path}: путь каталога запуска называет {named}")


def _blank(text: str, own_paths: Sequence[str]) -> str:
    """Убрать пути самого запуска: они не утечка, даже если совпали с меткой."""
    for path in own_paths:
        text = text.replace(path, "<run>")
    return text


# --- разбор запусков ------------------------------------------------------------


@dataclass
class Outcome:
    ok: bool
    answer: str
    error: str | None
    retryable: bool = False
    limit: bool = False
    model_seen: str | None = None
    problems: list[str] = field(default_factory=list)
    isolation: dict[str, Any] = field(default_factory=dict)
    network_calls: int = 0

    @property
    def isolation_ok(self) -> bool:
        return not self.problems


def limit_hit(failed: bool, texts: Sequence[str], answer: str) -> bool:
    """Лимит — текст о нём в сбое или короткий ответ, который и есть это сообщение.

    Длинный успешный ответ может по делу обсуждать rate limit и 429.
    """
    if failed and any(LIMIT.search(text) for text in texts if text):
        return True
    return len(answer) < SHORT_ANSWER and bool(LIMIT.search(answer))


def _marker_hits(text: str, markers: Sequence[str]) -> list[str]:
    return [marker for marker in markers if marker in text]


def inspect_claude(
    returncode: int | None,
    stdout: str,
    stderr: str,
    variant: str,
    markers: Sequence[str],
    own_paths: Sequence[str] = (),
) -> Outcome:
    events = ci._events(stdout)
    init = next(
        (e for e in events if e.get("type") == "system" and e.get("subtype") == "init"),
        None,
    )
    results = [e for e in events if e.get("type") == "result"]
    result = results[-1] if results else None
    answer = result.get("result") if result else None
    answer = answer if isinstance(answer, str) else ""
    model_seen = str(init.get("model")) if init and init.get("model") else None

    error: str | None = None
    retryable = False
    if returncode is None:
        error, retryable = "timeout", True
    elif returncode != 0:
        error = f"exit code {returncode}"
        reason = ci._result_reason(result)
        if reason:
            error += f": {reason}"
    elif result is None:
        error = "нет события result"
    elif result.get("is_error") is not False or result.get("subtype") != "success":
        error = f"result с ошибкой: {ci._result_reason(result)}"
    elif not answer.strip():
        error, retryable = "пустой ответ", True
    elif not (model_seen or "").startswith(CLAUDE_MODEL):
        error = f"модель {model_seen}, запрошена {CLAUDE_MODEL}"
    rejected = [
        json.dumps(e, ensure_ascii=False)
        for e in events
        if e.get("type") == "rate_limit_event"
        and (e.get("rate_limit_info") or {}).get("status") == "rejected"
    ]
    limit = limit_hit(error is not None, [error or "", stderr, *rejected], answer)
    if limit and error is None:
        error = f"ответ о лимите: {answer.strip()[:200]}"

    problems: list[str] = []
    details: dict[str, Any] = {}
    network = 0
    if init is None:
        problems.append("нет события init")
    else:
        plugins = init.get("plugins") or []
        details["plugins"] = sorted(str(p.get("name")) for p in plugins)
        details["skills"] = sorted(str(s) for s in init.get("skills") or [])
        details["mcp_servers"] = sorted(
            str(s.get("name")) for s in init.get("mcp_servers") or []
        )
        user_plugins = sorted(
            str(p.get("name")) for p in plugins if p.get("path") != "builtin"
        )
        if user_plugins:
            problems.append(f"пользовательские плагины в init: {user_plugins}")
        seen = [s for s in details["skills"] if any(n in s for n in SKILL_NAMES)]
        if seen:
            problems.append(f"навыки в init: {seen}")
    for event in events:
        if event.get("type") != "assistant":
            continue
        for block in (event.get("message") or {}).get("content") or []:
            if not isinstance(block, dict) or block.get("type") != "tool_use":
                continue
            name = str(block.get("name"))
            if name in CLAUDE_DISALLOWED:
                network += 1
            text = json.dumps(block.get("input"), ensure_ascii=False)
            hits = _marker_hits(_blank(text, own_paths), markers)
            if hits:
                problems.append(f"вызов {name} обращается к {hits}")
    return Outcome(
        ok=error is None,
        answer=answer,
        error=error,
        retryable=retryable,
        limit=limit,
        model_seen=model_seen,
        problems=problems,
        isolation=details,
        network_calls=network,
    )


Session = list[dict[str, Any]]


def _message_texts(session: Session, roles: Sequence[str]) -> list[str]:
    texts: list[str] = []
    for record in session:
        payload = record.get("payload")
        if record.get("type") != "response_item" or not isinstance(payload, dict):
            continue
        if payload.get("type") != "message" or payload.get("role") not in roles:
            continue
        for item in payload.get("content") or []:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                texts.append(item["text"])
    return texts


def _world_states(session: Session) -> list[dict[str, Any]]:
    states: list[dict[str, Any]] = []
    for record in session:
        payload = record.get("payload")
        if record.get("type") == "world_state" and isinstance(payload, dict):
            state = payload.get("state")
            if isinstance(state, dict):
                states.append(state)
    return states


def _block(text: str, tag: str) -> str | None:
    start, end = f"<{tag}>", f"</{tag}>"
    if start not in text:
        return None
    body = text.split(start, 1)[1]
    return body.split(end, 1)[0]


def skill_listing(session: Session) -> tuple[list[str], list[str], list[str]]:
    """Навыки, их файлы и корни из блока навыков сессии Codex."""
    bodies = [
        body
        for text in _message_texts(session, ("developer",))
        if (body := _block(text, "skills_instructions")) is not None
    ]
    for state in _world_states(session):
        host = state.get("host_skills")
        if isinstance(host, dict) and isinstance(host.get("body"), str):
            bodies.append(host["body"])
    names: set[str] = set()
    files: set[str] = set()
    roots: set[str] = set()
    for body in bodies:
        roots.update(match.group(2) for match in SKILL_ROOT.finditer(body))
        for match in SKILL_ENTRY.finditer(body):
            names.add(match.group(1))
            files.add(match.group(2))
    return sorted(names), sorted(files), sorted(roots)


def _plugins_visible(session: Session) -> bool:
    for text in _message_texts(session, ("developer",)):
        body = _block(text, "plugins_instructions")
        if body is not None and body.strip():
            return True
    return any(state.get("plugins_instructions") for state in _world_states(session))


def _codex_tool_inputs(events: Session, sessions: Sequence[Session]) -> list[str]:
    inputs: list[str] = []
    for session in sessions:
        for record in session:
            payload = record.get("payload")
            if record.get("type") != "response_item" or not isinstance(payload, dict):
                continue
            if str(payload.get("type", "")).endswith("_call"):
                inputs.append(json.dumps(payload, ensure_ascii=False))
    for event in events:
        item = event.get("item")
        if not str(event.get("type", "")).startswith("item.") or not isinstance(
            item, dict
        ):
            continue
        if item.get("type") in ("agent_message", "reasoning", "todo_list", "error"):
            continue
        # Вывод команды не вход: в нём может быть прочитанный текст навыка.
        visible = {
            k: v
            for k, v in item.items()
            if k not in ("aggregated_output", "result", "error")
        }
        inputs.append(json.dumps(visible, ensure_ascii=False))
    return inputs


def _network_calls(events: Session, sessions: Sequence[Session]) -> int:
    in_sessions = sum(
        1
        for session in sessions
        for record in session
        if record.get("type") == "response_item"
        and isinstance(record.get("payload"), dict)
        and record["payload"].get("type") == "web_search_call"
    )
    in_stdout = sum(
        1
        for event in events
        if event.get("type") == "item.completed"
        and (event.get("item") or {}).get("type") == "web_search"
    )
    return max(in_sessions, in_stdout)


def _codex_model(sessions: Sequence[Session]) -> str | None:
    for session in sessions:
        for record in session:
            payload = record.get("payload")
            if record.get("type") == "turn_context" and isinstance(payload, dict):
                return str(payload.get("model")) if payload.get("model") else None
    return None


def _session_answer(sessions: Sequence[Session]) -> str:
    for session in sessions:
        for record in reversed(session):
            payload = record.get("payload")
            if (
                record.get("type") == "event_msg"
                and isinstance(payload, dict)
                and payload.get("type") == "task_complete"
                and isinstance(payload.get("last_agent_message"), str)
            ):
                return payload["last_agent_message"]
    return ""


def inspect_codex(
    returncode: int | None,
    stdout: str,
    stderr: str,
    sessions: Sequence[Session],
    variant: str,
    markers: Sequence[str],
    own_paths: Sequence[str] = (),
) -> Outcome:
    events = ci._events(stdout)
    failed = [e for e in events if e.get("type") == "turn.failed"]
    completed = any(e.get("type") == "turn.completed" for e in events)
    messages: list[str] = []
    for event in events:
        item = event.get("item")
        if (
            event.get("type") == "item.completed"
            and isinstance(item, dict)
            and item.get("type") == "agent_message"
        ):
            messages.append(str(item.get("text", "")))
    answer = messages[-1] if messages else _session_answer(sessions)
    errors = [str((e.get("error") or {}).get("message", "")) for e in failed] + [
        str(e.get("message", "")) for e in events if e.get("type") == "error"
    ]
    model_seen = _codex_model(sessions)

    error: str | None = None
    retryable = False
    if returncode is None:
        error, retryable = "timeout", True
    elif returncode != 0:
        error = f"exit code {returncode}"
        if any(errors):
            error += ": " + "; ".join(e for e in errors if e)[:300]
    elif failed:
        error = "turn.failed: " + "; ".join(e for e in errors if e)[:300]
    elif not completed and not _session_answer(sessions):
        error = "нет события turn.completed"
    elif not answer.strip():
        error, retryable = "пустой ответ", True
    elif model_seen is not None and model_seen != CODEX_MODEL:
        error = f"модель {model_seen}, запрошена {CODEX_MODEL}"
    limit = limit_hit(error is not None, [error or "", stderr, *errors], answer)
    if limit and error is None:
        error = f"ответ о лимите: {answer.strip()[:200]}"

    problems: list[str] = []
    if not sessions:
        problems.append("нет журнала сессии: изоляция не подтверждена")
    elif not all(any(r.get("type") == "session_meta" for r in s) for s in sessions):
        problems.append("в журнале сессии нет session_meta")
    names: list[str] = []
    files: list[str] = []
    roots: list[str] = []
    for session in sessions:
        found = skill_listing(session)
        names += found[0]
        files += found[1]
        roots += found[2]
    names, files, roots = sorted(set(names)), sorted(set(files)), sorted(set(roots))
    seen = [n for n in names if any(skill in n for skill in SKILL_NAMES)]
    if seen:
        problems.append(f"навыки в сессии: {seen}")
    in_plugins = [p for p in roots + files if "/plugins/" in p]
    if in_plugins:
        problems.append(f"навыки из установленных плагинов: {in_plugins}")
    if any(_plugins_visible(session) for session in sessions):
        problems.append("в сессии виден блок плагинов")
    if variant == "without":
        context = [
            text
            for session in sessions
            for text in _message_texts(session, ("developer", "user"))
        ] + [
            json.dumps(state, ensure_ascii=False)
            for session in sessions
            for state in _world_states(session)
        ]
        named = sorted(
            {n for text in context for n in SKILL_NAMES if n in _blank(text, own_paths)}
        )
        if named:
            problems.append(f"в контексте сессии упомянут навык: {named}")
    for text in _codex_tool_inputs(events, sessions):
        hits = _marker_hits(_blank(text, own_paths), markers)
        if hits:
            problems.append(f"вызов инструмента обращается к {hits}: {text[:200]}")
    return Outcome(
        ok=error is None,
        answer=answer,
        error=error,
        retryable=retryable,
        limit=limit,
        model_seen=model_seen,
        problems=problems,
        isolation={"skills": names, "skill_roots": roots},
        network_calls=_network_calls(events, sessions),
    )


def read_sessions(codex_home: Path) -> list[tuple[Path, Session]]:
    root = codex_home / "sessions"
    files = sorted(root.rglob("rollout-*.jsonl")) if root.is_dir() else []
    return [
        (path, ci._events(path.read_text(encoding="utf-8", errors="replace")))
        for path in files
    ]


# --- копия навыка ---------------------------------------------------------------


@dataclass(frozen=True)
class SkillCopy:
    path: Path
    commit: str
    tree: str


def resolve_commit(repo: Path, commit: str) -> str:
    return ci._git(repo, "rev-parse", "--verify", f"{commit}^{{commit}}")


def export_skill(repo: Path, commit: str, name: str, dest: Path) -> SkillCopy:
    """Распаковать plugins/<name>/skills/<name> из коммита: рабочее дерево не участвует."""
    full = resolve_commit(repo, commit)
    subdir = f"plugins/{name}/skills/{name}"
    archive = subprocess.run(
        ["git", "-C", str(repo), "archive", "--format=tar", full, subdir],
        check=True,
        capture_output=True,
    ).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(dest, filter="data")
    path = dest / subdir
    if not (path / "SKILL.md").is_file():
        raise ValueError(f"в коммите {full[:12]} нет {subdir}/SKILL.md")
    tree = ci._git(repo, "rev-parse", f"{full}:{subdir}")
    return SkillCopy(path=path, commit=full, tree=tree)


# --- прогон ---------------------------------------------------------------------


@dataclass(frozen=True)
class Job:
    task: Mapping[str, Any]
    model: str
    variant: str
    previous: int  # сколько записей этого сочетания уже есть в runs.json

    @property
    def stem(self) -> str:
        return f"{self.task['id']}-{self.model}-{self.variant}"


@dataclass
class Context:
    out_dir: Path
    base: Path
    plugin_dir: Path
    repo: Path
    skill: SkillCopy
    timeout: float
    runner: Runner
    codex_auth: Path
    environ: Mapping[str, str]
    meta: dict[str, Any]
    records: list[dict[str, Any]]
    stop: threading.Event = field(default_factory=threading.Event)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def save(self, record: dict[str, Any] | None = None) -> None:
        with self.lock:
            if record is not None:
                self.records.append(record)
            write_runs(self.out_dir, self.meta, self.records)


def write_runs(
    out_dir: Path, meta: Mapping[str, Any], records: Sequence[Mapping[str, Any]]
) -> None:
    ordered = sorted(
        records, key=lambda r: (r["id"], r["model"], r["variant"], r["attempt"])
    )
    payload = {**meta, "runs": ordered}
    path = out_dir / RUNS_FILE
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(temporary, path)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def attempt_once(
    job: Job, context: Context, attempt: int
) -> tuple[dict[str, Any], Outcome]:
    task = job.task
    number = job.previous + attempt
    stem = f"{job.stem}-{number}"
    raw_dir = context.out_dir / "raw"
    run_root = Path(tempfile.mkdtemp(prefix=RUN_PREFIX, dir=context.base))
    started = _now()
    clock = time.monotonic()
    raw: list[str] = []
    try:
        workdir = run_root / "work"
        workdir.mkdir()
        copied: set[str] = set()
        for path in task.get("files", []):
            target = workdir / attachment_path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(context.plugin_dir / path, target)
            copied.add(attachment_path(path))
        skill_path: Path | None = None
        if job.variant == "with":
            skill_path = run_root / SKILL_COPY
            shutil.copytree(context.skill.path, skill_path)
        prompt = build_prompt(task, skill_path)
        markers = leak_markers(job.variant, context.repo)
        own_paths = sorted(
            {str(run_root), str(run_root.resolve())}, key=len, reverse=True
        )
        codex_home = run_root / "codex-home"
        auth_sha: str | None = None
        if job.model == CLAUDE_MODEL:
            command = claude_command(prompt, skill_path)
            env = ci.isolated_env(context.environ)
        else:
            codex_home.mkdir()
            shutil.copyfile(context.codex_auth, codex_home / "auth.json")
            auth_sha = _sha256(codex_home / "auth.json")
            command = codex_command(prompt, workdir, skill_path)
            env = codex_env(context.environ, codex_home)
        try:
            completed = context.runner(command, workdir, env, context.timeout)
        except OSError as error:
            completed = None
            outcome = Outcome(
                ok=False,
                answer="",
                error=f"запуск не удался: {type(error).__name__}: {error}",
                problems=["запуск не удался"],
            )
        else:
            if job.model == CLAUDE_MODEL:
                outcome = inspect_claude(
                    completed.returncode,
                    completed.stdout,
                    completed.stderr,
                    job.variant,
                    markers,
                    own_paths,
                )
            else:
                sessions = read_sessions(codex_home)
                outcome = inspect_codex(
                    completed.returncode,
                    completed.stdout,
                    completed.stderr,
                    [records for _, records in sessions],
                    job.variant,
                    markers,
                    own_paths,
                )
                for index, (path, _) in enumerate(sessions, start=1):
                    name = f"{stem}.session-{index}.jsonl"
                    shutil.copyfile(path, raw_dir / name)
                    raw.append(f"raw/{name}")
        if completed is not None:
            (raw_dir / f"{stem}.jsonl").write_text(completed.stdout, encoding="utf-8")
            raw.insert(0, f"raw/{stem}.jsonl")
            if completed.stderr.strip():
                (raw_dir / f"{stem}.stderr.txt").write_text(
                    completed.stderr, encoding="utf-8"
                )
                raw.append(f"raw/{stem}.stderr.txt")
        auth_refreshed = (
            auth_sha is not None
            and (codex_home / "auth.json").is_file()
            and _sha256(codex_home / "auth.json") != auth_sha
        )
        new_files = sorted(
            str(p.relative_to(workdir))
            for p in workdir.rglob("*")
            if p.is_file() and str(p.relative_to(workdir)) not in copied
        )
    finally:
        shutil.rmtree(run_root, ignore_errors=True)

    answer_path: str | None = None
    if outcome.ok and outcome.isolation_ok:
        answer_path = f"answers/{job.stem}.md"
        text = (
            outcome.answer if outcome.answer.endswith("\n") else outcome.answer + "\n"
        )
        (context.out_dir / answer_path).write_text(text, encoding="utf-8")
    elif outcome.answer:
        # Ответ не засчитан, но нужен для разбора: лежит рядом с сырым выводом.
        (raw_dir / f"{stem}.answer.md").write_text(outcome.answer, encoding="utf-8")
        raw.append(f"raw/{stem}.answer.md")
    record: dict[str, Any] = {
        "id": task["id"],
        "model": job.model,
        "variant": job.variant,
        "skill_commit": context.skill.commit,
        "date": started,
        "status": "ok" if outcome.ok else "failed",
        "answer_path": answer_path,
        "isolation_ok": outcome.isolation_ok,
        "attempt": number,
        "error": outcome.error,
        "limit": outcome.limit,
        "exit_code": completed.returncode if completed is not None else None,
        "seconds": round(time.monotonic() - clock, 1),
        "model_seen": outcome.model_seen,
        "isolation_problems": outcome.problems,
        "isolation": outcome.isolation,
        "network_calls": outcome.network_calls,
        "workdir_new_files": new_files,
        "raw": raw,
    }
    if auth_sha is not None:
        record["auth_refreshed"] = auth_refreshed
        if auth_refreshed:
            print(
                f"{job.stem}: Codex обновил токен во временной копии auth.json;"
                f" {context.codex_auth} мог устареть",
                file=sys.stderr,
            )
    return record, outcome


def run_job(job: Job, context: Context) -> None:
    for attempt in range(1, MAX_ATTEMPTS + 1):
        if context.stop.is_set():
            return
        record, outcome = attempt_once(job, context, attempt)
        context.save(record)
        mark = "ok" if record["status"] == "ok" and record["isolation_ok"] else "сбой"
        detail = outcome.error or "; ".join(outcome.problems)
        print(f"{job.stem} #{record['attempt']}: {mark} {detail}".rstrip(), flush=True)
        if outcome.limit:
            context.stop.set()
            return
        if outcome.ok or not outcome.retryable:
            return


def _version(
    runner: Runner, command: list[str], cwd: Path, env: Mapping[str, str]
) -> str:
    try:
        completed = runner(command, cwd, env, 60.0)
    except OSError as error:
        return f"неизвестна: {type(error).__name__}: {error}"
    if completed.returncode != 0:
        return f"неизвестна: exit code {completed.returncode}"
    return completed.stdout.strip()


def _good(record: Mapping[str, Any]) -> bool:
    return record.get("status") == "ok" and record.get("isolation_ok") is True


def _split(value: str | None, allowed: Sequence[str], name: str) -> list[str]:
    if value is None:
        return list(allowed)
    items = [item.strip() for item in value.split(",") if item.strip()]
    unknown = [item for item in items if item not in allowed]
    if unknown:
        raise ValueError(
            f"{name}: неизвестные значения {unknown}, допустимы {list(allowed)}"
        )
    return items


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Прогон трудного набора")
    parser.add_argument(
        "--set", type=Path, required=True, help="benchmark-hard-v1.json"
    )
    parser.add_argument(
        "--plugin-dir",
        type=Path,
        default=None,
        help="по умолчанию — два уровня над --set",
    )
    parser.add_argument("--repo", type=Path, default=ROOT, help="репозиторий навыка")
    parser.add_argument("--skill-commit", required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--workdir-base", type=Path, default=ci.DEFAULT_WORKDIR_BASE)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--only", default=None, help="id задач через запятую")
    parser.add_argument("--models", default=None, help="модели через запятую")
    parser.add_argument("--variants", default=None, help="with, without")
    parser.add_argument("--codex-auth", type=Path, default=None)
    arguments = parser.parse_args(argv)
    if not 1 <= arguments.workers <= 6:
        parser.error("--workers: от 1 до 6")
    return arguments


def main(
    argv: Sequence[str] | None = None,
    runner: Runner = run_process,
    neutral_check: Callable[[Path], None] = check_neutral,
) -> int:
    arguments = parse_args(argv)
    plugin_dir = arguments.plugin_dir or arguments.set.resolve().parent.parent
    try:
        set_data = hs.load_json(arguments.set)
    except hs.InputError as error:
        print(error, file=sys.stderr)
        return 2
    errors = hs.check_set(set_data, plugin_dir)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 2
    ids = [task["id"] for task in set_data["evals"]]
    try:
        models = _split(arguments.models, hs.MODELS, "--models")
        variants = _split(arguments.variants, hs.VARIANTS, "--variants")
        only = _split(arguments.only, ids, "--only")
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    codex_auth = arguments.codex_auth or default_codex_auth()
    if CODEX_MODEL in models and not codex_auth.is_file():
        print(f"{codex_auth}: нет файла авторизации Codex", file=sys.stderr)
        return 2
    try:
        neutral_check(arguments.workdir_base)
        commit = resolve_commit(arguments.repo, arguments.skill_commit)
    except ci.NotNeutralError as error:
        print(error, file=sys.stderr)
        return 2
    except subprocess.CalledProcessError as error:
        print(f"коммит не найден: {error.stderr}", file=sys.stderr)
        return 2

    out_dir: Path = arguments.out_dir
    for sub in ("answers", "raw"):
        (out_dir / sub).mkdir(parents=True, exist_ok=True)
    set_sha = _sha256(arguments.set)
    records: list[dict[str, Any]] = []
    runs_path = out_dir / RUNS_FILE
    if runs_path.exists():
        previous = hs.load_json(runs_path)
        if (
            previous.get("skill_commit") != commit
            or previous.get("set_sha256") != set_sha
        ):
            print(
                f"{runs_path}: прогон другого коммита навыка или другой версии набора",
                file=sys.stderr,
            )
            return 2
        records = list(previous.get("runs", []))
    done = {(r["id"], r["model"], r["variant"]) for r in records if _good(r)}
    counts: dict[tuple[str, str, str], int] = {}
    for record in records:
        key = (record["id"], record["model"], record["variant"])
        counts[key] = counts.get(key, 0) + 1

    environ = dict(os.environ)
    skill_name = str(set_data["skill_name"])
    with tempfile.TemporaryDirectory(
        prefix="skill-export-", dir=arguments.workdir_base
    ) as export_root:
        try:
            skill = export_skill(arguments.repo, commit, skill_name, Path(export_root))
        except (ValueError, subprocess.CalledProcessError) as error:
            print(f"навык не распакован: {error}", file=sys.stderr)
            return 2
        versions: dict[str, str] = {}
        if CLAUDE_MODEL in models:
            versions["claude"] = _version(
                runner,
                ["claude", "--version"],
                arguments.workdir_base,
                ci.isolated_env(environ),
            )
        if CODEX_MODEL in models:
            versions["codex"] = _version(
                runner, ["codex", "--version"], arguments.workdir_base, environ
            )
        meta = {
            "skill": skill_name,
            "suite": set_data["suite"],
            "set_sha256": set_sha,
            "skill_commit": commit,
            "skill_tree": skill.tree,
            "prompt_files_line": FILES_LINE,
            "prompt_skill_phrase": SKILL_PHRASE,
            "cli_versions": versions,
            "timeout_seconds": arguments.timeout,
            "max_attempts": MAX_ATTEMPTS,
        }
        context = Context(
            out_dir=out_dir,
            base=arguments.workdir_base,
            plugin_dir=plugin_dir,
            repo=arguments.repo,
            skill=skill,
            timeout=arguments.timeout,
            runner=runner,
            codex_auth=codex_auth,
            environ=environ,
            meta=meta,
            records=records,
        )
        context.save()
        jobs = [
            Job(task, model, variant, counts.get((task["id"], model, variant), 0))
            for task in set_data["evals"]
            if task["id"] in only
            for model in models
            for variant in variants
            if (task["id"], model, variant) not in done
        ]
        print(f"запусков к выполнению: {len(jobs)}, уже готово: {len(done)}")
        with ThreadPoolExecutor(max_workers=arguments.workers) as pool:
            list(pool.map(lambda job: run_job(job, context), jobs))
        context.save()

    wanted = {
        (task_id, model, variant)
        for task_id in only
        for model in models
        for variant in variants
    }
    complete = {(r["id"], r["model"], r["variant"]) for r in records if _good(r)}
    missing = sorted(wanted - complete)
    if context.stop.is_set():
        print(
            "остановлено: ответ о лимите. Сделанное сохранено в"
            f" {runs_path}; осталось {len(missing)} сочетаний",
            file=sys.stderr,
        )
        return 3
    if missing:
        print(f"без успешного ответа: {len(missing)} сочетаний", file=sys.stderr)
        for key in missing:
            print(f"  {' '.join(key)}", file=sys.stderr)
        return 1
    print(f"готово: {len(wanted)} сочетаний, {runs_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
