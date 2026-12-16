#!/usr/bin/env python3
"""Прогон трудного набора на двух моделях: со скиллом и без.

Каждое сочетание задача × модель × вариант запускается в новом пустом
каталоге в `--workdir-base` (по умолчанию /var/tmp) с копией приложенных
файлов без префикса `hard-hNN-` (у доменного набора — `domain-hNN-`):
`evals/fixtures/hard-h07-billing-api.md` лежит как `billing-api.md`, иначе
слово hard подсказало бы модели ловушку.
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
  `--add-dir`. Изоляция подтверждается по событию `init`: в нём есть списки
  `skills` и `plugins`, ни одного пользовательского плагина и ни одного
  навыка developing-ai-agents или designing-ai-infra.
- Codex: `codex exec -m gpt-6.3-astra --json --ignore-user-config
  --skip-git-repo-check --sandbox workspace-write --disable apps
  -c web_search="disabled" -C <каталог>` с временным CODEX_HOME, где лежит
  только копия auth.json, и своим пустым HOME: иначе Codex берёт навыки из
  `~/.agents/skills` пользователя. Без приложений ChatGPT
  (`mcp__codex_apps__*`) и без веб-поиска (`web__run`). Копия навыка — через
  `--add-dir`. Изоляция подтверждается по журналу сессии в этом CODEX_HOME:
  в нём есть session_meta той же сессии, что в stdout, turn_context с
  моделью, список навыков и task_complete; навыки — только системные из
  `<CODEX_HOME>/skills/.system`; нет блока плагинов и инструментов сети.
  Нет журнала или он неполон — изоляция не подтверждена.
- Для обеих моделей: в варианте `without` ни один вызов инструмента не
  упоминает имя навыка или копию навыка; ни в одном варианте вызов не
  обращается к домашнему каталогу (его абсолютный путь, `$HOME`, `${HOME}`,
  `~/.claude`, `~/.codex`, `~/.agents/`, `~/.local`, `~/.config`),
  установленным плагинам, распакованному навыку, каталогу результатов, чужим
  каталогам запусков, репозиторию `--repo` и его основному клону (и к их
  формам `~/…`, если они в домашнем каталоге) и не идёт в сеть. Сеть Codex —
  веб-поиск, `web__run` и вызовы MCP; сеть Claude — WebSearch, WebFetch и
  эвристика по команде Bash: curl и wget командой, импорт сетевого модуля
  оператором (requests, urllib, urllib3, httpx, aiohttp, socket,
  http.client, ftplib, smtplib), `__import__` их же, вызовы `urlopen(` и
  `asyncio.open_connection(`. Адрес `http(s)://` сам по себе не сеть: адреса
  есть в данных задач. Ограничения: путь или адрес, собранный кодом,
  проверка не видит — Bash Claude с python3 идёт без песочницы; `~/` сам
  по себе не метка (в данных h11 пути `~/.agent/…`), поэтому `cat ~/другое`
  проверка тоже не видит.

Успех — код 0, итоговое событие без ошибки, непустой ответ нужной модели и
подтверждённая изоляция. Таймаут, пустой ответ или проблема изоляции — один
повтор. Попытки сочетания считаются по всем запускам скрипта: повторный
запуск не даёт новых, кроме упёршихся в лимит. Ответ о лимите (weekly limit,
rate limit, HTTP 429, «hit your limit», отказ rate_limit_event при коротком
ответе) останавливает весь прогон: начатые запуски доделываются, новые не
начинаются, код выхода 3. Остановка выставляется сразу, как разбор нашёл
лимит. По таймауту убивается группа процессов CLI.

Ctrl-C или SIGTERM: новые запуски не начинаются, группам процессов CLI —
SIGTERM, через несколько секунд SIGKILL, потоки дожидаются, каталоги
запусков убираются, код выхода 130. Прерванная попытка помечается
`interrupted` и, как лимит, не тратит попыток. Ограничение: после `kill -9`
самого раннера CLI остаются сиротами — у каждого своя группа процессов, и
они доработают до своего таймаута. Если в прогоне есть Codex и потоков
больше одного, первое задание Codex идёт одно до пула: обновлённый токен
успевает вернуться в auth.json до остальных запусков.

Ответ — `--out-dir/answers/<id>-<model>-<variant>.md`, его sha256 — в
записи. Полный вывод и журнал сессии Codex — `--out-dir/raw/` (в git не
идёт). Все файлы пишутся атомарно (временный файл рядом и os.replace):
символическая ссылка на месте файла заменяется, её цель не трогается. После каждого запуска перезаписывается `--out-dir/runs.json` (формат —
`.tmp/plans/hard-evals/schema.md`), поэтому прерванный прогон не теряется.
Повторный запуск с тем же `--out-dir` доводит недостающие сочетания:
засчитанные (`hard_eval_summary.run_problem`) не перезапускаются, а
прежняя запись ok, которая больше не засчитана (потерянный или изменённый
ответ), перед повтором помечается заменённой (`superseded`);
`--only`, `--models`, `--variants` сужают выбор. Дозапуск отказывает с
кодом 2, если сменились коммит навыка, отпечаток набора (JSON и приложенные
файлы) или протокол (строки запроса, флаги CLI, таймаут, число попыток).
Если Codex обновил токен во временной копии auth.json, новая копия
записывается в `--codex-auth`, когда её last_refresh новее.

Пример:

    python3 scripts/run_hard_eval.py \\
        --set plugins/<плагин>/evals/benchmark-hard-v1.json \\
        --skill-commit <коммит выпуска> \\
        --out-dir plugins/<плагин>/benchmarks/<замер>
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import posixpath
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, TypeVar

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
# Каталог распаковки навыка из коммита: в нём оригинал, а не копия запуска.
EXPORT_PREFIX = "skill-export-"
DEFAULT_TIMEOUT = 1800.0
MAX_ATTEMPTS = 2
MAX_WORKERS = 4
# Короткий «успешный» ответ с текстом о лимите — это сообщение о лимите.
SHORT_ANSWER = 400
# Сообщения о лимите; «hit your limit», «Opus limit», «spend limit», «out of
# usage credits», «limit · resets» — строки из бинарника claude 2.1.347.
LIMIT = re.compile(
    r"weekly limit|usage limit|rate[ _-]?limit|too many requests|\b429\b"
    r"|hit your limit|opus limit|spend limit|out of usage credits|limit · resets",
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
# Сеть в команде Bash Claude — эвристика по тексту. curl и wget — командой:
# в начале команды или после ; & | ( ` и перевода строки. Сетевой модуль —
# импортом-оператором: в начале строки, после ; или кавычки (python3 -c
# "import socket"). Адрес сам по себе не сеть: адреса есть в данных задач, а
# слово requests в расчёте или в print — не импорт.
NETWORK_MODULES = r"(?:requests|urllib3?|httpx|aiohttp|socket|http|ftplib|smtplib)"
CLAUDE_NETWORK = re.compile(
    r"(?:^|[;&|(`\n])\s*(?:sudo\s+)?(?:curl|wget)\b"
    r"|(?:^|[\n;'\"])\s*import\s+(?:[\w.]+(?:\s+as\s+\w+)?\s*,\s*)*"
    r"(?:requests|urllib3?|httpx|aiohttp|socket|http\.client|ftplib|smtplib)\b"
    rf"|(?:^|[\n;'\"])\s*from\s+{NETWORK_MODULES}\b[\w.]*\s+import\b"
    rf"|\b__import__\(\s*['\"]{NETWORK_MODULES}\b"
    r"|\burlopen\s*\(|\basyncio\.open_connection\s*\("
)
CODEX_FLAGS = (
    "--json",
    "--ignore-user-config",
    "--skip-git-repo-check",
    "--sandbox",
    "workspace-write",
    # Приложения ChatGPT (mcp__codex_apps__*) и веб-поиск (web__run) — сеть.
    "--disable",
    "apps",
    "-c",
    'web_search="disabled"',
)
PLUGIN_MARKERS = ("/.claude/plugins", "/.codex/plugins")
# Домашний каталог: переменные и каталоги настроек; ~/ сам по себе — нет.
HOME_MARKERS = (
    "~/.claude",
    "~/.codex",
    "~/.agents/",
    "~/.local",
    "~/.config",
    "$HOME",
    "${HOME}",
)
# Инструменты сети в списке инструментов сессии Codex: веб и приложения.
CODEX_NETWORK_TOOLS = ("web__run", "mcp__codex_apps__")
# Вызов сети из exec Codex: tools.web__run(...) и tools.mcp__<сервер>__...(...).
CODEX_NETWORK_CALL = re.compile(r"\bweb__run\b|\bmcp__\w+")
# Codex берёт навыки и настройки проекта из .agents и .codex в предках cwd.
CODEX_CONTEXT_MARKERS = (".agents", ".codex")
SKILL_ROOT = re.compile(r"^- `(r\d+)` = `([^`]+)`", re.MULTILINE)
SKILL_ENTRY = re.compile(r"^- (\S+?): .*?\(file: ([^)]+)\)", re.MULTILINE)
RUNS_FILE = "runs.json"
# Сколько ждать выхода CLI после SIGTERM при прерывании, прежде чем SIGKILL.
INTERRUPT_GRACE = 5.0
# Флаги записи runs.json: строка «false» истинна, поэтому только bool.
FLAGS = ("limit", "interrupted", "superseded")
T = TypeVar("T")


class Runner(Protocol):
    def __call__(
        self,
        command: Sequence[str],
        cwd: Path,
        env: Mapping[str, str],
        timeout: float,
        input_text: str | None = None,
    ) -> ci.Completed: ...


class ProcessGroups:
    """Живые группы процессов CLI, запущенных run_process.

    У каждого CLI своя сессия, и Ctrl-C терминала до него не доходит: на
    прерывание раннер убивает эти группы сам.
    """

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._live: set[subprocess.Popen[str]] = set()

    def add(self, process: subprocess.Popen[str]) -> None:
        with self._changed:
            self._live.add(process)

    def discard(self, process: subprocess.Popen[str]) -> None:
        with self._changed:
            self._live.discard(process)
            self._changed.notify_all()

    def send(self, signum: int) -> None:
        with self._changed:
            live = list(self._live)
        for process in live:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(process.pid, signum)

    def terminate(self, grace: float) -> None:
        """SIGTERM всем группам; кто не вышел за grace секунд — SIGKILL."""
        self.send(signal.SIGTERM)
        with self._changed:
            self._changed.wait_for(lambda: not self._live, timeout=grace)
        self.send(signal.SIGKILL)


PROCESSES = ProcessGroups()


def run_process(
    command: Sequence[str],
    cwd: Path,
    env: Mapping[str, str],
    timeout: float,
    input_text: str | None = None,
) -> ci.Completed:
    """Запуск с необязательным stdin; по таймауту убивается группа процессов CLI.

    CLI запускает свои процессы (оболочку, python3, песочницу): убить только
    сам CLI — оставить их работать после таймаута. Своя сессия
    (`start_new_session`) делает CLI главой группы, `os.killpg` убивает её.
    Процесс, который сам создал себе новую сессию, в группу не входит и
    таймаут переживает. Пока CLI жив, его группа — в реестре `PROCESSES`.
    """
    process = subprocess.Popen(
        list(command),
        cwd=cwd,
        env=dict(env),
        stdin=subprocess.DEVNULL if input_text is None else subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        start_new_session=True,
    )
    PROCESSES.add(process)
    try:
        with process:
            try:
                stdout, stderr = process.communicate(input_text, timeout=timeout)
            except subprocess.TimeoutExpired as expired:
                _kill_group(process)
                process.wait()
                # Частичный вывод: на POSIX его уже собрал communicate, байтами.
                return ci.Completed(
                    None, ci._decode(expired.stdout), ci._decode(expired.stderr)
                )
            except BaseException:
                _kill_group(process)
                raise
    finally:
        PROCESSES.discard(process)
    return ci.Completed(process.returncode, stdout, stderr)


def _kill_group(process: subprocess.Popen[str]) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGKILL)


@contextlib.contextmanager
def interrupt_signals() -> Iterator[None]:
    """Ctrl-C и SIGTERM — KeyboardInterrupt в главном потоке на время прогона.

    SIGINT ставится явно: у процесса, запущенного в фоне, он мог прийти
    игнорируемым. Прежние обработчики восстанавливаются.
    """
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def stop_on_term(signum: int, frame: object) -> None:
        raise KeyboardInterrupt

    previous = {
        signal.SIGINT: signal.signal(signal.SIGINT, signal.default_int_handler),
        signal.SIGTERM: signal.signal(signal.SIGTERM, stop_on_term),
    }
    try:
        yield
    finally:
        for signum, handler in previous.items():
            if handler is not None:
                signal.signal(signum, handler)


def run_jobs(
    jobs: Sequence[T],
    work: Callable[[T], None],
    workers: int,
    stop: threading.Event,
    interrupted: threading.Event,
) -> bool:
    """Задания в пуле потоков; True — прервано Ctrl-C или SIGTERM.

    На прерывание: новые задания не начинаются, группам CLI — SIGTERM, через
    INTERRUPT_GRACE секунд SIGKILL, потоки доделывают попытку (журнал, уборка
    каталога) и завершаются.
    """
    pool = ThreadPoolExecutor(max_workers=workers)
    try:
        futures = [pool.submit(work, job) for job in jobs]
        for future in futures:
            future.result()
    except KeyboardInterrupt:
        interrupted.set()
        stop.set()
        print("прерывание: останавливаю запуски CLI", file=sys.stderr, flush=True)
        PROCESSES.terminate(INTERRUPT_GRACE)
        pool.shutdown(wait=True, cancel_futures=True)
        return True
    finally:
        pool.shutdown(wait=True)
    return False


def write_file(path: Path, data: str | bytes) -> None:
    """Записать файл атомарно: временный файл в том же каталоге и os.replace.

    Символическая ссылка на месте файла заменяется самим файлом, её цель не
    трогается; при сбое на диске не остаётся наполовину записанного файла.
    """
    payload = data.encode("utf-8") if isinstance(data, str) else data
    handle, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(payload)
        os.chmod(name, 0o644)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


# --- запрос и команды ---------------------------------------------------------


def attachment_path(path: str) -> str:
    """Путь файла в рабочем каталоге: путь от evals/fixtures/ без hard-hNN- или domain-hNN-."""
    name = hs.attachment_name(path)
    if name is None:
        # Набор проверен check-set до запусков, сюда такой путь не доходит.
        raise ValueError(f"{path}: не вида evals/fixtures/<hard|domain>-hNN-<имя>")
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


def run_protocol(timeout: float) -> dict[str, Any]:
    """Условия запуска: при дозапуске должны совпасть с прежними."""
    return {
        "prompt_files_line": FILES_LINE,
        "prompt_skill_phrase": SKILL_PHRASE,
        "claude_command": claude_command("{prompt}", Path("{skill}")),
        "codex_command": codex_command("{prompt}", Path("{workdir}"), Path("{skill}")),
        "timeout_seconds": timeout,
        "max_attempts": MAX_ATTEMPTS,
    }


def codex_env(
    environ: Mapping[str, str], codex_home: Path, home: Path
) -> dict[str, str]:
    """Чистое окружение Claude-замера без CODEX_* родителя, со своими CODEX_HOME и HOME.

    HOME — пустой каталог запуска: из `$HOME/.agents/skills` Codex берёт
    навыки пользователя, и `--ignore-user-config` этого не отключает.
    """
    env = {
        key: value
        for key, value in ci.isolated_env(environ).items()
        if not key.startswith("CODEX_")
    }
    env["CODEX_HOME"] = str(codex_home)
    env["HOME"] = str(home)
    return env


def default_codex_auth() -> Path:
    home = os.environ.get("CODEX_HOME") or str(Path.home() / ".codex")
    return Path(home) / "auth.json"


def outside_paths(repo: Path, out_dir: Path, base: Path) -> list[str]:
    """Пути вне каталога запуска, к которым вызовы инструментов не обращаются.

    Домашний каталог, репозиторий навыка и его основной клон (у worktree —
    общий `git rev-parse --git-common-dir`), каталог результатов и префикс
    чужих каталогов запусков в базе. Свой каталог запуска заменяется до
    сверки (`_blank`), поэтому под эти пути он не попадает.
    """
    home = Path.home()
    places = [repo.resolve(), out_dir.resolve(), base.resolve()]
    try:
        common = Path(ci._git(repo, "rev-parse", "--git-common-dir"))
    except (OSError, subprocess.CalledProcessError):
        pass
    else:
        common = (repo / common).resolve()
        places.append(common.parent if common.name == ".git" else common)
    paths = {str(home), str(base.resolve() / RUN_PREFIX)}
    for place in places:
        if place != base.resolve():
            paths.add(str(place))
        # ~/<путь от HOME>: так модель может назвать тот же каталог.
        if place.is_relative_to(home) and place != home:
            paths.add(f"~/{place.relative_to(home)}")
    return sorted(paths)


def leak_markers(variant: str, outside: Sequence[str]) -> tuple[str, ...]:
    """Подстроки, которых не должно быть во входах вызовов инструментов."""
    markers = (
        *PLUGIN_MARKERS,
        *HOME_MARKERS,
        str(Path.home()),
        EXPORT_PREFIX,
        *outside,
    )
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


def run_own_paths(
    run_root: Path, workdir: Path, environ: Mapping[str, str]
) -> list[str]:
    """Пути самого запуска, длинные первыми.

    Длинный вывод команды Claude Code сохраняет в
    `<CLAUDE_CONFIG_DIR или ~/.claude>/projects/<папка запуска>/…/tool-results/`,
    и модель дочитывает его оттуда: это её собственная сессия, а не выход наружу.
    Имя папки — путь рабочего каталога, где всё, кроме букв и цифр, заменено на «-».
    """
    paths = {str(run_root), str(run_root.resolve())}
    config = environ.get("CLAUDE_CONFIG_DIR") or str(
        Path(environ.get("HOME") or Path.home()) / ".claude"
    )
    for cwd in {str(workdir), str(workdir.resolve())}:
        paths.add(str(Path(config) / "projects" / re.sub(r"[^A-Za-z0-9]", "-", cwd)))
    return sorted(paths, key=len, reverse=True)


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


def finish(
    answer: str,
    error: str | None,
    retryable: bool,
    limit: bool,
    model_seen: str | None,
    problems: list[str],
    isolation: dict[str, Any],
    network_calls: int,
) -> Outcome:
    """Итог разбора: сеть и любая проблема изоляции проваливают запуск.

    Провал изоляции повторяется один раз, как таймаут, и тогда, когда запуск
    провален и по другой причине (её текст остаётся в начале error); кроме
    лимита: он останавливает прогон.
    """
    if network_calls:
        problems.append(f"сетевых вызовов: {network_calls}")
    if problems:
        text = "изоляция не подтверждена: " + "; ".join(problems)
        error = (text if error is None else f"{error}; {text}")[:600]
        retryable = retryable or not limit
    return Outcome(
        ok=error is None,
        answer=answer,
        error=error,
        retryable=retryable,
        limit=limit,
        model_seen=model_seen,
        problems=problems,
        isolation=isolation,
        network_calls=network_calls,
    )


def limit_hit(
    failed: bool, texts: Sequence[str], answer: str, rejected: bool = False
) -> bool:
    """Лимит — текст о нём в сбое или короткий ответ, который и есть это сообщение.

    Длинный успешный ответ может по делу обсуждать rate limit и 429. Отказ
    rate_limit_event (`rejected`) при коротком ответе — лимит, даже если сам
    ответ на сообщение о лимите не похож.
    """
    if failed and any(LIMIT.search(text) for text in texts if text):
        return True
    return len(answer) < SHORT_ANSWER and (rejected or bool(LIMIT.search(answer)))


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
    usage_given = result is not None and "modelUsage" in result
    usage = result.get("modelUsage") if result else None
    usage_models = sorted(str(key) for key in usage) if isinstance(usage, dict) else []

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
    elif usage_given and not any(m.startswith(CLAUDE_MODEL) for m in usage_models):
        # Поле есть, но пустое или не той формы — модель не подтверждена.
        shown = usage_models or usage
        error = f"модель в modelUsage {shown!r}, запрошена {CLAUDE_MODEL}"
    rejected = [
        json.dumps(e, ensure_ascii=False)
        for e in events
        if e.get("type") == "rate_limit_event"
        and (e.get("rate_limit_info") or {}).get("status") == "rejected"
    ]
    limit = limit_hit(
        error is not None, [error or "", stderr, *rejected], answer, bool(rejected)
    )
    if limit and error is None:
        error = f"ответ о лимите: {answer.strip()[:200]}"

    problems: list[str] = []
    details: dict[str, Any] = {}
    network = 0
    if init is None:
        problems.append("нет события init")
    else:
        missing = [
            key for key in ("skills", "plugins") if not isinstance(init.get(key), list)
        ]
        if missing:
            problems.append(f"в init нет списков {missing}: изоляция не подтверждена")
        plugins = [p for p in init.get("plugins") or [] if isinstance(p, dict)]
        details["plugins"] = sorted(str(p.get("name")) for p in plugins)
        details["skills"] = sorted(str(s) for s in init.get("skills") or [])
        details["mcp_servers"] = sorted(
            str(s.get("name"))
            for s in init.get("mcp_servers") or []
            if isinstance(s, dict)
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
            arguments = block.get("input")
            command = arguments.get("command") if isinstance(arguments, dict) else None
            if name in CLAUDE_DISALLOWED or (
                name == "Bash"
                and isinstance(command, str)
                and CLAUDE_NETWORK.search(command)
            ):
                network += 1
            text = json.dumps(arguments, ensure_ascii=False)
            hits = _marker_hits(_blank(text, own_paths), markers)
            if hits:
                problems.append(f"вызов {name} обращается к {hits}")
    return finish(
        answer, error, retryable, limit, model_seen, problems, details, network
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


def _skill_bodies(session: Session) -> list[str]:
    bodies = [
        body
        for text in _message_texts(session, ("developer",))
        if (body := _block(text, "skills_instructions")) is not None
    ]
    for state in _world_states(session):
        host = state.get("host_skills")
        if isinstance(host, dict) and isinstance(host.get("body"), str):
            bodies.append(host["body"])
    return bodies


def skill_listing(session: Session) -> tuple[list[str], list[str], list[str]]:
    """Навыки, их файлы и корни из блока навыков сессии Codex.

    Файл в списке — короткий путь от корня (`r1/imagegen/SKILL.md`); здесь
    он раскрыт по таблице корней в полный путь.
    """
    names: set[str] = set()
    files: set[str] = set()
    roots: set[str] = set()
    for body in _skill_bodies(session):
        aliases = {
            match.group(1): match.group(2) for match in SKILL_ROOT.finditer(body)
        }
        roots.update(aliases.values())
        for match in SKILL_ENTRY.finditer(body):
            names.add(match.group(1))
            alias, _, rest = match.group(2).partition("/")
            path = f"{aliases[alias]}/{rest}" if alias in aliases else match.group(2)
            # r0/../user/SKILL.md начинается с корня, но лежит вне его.
            files.add(posixpath.normpath(path))
    return sorted(names), sorted(files), sorted(roots)


def _plugins_visible(session: Session) -> bool:
    for text in _message_texts(session, ("developer",)):
        body = _block(text, "plugins_instructions")
        if body is not None and body.strip():
            return True
    return any(state.get("plugins_instructions") for state in _world_states(session))


def _network_tools(session: Session) -> list[str]:
    """Инструменты сети в списках инструментов сессии: блоки tools и world_state."""
    found: set[str] = set()
    for record in session:
        payload = record.get("payload")
        if not isinstance(payload, dict):
            continue
        listing = record.get("type") == "world_state" or (
            record.get("type") == "response_item"
            and (
                payload.get("type") == "additional_tools"
                or payload.get("role") == "developer"
            )
        )
        if listing:
            text = json.dumps(payload, ensure_ascii=False)
            found.update(tool for tool in CODEX_NETWORK_TOOLS if tool in text)
    return sorted(found)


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
    """Вызовы сети: веб-поиск, web__run и MCP — в журнале сессии и в stdout.

    Один вызов виден и там, и там, поэтому берётся большее из двух чисел.
    """
    in_sessions = 0
    for session in sessions:
        for record in session:
            payload = record.get("payload")
            if record.get("type") != "response_item" or not isinstance(payload, dict):
                continue
            kind = payload.get("type")
            if kind in ("web_search_call", "mcp_tool_call"):
                in_sessions += 1
            elif kind in ("custom_tool_call", "function_call"):
                call = " ".join(
                    str(payload.get(key, "")) for key in ("name", "input", "arguments")
                )
                if CODEX_NETWORK_CALL.search(call):
                    in_sessions += 1
    in_stdout = sum(
        1
        for event in events
        if event.get("type") == "item.completed"
        and (event.get("item") or {}).get("type") in ("web_search", "mcp_tool_call")
    )
    return max(in_sessions, in_stdout)


def _codex_model(sessions: Sequence[Session]) -> str | None:
    for session in sessions:
        for record in session:
            payload = record.get("payload")
            if record.get("type") == "turn_context" and isinstance(payload, dict):
                return str(payload.get("model")) if payload.get("model") else None
    return None


def _task_completes(session: Session) -> list[dict[str, Any]]:
    return [
        record["payload"]
        for record in session
        if record.get("type") == "event_msg"
        and isinstance(record.get("payload"), dict)
        and record["payload"].get("type") == "task_complete"
    ]


def _session_answer(sessions: Sequence[Session]) -> str:
    for session in sessions:
        for payload in reversed(_task_completes(session)):
            if isinstance(payload.get("last_agent_message"), str):
                return payload["last_agent_message"]
    return ""


def codex_answer(events: Session, sessions: Sequence[Session]) -> str:
    """Итоговый ответ Codex.

    Последнее непустое agent_message с phase final_answer; если фазы нет ни
    у одного сообщения — последнее непустое; иначе — task_complete журнала
    сессии. Комментарий по ходу работы (phase commentary) ответом не бывает.
    """
    messages: list[tuple[str, str | None]] = []
    for event in events:
        item = event.get("item")
        if (
            event.get("type") == "item.completed"
            and isinstance(item, dict)
            and item.get("type") == "agent_message"
        ):
            text = item.get("text")
            phase = item.get("phase")
            messages.append(
                (
                    text if isinstance(text, str) else "",
                    phase if isinstance(phase, str) else None,
                )
            )
    finals = [t for t, phase in messages if phase == "final_answer" and t.strip()]
    if finals:
        return finals[-1]
    if not any(phase is not None for _, phase in messages):
        texts = [text for text, _ in messages if text.strip()]
        if texts:
            return texts[-1]
    return _session_answer(sessions)


def _session_ids(sessions: Sequence[Session]) -> list[str]:
    ids: set[str] = set()
    for session in sessions:
        for record in session:
            payload = record.get("payload")
            if record.get("type") == "session_meta" and isinstance(payload, dict):
                ids.update(
                    str(payload[key])
                    for key in ("id", "session_id")
                    if payload.get(key)
                )
    return sorted(ids)


def inspect_codex(
    returncode: int | None,
    stdout: str,
    stderr: str,
    sessions: Sequence[Session],
    variant: str,
    markers: Sequence[str],
    own_paths: Sequence[str] = (),
    *,
    skill_roots: Sequence[str] = (),
) -> Outcome:
    """Разбор запуска Codex; skill_roots — разрешённые корни навыков (системные)."""
    events = ci._events(stdout)
    failed = [e for e in events if e.get("type") == "turn.failed"]
    completed = any(e.get("type") == "turn.completed" for e in events)
    answer = codex_answer(events, sessions)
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
    else:
        if not all(any(r.get("type") == "session_meta" for r in s) for s in sessions):
            problems.append("в журнале сессии нет session_meta")
        if model_seen is None:
            problems.append(f"в журнале нет turn_context с моделью {CODEX_MODEL}")
        if not any(_task_completes(session) for session in sessions):
            problems.append("в журнале нет task_complete")
        threads = [
            str(e["thread_id"])
            for e in events
            if e.get("type") == "thread.started" and e.get("thread_id")
        ]
        ids = _session_ids(sessions)
        if threads and ids and threads[0] not in ids:
            problems.append(
                f"журнал другой сессии: thread_id {threads[0]}, в журнале {ids}"
            )
    names: list[str] = []
    files: list[str] = []
    roots: list[str] = []
    for session in sessions:
        found = skill_listing(session)
        names += found[0]
        files += found[1]
        roots += found[2]
    names, files, roots = sorted(set(names)), sorted(set(files)), sorted(set(roots))
    if sessions and not names:
        # Нет блока навыков или он пуст: системные навыки есть всегда.
        problems.append("список навыков не подтверждён: в журнале нет ни одного навыка")
    seen = [n for n in names if any(skill in n for skill in SKILL_NAMES)]
    if seen:
        problems.append(f"навыки в сессии: {seen}")
    in_plugins = [p for p in roots + files if "/plugins/" in p]
    if in_plugins:
        problems.append(f"навыки из установленных плагинов: {in_plugins}")
    foreign_roots = [root for root in roots if root not in skill_roots]
    if foreign_roots:
        problems.append(f"корни навыков кроме системных CODEX_HOME: {foreign_roots}")
    foreign_files = [
        path
        for path in files
        if not any(path.startswith(f"{root}/") for root in skill_roots)
    ]
    if foreign_files:
        problems.append(f"навыки вне системных CODEX_HOME: {foreign_files}")
    if any(_plugins_visible(session) for session in sessions):
        problems.append("в сессии виден блок плагинов")
    tools = sorted({tool for session in sessions for tool in _network_tools(session)})
    if tools:
        problems.append(f"в сессии доступны инструменты сети: {tools}")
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
    return finish(
        answer,
        error,
        retryable,
        limit,
        model_seen,
        problems,
        {"skills": names, "skill_roots": roots},
        _network_calls(events, sessions),
    )


def read_sessions(codex_home: Path) -> list[tuple[Path, Session]]:
    root = codex_home / "sessions"
    files = sorted(root.rglob("rollout-*.jsonl")) if root.is_dir() else []
    return [
        (path, ci._events(path.read_text(encoding="utf-8", errors="replace")))
        for path in files
    ]


# --- авторизация Codex ------------------------------------------------------------


def _last_refresh(path: Path) -> datetime | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))["last_refresh"]
        moment = datetime.fromisoformat(str(value))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def write_back_auth(copy: Path, original: Path, lock: threading.Lock) -> bool:
    """Записать обновлённую Codex копию auth.json в исходный файл, если она новее.

    Codex при обновлении меняет и refresh-токен: прежний может перестать
    работать, поэтому новая копия не должна пропасть вместе с каталогом
    запуска. Записывается только копия с last_refresh новее, чем у исходного
    файла сейчас; атомарно (временный файл рядом и os.replace), с правами
    исходного файла, под той же блокировкой, что и копирование.
    """
    with lock:
        fresh = _last_refresh(copy)
        current = _last_refresh(original)
        if fresh is None or (current is not None and fresh <= current):
            return False
        mode = original.stat().st_mode & 0o777 if original.exists() else 0o600
        handle, name = tempfile.mkstemp(prefix=".auth-", dir=original.parent)
        try:
            with os.fdopen(handle, "wb") as file:
                file.write(copy.read_bytes())
            os.chmod(name, mode)
            os.replace(name, original)
        except BaseException:
            Path(name).unlink(missing_ok=True)
            raise
        return True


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
    previous: int  # наибольший номер попытки этого сочетания в runs.json
    remaining: int  # сколько попыток осталось: MAX_ATTEMPTS без прежних, кроме лимита

    @property
    def stem(self) -> str:
        return f"{self.task['id']}-{self.model}-{self.variant}"


@dataclass
class Context:
    out_dir: Path
    base: Path
    plugin_dir: Path
    skill: SkillCopy
    timeout: float
    runner: Runner
    codex_auth: Path
    environ: Mapping[str, str]
    meta: dict[str, Any]
    records: list[dict[str, Any]]
    outside: list[str]
    versions: dict[str, str]
    stop: threading.Event = field(default_factory=threading.Event)
    interrupted: threading.Event = field(default_factory=threading.Event)
    lock: threading.Lock = field(default_factory=threading.Lock)
    auth_lock: threading.Lock = field(default_factory=threading.Lock)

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
    write_file(
        out_dir / RUNS_FILE, json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    )


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sync_auth(copy: Path, original_sha: str, context: Context) -> tuple[bool, bool]:
    """Изменил ли Codex копию auth.json и записана ли она назад."""
    refreshed = copy.is_file() and _sha256(copy) != original_sha
    written = refreshed and write_back_auth(copy, context.codex_auth, context.auth_lock)
    return refreshed, written


def copy_attachments(
    task: Mapping[str, Any], plugin_dir: Path, workdir: Path
) -> set[str]:
    """Скопировать приложения задачи в рабочий каталог под именами без hard-hNN-.

    Источник — нормализованный путь, как его проверил check-set; назначение
    обязано остаться внутри рабочего каталога.
    """
    copied: set[str] = set()
    for path in task.get("files", []):
        name = attachment_path(path)
        target = workdir / name
        if not target.resolve().is_relative_to(workdir.resolve()):
            raise ValueError(f"{path}: приложение вне рабочего каталога")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(plugin_dir / posixpath.normpath(path), target)
        copied.add(name)
    return copied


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
    auth_sha: str | None = None
    auth_refreshed = auth_written = False
    try:
        workdir = run_root / "work"
        workdir.mkdir()
        copied = copy_attachments(task, context.plugin_dir, workdir)
        skill_path: Path | None = None
        if job.variant == "with":
            skill_path = run_root / SKILL_COPY
            shutil.copytree(context.skill.path, skill_path)
        prompt = build_prompt(task, skill_path)
        markers = leak_markers(job.variant, context.outside)
        own_paths = run_own_paths(run_root, workdir, context.environ)
        codex_home = run_root / "codex-home"
        if job.model == CLAUDE_MODEL:
            command = claude_command(prompt, skill_path)
            env = ci.isolated_env(context.environ)
        else:
            codex_home.mkdir()
            home = run_root / "home"
            home.mkdir()
            with context.auth_lock:
                shutil.copyfile(context.codex_auth, codex_home / "auth.json")
            auth_sha = _sha256(codex_home / "auth.json")
            command = codex_command(prompt, workdir, skill_path)
            env = codex_env(context.environ, codex_home, home)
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
                    skill_roots=sorted(
                        {
                            str(codex_home / "skills" / ".system"),
                            str(codex_home.resolve() / "skills" / ".system"),
                        }
                    ),
                )
        # Остановка — сразу, как разбор нашёл лимит: пока этот поток пишет
        # журналы и убирает каталог, другие не должны начать новый запуск.
        if outcome.limit:
            context.stop.set()
        interrupted = context.interrupted.is_set() and not outcome.ok
        if job.model != CLAUDE_MODEL and completed is not None:
            for index, (path, _) in enumerate(sessions, start=1):
                name = f"{stem}.session-{index}.jsonl"
                write_file(raw_dir / name, path.read_bytes())
                raw.append(f"raw/{name}")
        if completed is not None:
            write_file(raw_dir / f"{stem}.jsonl", completed.stdout)
            raw.insert(0, f"raw/{stem}.jsonl")
            if completed.stderr.strip():
                write_file(raw_dir / f"{stem}.stderr.txt", completed.stderr)
                raw.append(f"raw/{stem}.stderr.txt")
        new_files = sorted(
            str(p.relative_to(workdir))
            for p in workdir.rglob("*")
            if p.is_file() and str(p.relative_to(workdir)) not in copied
        )
    finally:
        # Токен — назад до удаления каталога, даже если запись журналов упала.
        if auth_sha is not None:
            auth_refreshed, auth_written = sync_auth(
                codex_home / "auth.json", auth_sha, context
            )
        shutil.rmtree(run_root, ignore_errors=True)

    answer_path: str | None = None
    answer_sha: str | None = None
    if outcome.ok:
        answer_path = hs.answer_name(task["id"], job.model, job.variant)
        text = (
            outcome.answer if outcome.answer.endswith("\n") else outcome.answer + "\n"
        )
        write_file(context.out_dir / answer_path, text)
        answer_sha = _sha256(context.out_dir / answer_path)
    elif outcome.answer:
        # Ответ не засчитан, но нужен для разбора: лежит рядом с сырым выводом.
        write_file(raw_dir / f"{stem}.answer.md", outcome.answer)
        raw.append(f"raw/{stem}.answer.md")
    record: dict[str, Any] = {
        "id": task["id"],
        "model": job.model,
        "variant": job.variant,
        "skill_commit": context.skill.commit,
        "date": started,
        "status": "ok" if outcome.ok else "failed",
        "answer_path": answer_path,
        "answer_sha256": answer_sha,
        "isolation_ok": outcome.isolation_ok,
        "attempt": number,
        "error": f"прервано: {outcome.error}" if interrupted else outcome.error,
        "limit": outcome.limit,
        "interrupted": interrupted,
        "exit_code": completed.returncode if completed is not None else None,
        "seconds": round(time.monotonic() - clock, 1),
        "cli_version": context.versions.get(job.model),
        "model_seen": outcome.model_seen,
        "isolation_problems": outcome.problems,
        "isolation": outcome.isolation,
        "network_calls": outcome.network_calls,
        "workdir_new_files": new_files,
        "raw": raw,
    }
    if auth_sha is not None:
        record["auth_refreshed"] = auth_refreshed
        record["auth_written_back"] = auth_written
        if auth_written:
            print(
                f"{job.stem}: Codex обновил токен; новая копия записана в"
                f" {context.codex_auth}",
                file=sys.stderr,
            )
        elif auth_refreshed:
            print(
                f"{job.stem}: Codex изменил временную копию auth.json, но её"
                f" last_refresh не новее {context.codex_auth}; файл не тронут",
                file=sys.stderr,
            )
    return record, outcome


def run_job(job: Job, context: Context) -> None:
    for attempt in range(1, job.remaining + 1):
        if context.stop.is_set():
            return
        record, outcome = attempt_once(job, context, attempt)
        context.save(record)
        mark = "ok" if record["status"] == "ok" else "сбой"
        detail = record["error"] or ""
        print(f"{job.stem} #{record['attempt']}: {mark} {detail}".rstrip(), flush=True)
        if outcome.limit or record["interrupted"]:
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


def _split(value: str | None, allowed: Sequence[str], name: str) -> list[str]:
    """Значения через запятую; повторы убираются с сохранением порядка."""
    if value is None:
        return list(allowed)
    items = list(
        dict.fromkeys(item.strip() for item in value.split(",") if item.strip())
    )
    unknown = [item for item in items if item not in allowed]
    if unknown:
        raise ValueError(
            f"{name}: неизвестные значения {unknown}, допустимы {list(allowed)}"
        )
    return items


def load_previous(path: Path) -> dict[str, Any]:
    """runs.json прежнего запуска; не та форма — hs.InputError с сообщением."""
    data = hs.load_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("runs"), list):
        raise hs.InputError(f"{path}: нужен объект с полем runs — списком записей")
    for index, record in enumerate(data["runs"]):
        if not isinstance(record, dict):
            raise hs.InputError(f"{path}: запись {index} — не объект")
        fields = ("id", "model", "variant")
        if not all(isinstance(record.get(key), str) for key in fields) or not (
            isinstance(record.get("attempt"), int)
            and not isinstance(record.get("attempt"), bool)
        ):
            raise hs.InputError(
                f"{path}: запись {index} — нужны строки id, model, variant и"
                " целое attempt"
            )
        wrong = [k for k in FLAGS if k in record and not isinstance(record[k], bool)]
        if wrong:
            raise hs.InputError(f"{path}: запись {index} — {wrong} только true/false")
    return data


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
    parser.add_argument("--workers", type=int, default=MAX_WORKERS)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--only", default=None, help="id задач через запятую")
    parser.add_argument("--models", default=None, help="модели через запятую")
    parser.add_argument("--variants", default=None, help="with, without")
    parser.add_argument("--codex-auth", type=Path, default=None)
    arguments = parser.parse_args(argv)
    if not 1 <= arguments.workers <= MAX_WORKERS:
        parser.error(f"--workers: от 1 до {MAX_WORKERS}")
    return arguments


def counts_toward_budget(record: Mapping[str, Any]) -> bool:
    """Попытка тратит бюджет, если не упёрлась в лимит и не прервана."""
    return not record.get("limit") and not record.get("interrupted")


def main(
    argv: Sequence[str] | None = None,
    runner: Runner = run_process,
    neutral_check: Callable[[Path], None] = check_neutral,
) -> int:
    """Прогон; Ctrl-C и SIGTERM — остановка с кодом 130 (см. run_jobs)."""
    with interrupt_signals():
        try:
            return _main(argv, runner, neutral_check)
        except KeyboardInterrupt:
            # Прерывание вне пула (или второе): CLI не должны пережить раннер.
            PROCESSES.send(signal.SIGKILL)
            print("прервано", file=sys.stderr)
            return 130


def _main(
    argv: Sequence[str] | None,
    runner: Runner,
    neutral_check: Callable[[Path], None],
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
    fingerprint = hs.set_fingerprint(arguments.set, set_data, plugin_dir)
    protocol = run_protocol(arguments.timeout)
    records: list[dict[str, Any]] = []
    runs_path = out_dir / RUNS_FILE
    if runs_path.exists():
        try:
            previous = load_previous(runs_path)
        except hs.InputError as error:
            print(error, file=sys.stderr)
            return 2
        if (
            previous.get("skill_commit") != commit
            or previous.get("set_fingerprint") != fingerprint
        ):
            print(
                f"{runs_path}: прогон другого коммита навыка или другой версии набора",
                file=sys.stderr,
            )
            return 2
        if previous.get("protocol") != protocol:
            print(
                f"{runs_path}: протокол прогона другой (строки запроса, флаги CLI,"
                " таймаут или число попыток): дозапуск смешал бы условия",
                file=sys.stderr,
            )
            return 2
        records = list(previous["runs"])
    done = {
        (r["id"], r["model"], r["variant"])
        for r in records
        if hs.run_problem(r, out_dir) is None
    }
    last: dict[tuple[str, str, str], int] = {}
    used: dict[tuple[str, str, str], int] = {}
    for record in records:
        key = (record["id"], record["model"], record["variant"])
        last[key] = max(last.get(key, 0), record["attempt"])
        if counts_toward_budget(record):
            used[key] = used.get(key, 0) + 1
    jobs: list[Job] = []
    for task in set_data["evals"]:
        for model in models:
            for variant in variants:
                key = (task["id"], model, variant)
                # Попытки — по всем запускам скрипта, кроме лимита и прерывания.
                remaining = MAX_ATTEMPTS - used.get(key, 0)
                if task["id"] in only and key not in done and remaining > 0:
                    jobs.append(Job(task, model, variant, last.get(key, 0), remaining))
    retried = {(job.task["id"], job.model, job.variant) for job in jobs}
    for record in records:
        key = (record["id"], record["model"], record["variant"])
        problem = hs.run_problem(record, out_dir)
        if key in retried and record.get("status") == "ok" and problem is not None:
            # Ответ потерян или изменён: запись заменяется повтором. Иначе в
            # runs.json остались бы две записи ok одного сочетания.
            record.update(
                status="failed",
                superseded=True,
                answer_path=None,
                error=f"заменена при дозапуске: {problem}",
            )

    environ = dict(os.environ)
    skill_name = str(set_data["skill_name"])
    with tempfile.TemporaryDirectory(
        prefix=EXPORT_PREFIX, dir=arguments.workdir_base
    ) as export_root:
        try:
            skill = export_skill(arguments.repo, commit, skill_name, Path(export_root))
        except (ValueError, subprocess.CalledProcessError) as error:
            print(f"навык не распакован: {error}", file=sys.stderr)
            return 2
        versions: dict[str, str] = {}
        if CLAUDE_MODEL in models:
            versions[CLAUDE_MODEL] = _version(
                runner,
                ["claude", "--version"],
                arguments.workdir_base,
                ci.isolated_env(environ),
            )
        if CODEX_MODEL in models:
            versions[CODEX_MODEL] = _version(
                runner, ["codex", "--version"], arguments.workdir_base, environ
            )
        meta = {
            "skill": skill_name,
            "suite": set_data["suite"],
            "set_fingerprint": fingerprint,
            "skill_commit": commit,
            "skill_tree": skill.tree,
            "protocol": protocol,
        }
        context = Context(
            out_dir=out_dir,
            base=arguments.workdir_base,
            plugin_dir=plugin_dir,
            skill=skill,
            timeout=arguments.timeout,
            runner=runner,
            codex_auth=codex_auth,
            environ=environ,
            meta=meta,
            records=records,
            outside=outside_paths(arguments.repo, out_dir, arguments.workdir_base),
            versions=versions,
        )
        context.save()
        print(f"запусков к выполнению: {len(jobs)}, уже готово: {len(done)}")
        # Первое задание Codex — одно, до пула: если Codex обновит токен, новая
        # копия вернётся в auth.json раньше, чем остальные запуски её скопируют.
        first = [j for j in jobs if j.model == CODEX_MODEL][:1]
        if arguments.workers == 1:
            first = []
        rest = [j for j in jobs if not any(j is f for f in first)]

        def work(job: Job) -> None:
            run_job(job, context)

        interrupted = run_jobs(
            first, work, 1, context.stop, context.interrupted
        ) or run_jobs(rest, work, arguments.workers, context.stop, context.interrupted)
        context.save()

    if interrupted:
        print(
            f"прервано: сделанное сохранено в {runs_path}; прерванные попытки"
            " не тратят бюджет",
            file=sys.stderr,
        )
        return 130

    wanted = {
        (task_id, model, variant)
        for task_id in only
        for model in models
        for variant in variants
    }
    complete = {
        (r["id"], r["model"], r["variant"])
        for r in records
        if hs.run_problem(r, out_dir) is None
    }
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
        spent: dict[tuple[str, str, str], int] = {}
        for record in records:
            if counts_toward_budget(record):
                key = (record["id"], record["model"], record["variant"])
                spent[key] = spent.get(key, 0) + 1
        for key in missing:
            note = " (попытки исчерпаны)" if spent.get(key, 0) >= MAX_ATTEMPTS else ""
            print(f"  {' '.join(key)}{note}", file=sys.stderr)
        return 1
    print(f"готово: {len(wanted)} сочетаний, {runs_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
