#!/usr/bin/env python3
"""Измерить, включается ли skill-кандидат на запросах trigger-набора.

Кандидат берётся из коммита (`git archive`), а не из установленного плагина:
иначе замер показывает установленную версию. Рядом подаётся соседний плагин
designing-ai-infra — описания двух скиллов делят запросы между собой.

Изоляция проверена опытом на Claude Code 2.1.332:
- `--setting-sources ""` не грузит пользовательские настройки: ни
  установленные плагины, ни ~/.claude/CLAUDE.md;
- `--strict-mcp-config` убирает MCP-серверы, в том числе коннекторы claude.ai;
- `--plugin-dir` подаёт только кандидата и соседа;
- `--safe-mode` не подходит: он гасит и скиллы из `--plugin-dir`;
- переменные `CLAUDE*` родительской сессии (например CLAUDE_EFFORT) и
  SLASH_COMMAND_TOOL_CHAR_BUDGET убираются; авторизация, провайдер, каталог
  настроек и сеть (прокси) остаются;
- каждый запуск идёт в новом пустом каталоге вне git-репозитория и без
  CLAUDE.md: путь и git status каталога тоже подсказывают модели.

Засчитывается только успешный запуск: код 0 и событие `result` без ошибки.
Сбой повторяется не больше двух раз; пограничные запросы — три успешных
запуска, итог по большинству. Код выхода 1, если гейт не пройден.

Пример:

    python3 scripts/measure_triggering.py --candidate HEAD \\
        --neighbor-repo ../designing-ai-infra-skill --neighbor-commit main \\
        --output .tmp/trigger.json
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
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
# Хеш берётся при загрузке: файл могут поправить, пока идёт долгий замер,
# а в результат должен попасть код, который на самом деле работал.
SCRIPT_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
SKILL_ID = "developing-ai-agents"
NEIGHBOR_ID = "designing-ai-infra"
TRIGGER_NAMES = frozenset({SKILL_ID, f"{SKILL_ID}:{SKILL_ID}"})
# Запрос без чтения файлов укладывается в 30-60 с; запас — на случай, когда
# Claude после вызова скилла успевает поработать несколько шагов.
QUERY_TIMEOUT = 420.0
MAX_RETRIES = 2
BORDERLINE_RUNS = 3
DEFAULT_WORKDIR_BASE = Path("/var/tmp")
# Файлы и каталоги, которые Claude Code подхватывает из рабочего каталога и
# его предков: инструкции проекта, настройки, git status.
CONTEXT_MARKERS = (".git", "CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", ".claude")
ISOLATION_FLAGS = ("--setting-sources", "", "--strict-mcp-config")
SESSION_ENV_PREFIXES = ("CLAUDE", "CODEX_COMPANION")
# Авторизация, провайдер и каталог настроек — семействами, а не перечнем:
# у Claude Code таких переменных больше, и новые появляются с версиями.
KEEP_ENV = re.compile(
    r"CLAUDE_CODE_USE_\w+"
    r"|CLAUDE_CODE_SKIP_\w+_AUTH"
    r"|CLAUDE_CODE_CLIENT_\w+"
    r"|CLAUDE_CODE_OAUTH_\w+"
    r"|CLAUDE_CONFIG_DIR"
)
BEHAVIOR_ENV = frozenset({"SLASH_COMMAND_TOOL_CHAR_BUDGET"})
# id идёт в имя файла сырого вывода, поэтому только безопасные символы.
QUERY_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
QUERY_FIELDS: dict[str, type] = {
    "id": str,
    "query": str,
    "should_trigger": bool,
    "reason": str,
    "borderline": bool,
    "group": str,
}


class EvalSetError(ValueError):
    pass


class NotNeutralError(RuntimeError):
    pass


@dataclass(frozen=True)
class Query:
    id: str
    query: str
    should_trigger: bool
    reason: str
    borderline: bool
    group: str


@dataclass(frozen=True)
class Completed:
    """Итог процесса; returncode None — процесс убит по таймауту."""

    returncode: int | None
    stdout: str
    stderr: str


Runner = Callable[[Sequence[str], Path, Mapping[str, str], float], Completed]


@dataclass
class Attempt:
    ok: bool
    triggered: bool | None
    skills: list[str]
    exit_code: int | None
    error: str | None = None
    model: str | None = None
    seconds: float = 0.0
    leftovers: list[str] = field(default_factory=list)
    workdir_kept: str | None = None
    raw: str | None = None
    # Встроенные и пользовательские скиллы без пространства имён: изоляция их
    # не запрещает, но список сохраняется, чтобы его можно было проверить.
    unnamespaced_skills: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PluginInfo:
    path: Path
    source: str
    commit: str | None
    version: str | None
    # Весь блок frontmatter SKILL.md как есть: замер его не разбирает, а
    # форму description проверяет scripts/validate.py.
    frontmatter: str
    frontmatter_sha256: str
    # Хеш дерева skills/<name> в git: связывает замер с любым коммитом, где
    # скилл тот же, даже если рядом поменялись benchmarks или evals.
    skill_tree: str | None = None

    def to_json(self) -> dict[str, object]:
        """Без временного пути распаковки: он не нужен после замера."""
        data = asdict(self)
        del data["path"]
        return data


def run_subprocess(
    command: Sequence[str], cwd: Path, env: Mapping[str, str], timeout: float
) -> Completed:
    try:
        result = subprocess.run(
            list(command),
            cwd=cwd,
            env=dict(env),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as expired:
        # Частичный вывод нужен для разбора: что модель успела сделать.
        # В TimeoutExpired он приходит байтами даже при text=True.
        return Completed(None, _decode(expired.stdout), _decode(expired.stderr))
    return Completed(result.returncode, result.stdout, result.stderr)


def _decode(data: bytes | str | None) -> str:
    if isinstance(data, bytes):
        return data.decode("utf-8", errors="replace")
    return data or ""


def load_eval_set(path: Path) -> list[Query]:
    data = json.loads(path.read_text(encoding="utf-8"))
    raw = data.get("queries") if isinstance(data, dict) else None
    if not isinstance(raw, list) or not raw:
        raise EvalSetError(f"{path}: нет списка queries")
    queries: list[Query] = []
    seen: set[str] = set()
    for index, entry in enumerate(raw):
        if not isinstance(entry, dict):
            raise EvalSetError(f"{path}: запрос {index} — не объект")
        for name, kind in QUERY_FIELDS.items():
            if not isinstance(entry.get(name), kind):
                raise EvalSetError(
                    f"{path}: запрос {index}: поле {name} должно быть {kind.__name__}"
                )
        if not QUERY_ID.fullmatch(entry["id"]):
            raise EvalSetError(
                f"{path}: запрос {index}: id {entry['id']!r} — от 1 до 64 знаков:"
                " латиница, цифры, _ и -"
            )
        if entry["id"] in seen:
            raise EvalSetError(f"{path}: повтор id {entry['id']}")
        seen.add(entry["id"])
        queries.append(Query(**{name: entry[name] for name in QUERY_FIELDS}))
    return queries


def isolated_env(environ: Mapping[str, str]) -> dict[str, str]:
    """Убрать переменные родительской сессии и те, что меняют поведение.

    Переменные `CLAUDE*` и `CODEX_COMPANION*` — это сессия, из которой идёт
    замер (CLAUDECODE, CLAUDE_CODE_SESSION_ID, CLAUDE_EFFORT и т. п.).
    Исключение — авторизация, провайдер и каталог настроек: без них запуск
    не авторизуется или уходит не к тому провайдеру. Бюджет списка скиллов
    убирается отдельно: малый бюджет режет описания, а имена в init остаются.
    """
    return {
        key: value
        for key, value in environ.items()
        if KEEP_ENV.fullmatch(key)
        or not (key.startswith(SESSION_ENV_PREFIXES) or key in BEHAVIOR_ENV)
    }


def build_command(
    query: str, plugin_dirs: Sequence[Path], model: str | None
) -> list[str]:
    command = [
        "claude",
        "-p",
        query,
        "--output-format",
        "stream-json",
        "--verbose",
        *ISOLATION_FLAGS,
        "--no-session-persistence",
    ]
    for directory in plugin_dirs:
        command += ["--plugin-dir", str(directory)]
    if model:
        command += ["--model", model]
    return command


def check_neutral(base: Path, stop: Path | None = None) -> None:
    """Убедиться, что ни каталог, ни его предки не дают Claude контекста проекта."""
    home_claude = Path.home() / ".claude"
    current = base.resolve()
    limit = stop.resolve() if stop else None
    while True:
        for marker in CONTEXT_MARKERS:
            candidate = current / marker
            if candidate.exists() and candidate != home_claude:
                raise NotNeutralError(f"{candidate}: каталог запуска не нейтрален")
        if current == limit or current.parent == current:
            return
        current = current.parent


def _events(stdout: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    # Только по \n: splitlines() режет и по U+2028, U+2029, \x85 внутри строк JSON.
    for line in stdout.split("\n"):
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def _isolation_error(
    init: Mapping[str, Any] | None, expected: Mapping[str, Path]
) -> str | None:
    if init is None:
        return "isolation: нет события init"
    loaded = {
        plugin.get("name"): str(Path(str(plugin.get("path"))).resolve())
        for plugin in init.get("plugins", [])
        if plugin.get("path") != "builtin"
    }
    wanted = {name: str(path.resolve()) for name, path in expected.items()}
    if loaded != wanted:
        return f"isolation: загружены плагины {loaded}, ожидались {wanted}"
    namespaced = {skill for skill in init.get("skills", []) if ":" in skill}
    wanted_skills = {f"{name}:{name}" for name in expected}
    if namespaced != wanted_skills:
        extra = sorted(namespaced - wanted_skills)
        missing = sorted(wanted_skills - namespaced)
        return f"isolation: лишние скиллы {extra}, нет скиллов {missing}"
    return None


def inspect_run(
    returncode: int | None, stdout: str, expected_plugins: Mapping[str, Path]
) -> Attempt:
    """Разобрать вывод stream-json одного запуска."""
    events = _events(stdout)
    init = next(
        (e for e in events if e.get("type") == "system" and e.get("subtype") == "init"),
        None,
    )
    skills: list[str] = []
    for event in events:
        if event.get("type") != "assistant":
            continue
        for block in event.get("message", {}).get("content", []):
            if block.get("type") == "tool_use" and block.get("name") == "Skill":
                skills.append(str(block.get("input", {}).get("skill", "")))
    model = init.get("model") if init else None
    unnamespaced = sorted(
        str(skill) for skill in (init or {}).get("skills", []) if ":" not in skill
    )
    result = next((e for e in events if e.get("type") == "result"), None)

    error: str | None
    if returncode is None:
        error = "timeout"
    elif returncode != 0:
        error = f"exit code {returncode}"
        reason = _result_reason(result)
        if reason:
            error += f": {reason}"
    elif result is None:
        error = "нет события result"
    elif result.get("is_error") is not False or result.get("subtype") != "success":
        error = f"result с ошибкой: {_result_reason(result)}"
    else:
        error = _isolation_error(init, expected_plugins)

    if error:
        return Attempt(
            ok=False,
            triggered=None,
            skills=skills,
            exit_code=returncode,
            error=error,
            model=model,
            unnamespaced_skills=unnamespaced,
        )
    return Attempt(
        ok=True,
        triggered=any(name in TRIGGER_NAMES for name in skills),
        skills=skills,
        exit_code=returncode,
        model=model,
        unnamespaced_skills=unnamespaced,
    )


def _result_reason(result: Mapping[str, Any] | None) -> str:
    """Текст причины из события result: поле result и массив errors."""
    if result is None:
        return ""
    parts = [str(result["result"])] if result.get("result") else []
    errors = result.get("errors")
    if isinstance(errors, list):
        parts += [str(error) for error in errors]
    return "; ".join(parts)[:300]


def run_slot(attempt: Callable[[], Attempt], max_retries: int) -> list[Attempt]:
    """Запускать до первого успеха; сбой повторяется не больше max_retries раз."""
    attempts: list[Attempt] = []
    for _ in range(1 + max_retries):
        outcome = attempt()
        attempts.append(outcome)
        if outcome.ok:
            break
    return attempts


def runs_required(query: Query) -> int:
    return BORDERLINE_RUNS if query.borderline else 1


def query_result(query: Query, slots: list[list[Attempt]]) -> dict[str, Any]:
    outcomes = [attempt.triggered for slot in slots for attempt in slot if attempt.ok]
    complete = all(any(attempt.ok for attempt in slot) for slot in slots)
    triggered: bool | None = None
    if complete:
        triggered = sum(1 for o in outcomes if o) * 2 > len(outcomes)
    return {
        "id": query.id,
        "query": query.query,
        "should_trigger": query.should_trigger,
        "borderline": query.borderline,
        "group": query.group,
        "reason": query.reason,
        "runs_required": len(slots),
        "outcomes": outcomes,
        "failed_attempts": sum(1 for slot in slots for a in slot if not a.ok),
        "complete": complete,
        "triggered": triggered,
        "pass": None if triggered is None else triggered == query.should_trigger,
        "attempts": [[asdict(attempt) for attempt in slot] for slot in slots],
    }


def summarize(
    results: Sequence[Mapping[str, Any]],
    min_positive: int,
    max_negative: int,
    *,
    set_sizes: tuple[int, int],
    filtered: bool = False,
) -> dict[str, Any]:
    """Свести исходы; set_sizes — число нужных и лишних запросов во всём наборе.

    Гейт проходит только полный прогон набора: иначе, например, `--limit 25`
    на наборе, где сначала идут 25 нужных, даёт 25/25 и 0/0 лишних.
    """
    positive = [r for r in results if r["should_trigger"]]
    negative = [r for r in results if not r["should_trigger"]]
    positive_hits = sum(1 for r in positive if r["triggered"] is True)
    negative_hits = sum(1 for r in negative if r["triggered"] is True)
    incomplete = [r["id"] for r in results if not r["complete"]]
    failures: list[str] = []
    if filtered:
        failures.append("partial run: набор отфильтрован --ids или --limit")
    if (len(positive), len(negative)) != set_sizes:
        failures.append(
            f"partial run: прогнано {len(positive)}/{len(negative)} запросов,"
            f" в наборе {set_sizes[0]}/{set_sizes[1]}"
        )
    if incomplete:
        failures.append(f"без успешного запуска: {', '.join(incomplete)}")
    if positive_hits < min_positive:
        failures.append(f"нужные {positive_hits} < {min_positive}")
    if negative_hits > max_negative:
        failures.append(f"лишние {negative_hits} > {max_negative}")
    leftover_dirs = [
        attempt["workdir_kept"]
        for r in results
        for slot in r["attempts"]
        for attempt in slot
        if attempt["workdir_kept"]
    ]
    return {
        "positive": {"triggered": positive_hits, "total": len(positive)},
        "negative": {"triggered": negative_hits, "total": len(negative)},
        "failed_attempts": sum(r["failed_attempts"] for r in results),
        "incomplete": incomplete,
        "misses": [r["id"] for r in positive if r["triggered"] is False],
        "false_triggers": [r["id"] for r in negative if r["triggered"] is True],
        "borderline_split": [
            r["id"] for r in results if r["borderline"] and len(set(r["outcomes"])) > 1
        ],
        "leftover_dirs": leftover_dirs,
        "min_positive": min_positive,
        "max_negative": max_negative,
        "set_sizes": list(set_sizes),
        "gate_failures": failures,
        "gate_passed": not failures,
    }


def _git(repo: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *arguments],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _describe(
    path: Path,
    name: str,
    source: str,
    commit: str | None,
    skill_tree: str | None = None,
) -> PluginInfo:
    manifest = json.loads(
        (path / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
    )
    skill_md = (path / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
    block = frontmatter_block(skill_md)
    return PluginInfo(
        path=path,
        source=source,
        commit=commit,
        version=manifest.get("version"),
        frontmatter=block,
        frontmatter_sha256=hashlib.sha256(block.encode("utf-8")).hexdigest(),
        skill_tree=skill_tree,
    )


def frontmatter_block(text: str) -> str:
    """Строки между первыми двумя строками «---», соединённые через \\n."""
    lines = text.splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        raise ValueError("SKILL.md без frontmatter между двумя строками ---")
    return "\n".join(lines[1 : lines.index("---", 1)])


def export_plugin(repo: Path, commit: str, name: str, dest: Path) -> PluginInfo:
    """Распаковать plugins/<name> из коммита — рабочее дерево не участвует."""
    full = _git(repo, "rev-parse", "--verify", f"{commit}^{{commit}}")
    subdir = f"plugins/{name}"
    archive = subprocess.run(
        ["git", "-C", str(repo), "archive", "--format=tar", full, subdir],
        check=True,
        capture_output=True,
    ).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(dest, filter="data")
    tree = _git(repo, "rev-parse", f"{full}:{subdir}/skills/{name}")
    return _describe(dest / subdir, name, f"{_repo_name(repo)}@{full}", full, tree)


def _repo_name(repo: Path) -> str:
    """Имя репозитория, а не каталога рабочей копии: у worktree они разные."""
    common = Path(_git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    if common.name == ".git":
        return common.parent.name
    return common.name.removesuffix(".git")


def plugin_from_dir(path: Path, name: str) -> PluginInfo:
    commit: str | None = None
    try:
        commit = _git(path, "rev-parse", "HEAD")
        if _git(path, "status", "--porcelain", "--", "."):
            commit += "+dirty"
    except (subprocess.CalledProcessError, FileNotFoundError):
        commit = None
    return _describe(path.resolve(), name, path.resolve().name, commit)


def _attempt_once(
    query: Query,
    plugins: Mapping[str, Path],
    model: str | None,
    base: Path,
    env: Mapping[str, str],
    runner: Runner,
    raw_dir: Path | None = None,
) -> Attempt:
    workdir = Path(tempfile.mkdtemp(dir=base))
    command = build_command(query.query, list(plugins.values()), model)
    started = time.monotonic()
    try:
        completed = runner(command, workdir, env, QUERY_TIMEOUT)
    except OSError as error:
        # Процесс не запустился: это сбой попытки, а не всего замера.
        completed = Completed(None, "", "")
        attempt = Attempt(
            ok=False,
            triggered=None,
            skills=[],
            exit_code=None,
            error=f"запуск не удался: {type(error).__name__}: {error}",
        )
    else:
        attempt = inspect_run(completed.returncode, completed.stdout, plugins)
    attempt.seconds = round(time.monotonic() - started, 1)
    if not attempt.ok and completed.stderr:
        attempt.error = f"{attempt.error}; stderr: {completed.stderr.strip()[:300]}"
    if raw_dir is not None:
        # Полный вывод нужен для разбора промахов: что модель сделала вместо
        # вызова скилла. Имя каталога запуска уникально и связывает файл с попыткой.
        attempt.raw = f"{query.id}-{workdir.name}.jsonl"
        (raw_dir / attempt.raw).write_text(completed.stdout, encoding="utf-8")
    attempt.leftovers = sorted(
        str(p.relative_to(workdir)) for p in workdir.rglob("*") if p.is_file()
    )
    if attempt.leftovers:
        attempt.workdir_kept = str(workdir)
    else:
        shutil.rmtree(workdir)
    return attempt


def _claude_version(runner: Runner, cwd: Path, env: Mapping[str, str]) -> str:
    """Версия CLI; при сбое — причина, а не случайный stdout."""
    try:
        completed = runner(["claude", "--version"], cwd, env, 60.0)
    except OSError as error:
        return f"неизвестна: {type(error).__name__}: {error}"
    if completed.returncode is None:
        return "неизвестна: timeout"
    if completed.returncode != 0:
        detail = completed.stderr.strip()[:200]
        return f"неизвестна: exit code {completed.returncode}: {detail}"
    return completed.stdout.strip()


def _relative(path: Path, root: Path) -> str:
    resolved = path.resolve()
    if resolved.is_relative_to(root.resolve()):
        return str(resolved.relative_to(root.resolve()))
    return str(path)


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Measure skill triggering")
    parser.add_argument("--repo", type=Path, default=ROOT)
    parser.add_argument("--candidate", required=True, help="коммит кандидата")
    neighbor = parser.add_mutually_exclusive_group(required=True)
    neighbor.add_argument("--neighbor-dir", type=Path)
    neighbor.add_argument("--neighbor-repo", type=Path)
    parser.add_argument("--neighbor-commit", default=None)
    parser.add_argument(
        "--eval-set",
        type=Path,
        default=ROOT / "plugins/developing-ai-agents/evals/trigger-evals.json",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workdir-base", type=Path, default=DEFAULT_WORKDIR_BASE)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--model", default=None)
    parser.add_argument("--ids", default=None, help="id через запятую")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument(
        "--raw-dir", type=Path, default=None, help="сохранить вывод каждого запуска"
    )
    parser.add_argument("--min-positive", type=int, default=23)
    parser.add_argument("--max-negative", type=int, default=1)
    arguments = parser.parse_args(argv)
    if arguments.neighbor_repo and not arguments.neighbor_commit:
        parser.error("--neighbor-repo требует --neighbor-commit")
    if arguments.neighbor_dir is not None and arguments.neighbor_commit is not None:
        parser.error("--neighbor-commit не сочетается с --neighbor-dir")
    if not 1 <= arguments.workers <= 6:
        parser.error("--workers: от 1 до 6")
    return arguments


def main(
    argv: Sequence[str] | None = None,
    runner: Runner = run_subprocess,
    neutral_check: Callable[[Path], None] = check_neutral,
) -> int:
    arguments = parse_args(argv)
    try:
        queries = load_eval_set(arguments.eval_set)
        neutral_check(arguments.workdir_base)
    except (EvalSetError, NotNeutralError) as error:
        print(error, file=sys.stderr)
        return 2
    set_sizes = (
        sum(1 for q in queries if q.should_trigger),
        sum(1 for q in queries if not q.should_trigger),
    )
    # Любой заданный фильтр — частичный прогон, даже `--limit 0` и `--ids ''`.
    filtered = arguments.ids is not None or arguments.limit is not None
    if arguments.ids is not None:
        wanted = set(arguments.ids.split(","))
        queries = [q for q in queries if q.id in wanted]
    if arguments.limit is not None:
        queries = queries[: arguments.limit]

    eval_sha = hashlib.sha256(arguments.eval_set.read_bytes()).hexdigest()
    env = isolated_env(os.environ)
    if arguments.raw_dir:
        arguments.raw_dir.mkdir(parents=True, exist_ok=True)
    started = datetime.now(UTC).isoformat(timespec="seconds")
    # Распакованные плагины лежат рядом с каталогами запусков, а не в /tmp:
    # всё, что создаёт замер, — в одном выбранном месте.
    with tempfile.TemporaryDirectory(
        prefix="trigger-plugins-", dir=arguments.workdir_base
    ) as raw:
        plugin_root = Path(raw)
        try:
            candidate = export_plugin(
                arguments.repo, arguments.candidate, SKILL_ID, plugin_root / "candidate"
            )
            if arguments.neighbor_dir:
                neighbor = plugin_from_dir(arguments.neighbor_dir, NEIGHBOR_ID)
            else:
                neighbor = export_plugin(
                    arguments.neighbor_repo,
                    arguments.neighbor_commit,
                    NEIGHBOR_ID,
                    plugin_root / "neighbor",
                )
        except ValueError as error:
            print(f"плагин не прочитан: {error}", file=sys.stderr)
            return 2
        plugins = {SKILL_ID: candidate.path, NEIGHBOR_ID: neighbor.path}
        version = _claude_version(runner, arguments.workdir_base, env)

        tasks = [(q, slot) for q in queries for slot in range(runs_required(q))]

        def run_task(task: tuple[Query, int]) -> list[Attempt]:
            query = task[0]
            return run_slot(
                lambda: _attempt_once(
                    query,
                    plugins,
                    arguments.model,
                    arguments.workdir_base,
                    env,
                    runner,
                    arguments.raw_dir,
                ),
                MAX_RETRIES,
            )

        with ThreadPoolExecutor(max_workers=arguments.workers) as pool:
            slots = list(pool.map(run_task, tasks))

    by_query: dict[str, list[list[Attempt]]] = {q.id: [] for q in queries}
    for (query, _), slot in zip(tasks, slots, strict=True):
        by_query[query.id].append(slot)
    results = [query_result(q, by_query[q.id]) for q in queries]
    summary = summarize(
        results,
        arguments.min_positive,
        arguments.max_negative,
        set_sizes=set_sizes,
        filtered=filtered,
    )
    models = sorted(
        {
            attempt.model
            for slot in slots
            for attempt in slot
            if attempt.model is not None
        }
    )
    meta = {
        "date_started": started,
        "date_finished": datetime.now(UTC).isoformat(timespec="seconds"),
        "claude_version": version,
        "script_sha256": SCRIPT_SHA256,
        "model_requested": arguments.model,
        "models_seen": models,
        "candidate": candidate.to_json(),
        "neighbor": neighbor.to_json(),
        "eval_set": {
            "path": _relative(arguments.eval_set, arguments.repo),
            "sha256": eval_sha,
            "queries": len(queries),
        },
        "isolation": {
            "flags": [*ISOLATION_FLAGS, "--no-session-persistence", "--plugin-dir x2"],
            "workdir_base": str(arguments.workdir_base),
            "env_removed": sorted(set(os.environ) - set(env)),
            "unnamespaced_skills": sorted(
                {
                    skill
                    for slot in slots
                    for attempt in slot
                    for skill in attempt.unnamespaced_skills
                }
            ),
        },
        "workers": arguments.workers,
        "max_retries": MAX_RETRIES,
        "borderline_runs": BORDERLINE_RUNS,
        "timeout_seconds": QUERY_TIMEOUT,
        "claude_runs": sum(len(slot) for slot in slots),
    }
    payload = {"meta": meta, "summary": summary, "results": results}
    arguments.output.parent.mkdir(parents=True, exist_ok=True)
    arguments.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    print(f"кандидат {candidate.commit[:12] if candidate.commit else '?'}")
    print(f"нужные: {summary['positive']['triggered']}/{summary['positive']['total']}")
    print(f"лишние: {summary['negative']['triggered']}/{summary['negative']['total']}")
    print(f"сбои запусков: {summary['failed_attempts']}")
    for result in results:
        if result["pass"] is False:
            mark = "пропуск" if result["should_trigger"] else "ложное"
            print(
                f"  [{mark}] {result['id']} {result['outcomes']}: {result['query'][:90]}"
            )
    print(f"гейт: {'пройден' if summary['gate_passed'] else 'НЕ пройден'}")
    for failure in summary["gate_failures"]:
        print(f"  {failure}")
    return 0 if summary["gate_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
