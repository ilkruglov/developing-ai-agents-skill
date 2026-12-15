"""Чистый запуск CLI агента в замерах: окружение, каталог запуска, разбор вывода.

Общая часть замеров, где `claude -p` или `codex exec` — испытуемый, а не
помощник: прогон трудного набора и его оценка. Отдельный модуль нужен, чтобы
трудный набор переносился в соседний репозиторий вместе с этим файлом, без
замера срабатывания.

Имена и тексты функций и констант — те же, что в
`scripts/measure_triggering.py` репозитория developing-ai-agents: замер
срабатывания нарочно не импортирует локальные модули (его запускают и через
`python3 -m scripts.measure_triggering`). Расхождение копий ловит тест
`tests/test_cli_isolation.py`.

- `isolated_env` убирает переменные родительской сессии (`CLAUDE*`,
  `CODEX_COMPANION*`) и те, что меняют поведение, и оставляет авторизацию,
  провайдера, каталог настроек и сеть;
- `check_neutral` проверяет, что каталог запуска и его предки не дают модели
  контекста проекта: git, CLAUDE.md, AGENTS.md, .claude;
- `ISOLATION_FLAGS` — флаги `claude -p` без пользовательских настроек и
  MCP-серверов;
- `run_subprocess` запускает процесс с таймаутом и сохраняет частичный вывод;
- `_events` и `_result_reason` разбирают построчный JSON вывода.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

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


class NotNeutralError(RuntimeError):
    pass


@dataclass(frozen=True)
class Completed:
    """Итог процесса; returncode None — процесс убит по таймауту."""

    returncode: int | None
    stdout: str
    stderr: str


Runner = Callable[[Sequence[str], Path, Mapping[str, str], float], Completed]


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


def _result_reason(result: Mapping[str, Any] | None) -> str:
    """Текст причины из события result: поле result и массив errors."""
    if result is None:
        return ""
    parts = [str(result["result"])] if result.get("result") else []
    errors = result.get("errors")
    if isinstance(errors, list):
        parts += [str(error) for error in errors]
    return "; ".join(parts)[:300]


def _git(repo: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *arguments],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
