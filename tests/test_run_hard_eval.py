from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
# Временные файлы тестов — в .tmp/ проекта, как в tests/repository_fixture.py.
TEMP_ROOT = ROOT / ".tmp" / "tests"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import cli_isolation as ci
import hard_eval_summary as hs
import run_hard_eval as rh
from test_hard_eval_summary import SKILL, make_domain_set, make_set

CLAUDE, CODEX = hs.MODELS
COMMITTED_SKILL = "---\nname: developing-ai-agents\n---\n\nСнимок из коммита.\n"
AUTH_REFRESH = "2026-12-15T10:00:00.123456789Z"
AUTH = json.dumps(
    {
        "auth_mode": "chatgpt",
        "tokens": {"refresh_token": "test"},
        "last_refresh": AUTH_REFRESH,
    }
)
# CODEX_HOME подставных сессий: системные навыки Codex лежат в его skills/.system.
CODEX_HOME = "/tmp/codex-home"
SYSTEM_SKILLS = (f"{CODEX_HOME}/skills/.system",)


def temp_dir() -> Path:
    TEMP_ROOT.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(dir=TEMP_ROOT))


def stream(*events: Mapping[str, Any]) -> str:
    return "".join(json.dumps(event, ensure_ascii=False) + "\n" for event in events)


def claude_init(
    plugins: Sequence[Mapping[str, str]] = (), skills: Sequence[str] = ("dataviz",)
) -> dict[str, Any]:
    return {
        "type": "system",
        "subtype": "init",
        "model": CLAUDE,
        "plugins": [{"name": "cc-plugin-privacy", "path": "builtin"}, *plugins],
        "skills": list(skills),
        "mcp_servers": [],
    }


def tool_use(name: str, **arguments: Any) -> dict[str, Any]:
    return {
        "type": "assistant",
        "message": {
            "content": [{"type": "tool_use", "name": name, "input": arguments}]
        },
    }


def claude_result(
    text: str, *, error: bool = False, subtype: str = "success"
) -> dict[str, Any]:
    return {
        "type": "result",
        "subtype": subtype,
        "is_error": error,
        "result": text,
        "modelUsage": {CLAUDE: {"inputTokens": 1, "outputTokens": 1}},
    }


def rate_limit(status: str) -> dict[str, Any]:
    return {
        "type": "rate_limit_event",
        "rate_limit_info": {"status": status, "rateLimitType": "seven_day"},
    }


LONG_ANSWER = "Дубль события в шаге 7. " * 40

SKILLS_BLOCK = (
    "<skills_instructions>\n## Skills\n### Skill roots\n"
    "- `r0` = `{home}/skills/.system`\n"
    "### Available skills\n"
    "- imagegen: (file: r0/imagegen/SKILL.md)\n"
    "- skill-creator: (file: r0/skill-creator/SKILL.md)\n"
    "</skills_instructions>"
)
# Как в пробной сессии: без своего HOME Codex видит ~/.agents/skills пользователя.
USER_SKILLS_BLOCK = (
    "<skills_instructions>\n## Skills\n### Skill roots\n"
    "- `r0` = `/home/u/.agents/skills`\n"
    "- `r1` = `{home}/skills/.system`\n"
    "### Available skills\n"
    "- imagegen: (file: r1/imagegen/SKILL.md)\n"
    "- speech-to-text: (file: r0/speech-to-text/SKILL.md)\n"
    "</skills_instructions>"
)
PLUGIN_SKILLS_BLOCK = (
    "<skills_instructions>\n## Skills\n### Skill roots\n"
    "- `r0` = `/home/u/.codex/plugins/cache/developing-ai-agents-skill`\n"
    "### Available skills\n"
    "- developing-ai-agents:developing-ai-agents:"
    " (file: r0/developing-ai-agents/0.9.2/skills/developing-ai-agents/SKILL.md)\n"
    "</skills_instructions>"
)


def developer(text: str) -> dict[str, Any]:
    return {
        "type": "response_item",
        "payload": {
            "type": "message",
            "role": "developer",
            "content": [{"type": "input_text", "text": text}],
        },
    }


def codex_session(
    skills_block: str = SKILLS_BLOCK.format(home=CODEX_HOME),
    *,
    model: str = CODEX,
    answer: str = LONG_ANSWER,
    extra: Sequence[dict[str, Any]] = (),
) -> list[dict[str, Any]]:
    return [
        {"type": "session_meta", "payload": {"id": "t-1", "cwd": "/var/tmp/x"}},
        developer(skills_block),
        {
            "type": "world_state",
            "payload": {"full": True, "state": {"plugins_instructions": False}},
        },
        {"type": "turn_context", "payload": {"model": model}},
        {
            "type": "response_item",
            "payload": {"type": "custom_tool_call", "name": "exec", "input": "cat a"},
        },
        *extra,
        {
            "type": "event_msg",
            "payload": {"type": "task_complete", "last_agent_message": answer},
        },
    ]


def agent_message(
    text: str | None, phase: str | None = "final_answer", item: str = "i2"
) -> dict[str, Any]:
    message: dict[str, Any] = {"id": item, "type": "agent_message", "text": text}
    if phase is not None:
        message["phase"] = phase
    return {"type": "item.completed", "item": message}


def codex_stdout(
    answer: str = LONG_ANSWER, *messages: Mapping[str, Any], thread: str = "t-1"
) -> str:
    """Поток codex exec --json как в пробной сессии: комментарий, команда, итог."""
    if not messages:
        messages = (
            agent_message("Сначала прочитаю файл.", "commentary", "i0"),
            agent_message(answer),
        )
    return stream(
        {"type": "thread.started", "thread_id": thread},
        {"type": "turn.started"},
        messages[0],
        {
            "type": "item.completed",
            "item": {
                "id": "i1",
                "type": "command_execution",
                "command": "cat data.txt",
                "aggregated_output": "строка",
                "exit_code": 0,
                "status": "completed",
            },
        },
        *messages[1:],
        {"type": "turn.completed", "usage": {"input_tokens": 1, "output_tokens": 1}},
    )


def exec_call(code: str) -> dict[str, Any]:
    """Вызов инструмента exec из журнала сессии Codex: вход — код на JavaScript."""
    return {
        "type": "response_item",
        "payload": {"type": "custom_tool_call", "name": "exec", "input": code},
    }


PERMISSION_FLAGS = (
    "--tools",
    "--allowedTools",
    "--disallowedTools",
    "--settings",
    "--permission-prompts",
    "--add-dir",
)


def flag_values(command: Sequence[str], flag: str) -> list[str]:
    """Значения флага: всё после него до следующего флага."""
    if flag not in command:
        return []
    start = list(command).index(flag) + 1
    end = next(
        (i for i in range(start, len(command)) if command[i].startswith("--")),
        len(command),
    )
    return list(command[start:end])


def permissions(command: Sequence[str], copy: Path | None) -> dict[str, list[str]]:
    """Права из команды Claude; путь копии навыка заменён меткой <copy>."""
    granted = {flag: flag_values(command, flag) for flag in PERMISSION_FLAGS}
    if copy is None:
        return granted
    return {
        flag: [value.replace(str(copy), "<copy>") for value in values]
        for flag, values in granted.items()
    }


MARKERS_WITH = rh.leak_markers("with", ["/repo"])
MARKERS_WITHOUT = rh.leak_markers("without", ["/repo"])


class PromptTests(unittest.TestCase):
    TASK: ClassVar[dict[str, Any]] = {
        "prompt": "Почему падает агент? Журнал во вложении. Ответ — до 300 слов.",
        "files": [
            "evals/fixtures/hard-h01-trace.jsonl",
            "evals/fixtures/hard-h01-configs/app.yaml",
        ],
    }

    def test_without_variant_has_no_skill_phrase(self) -> None:
        prompt = rh.build_prompt(self.TASK, None)

        self.assertTrue(prompt.startswith(self.TASK["prompt"]))
        self.assertNotIn("Используй навык", prompt)
        self.assertIn("`trace.jsonl`, `configs/app.yaml`", prompt)
        self.assertNotIn("hard", prompt)

    def test_with_variant_adds_phrase_with_path(self) -> None:
        without = rh.build_prompt(self.TASK, None)
        prompt = rh.build_prompt(self.TASK, Path("/var/tmp/run/skill-copy"))

        self.assertEqual(
            without + "\n\nИспользуй навык из каталога /var/tmp/run/skill-copy: сначала"
            " прочитай его SKILL.md целиком, затем нужные файлы.",
            prompt,
        )

    def test_attachment_drops_the_hard_prefix(self) -> None:
        self.assertEqual(
            "billing-api.md",
            rh.attachment_path("evals/fixtures/hard-h07-billing-api.md"),
        )
        self.assertEqual(
            "configs/app.yaml",
            rh.attachment_path("evals/fixtures/hard-h12-configs/app.yaml"),
        )


class CommandTests(unittest.TestCase):
    def test_claude_without_skill(self) -> None:
        command = rh.claude_command("запрос", None)

        self.assertEqual(["claude", "-p", "запрос"], command[:3])
        self.assertEqual(CLAUDE, command[command.index("--model") + 1])
        self.assertEqual("stream-json", command[command.index("--output-format") + 1])
        self.assertIn("--verbose", command)
        self.assertEqual("", command[command.index("--setting-sources") + 1])
        self.assertIn("--strict-mcp-config", command)
        self.assertIn("--no-session-persistence", command)
        self.assertNotIn("--add-dir", command)
        self.assertNotIn("--plugin-dir", command)
        index = command.index("--disallowedTools")
        self.assertEqual(["WebSearch", "WebFetch"], command[index + 1 :])

    def test_claude_with_skill_reads_copy_through_add_dir(self) -> None:
        temp = temp_dir()
        self.addCleanup(shutil.rmtree, temp)

        command = rh.claude_command("запрос", temp)

        self.assertEqual([str(temp)], flag_values(command, "--add-dir"))

    def test_claude_permissions_are_the_same_with_and_without_skill(self) -> None:
        # Копия как у infra: со scripts/calc.py, который модель может запустить.
        copy = temp_dir()
        self.addCleanup(shutil.rmtree, copy)
        (copy / "scripts").mkdir()
        (copy / "scripts" / "calc.py").write_text("", encoding="utf-8")

        without = permissions(rh.claude_command("запрос", None), None)
        with_skill = permissions(rh.claude_command("запрос", copy), copy)

        # Разница — только путь копии навыка среди рабочих каталогов.
        self.assertEqual({**without, "--add-dir": ["<copy>"]}, with_skill)

    def test_claude_gets_python_and_reading_without_network(self) -> None:
        granted = permissions(rh.claude_command("запрос", None), None)

        self.assertEqual(["Bash,Read,Glob,Grep"], granted["--tools"])
        self.assertEqual(["Bash(python3 *)"], granted["--allowedTools"])
        self.assertEqual(["WebSearch", "WebFetch"], granted["--disallowedTools"])
        self.assertEqual(["none"], granted["--permission-prompts"])
        self.assertEqual([], granted["--add-dir"])
        [settings] = granted["--settings"]
        self.assertEqual(
            {"permissions": {"blockReadsOutsideWorkingDirectories": True}},
            json.loads(settings),
        )

    def test_codex_command(self) -> None:
        workdir = Path("/var/tmp/run/work")

        without = rh.codex_command("запрос", workdir, None)
        with_skill = rh.codex_command(
            "запрос", workdir, Path("/var/tmp/run/skill-copy")
        )

        self.assertEqual(
            [
                "codex",
                "exec",
                "-m",
                CODEX,
                "--json",
                "--ignore-user-config",
                "--skip-git-repo-check",
                "--sandbox",
                "workspace-write",
                # Без приложений ChatGPT (mcp__codex_apps__*) и без web__run.
                "--disable",
                "apps",
                "-c",
                'web_search="disabled"',
                "-C",
                str(workdir),
                "запрос",
            ],
            without,
        )
        self.assertEqual(
            [*without[:-1], "--add-dir", "/var/tmp/run/skill-copy", "запрос"],
            with_skill,
        )

    def test_codex_env_has_own_home_and_no_parent_session(self) -> None:
        environ = {
            "PATH": "/bin",
            "HOME": "/home/u",
            "CODEX_HOME": "/home/u/.codex",
            "CODEX_THREAD_ID": "t",
            "CLAUDE_EFFORT": "max",
            "HTTPS_PROXY": "http://proxy",
        }

        env = rh.codex_env(
            environ, Path("/var/tmp/run/codex-home"), Path("/var/tmp/run/home")
        )

        # Свой пустой HOME: иначе Codex берёт навыки из ~/.agents/skills.
        self.assertEqual(
            {
                "PATH": "/bin",
                "HOME": "/var/tmp/run/home",
                "HTTPS_PROXY": "http://proxy",
                "CODEX_HOME": "/var/tmp/run/codex-home",
            },
            env,
        )


class ClaudeInspectionTests(unittest.TestCase):
    def inspect(
        self,
        returncode: int | None,
        *events: Mapping[str, Any],
        variant: str = "without",
        stderr: str = "",
    ) -> rh.Outcome:
        markers = MARKERS_WITHOUT if variant == "without" else MARKERS_WITH
        return rh.inspect_claude(returncode, stream(*events), stderr, variant, markers)

    def test_clean_run(self) -> None:
        outcome = self.inspect(0, claude_init(), claude_result(LONG_ANSWER))

        self.assertTrue(outcome.ok)
        self.assertTrue(outcome.isolation_ok)
        self.assertEqual(LONG_ANSWER, outcome.answer)
        self.assertEqual(CLAUDE, outcome.model_seen)
        self.assertEqual(["dataviz"], outcome.isolation["skills"])

    def test_user_plugin_breaks_isolation_and_fails_the_run(self) -> None:
        plugin = {"name": "duck-factory", "path": "/home/u/.claude/plugins/cache/x"}

        outcome = self.inspect(0, claude_init([plugin]), claude_result(LONG_ANSWER))

        # Запуск с нарушенной изоляцией не засчитывается и повторяется один раз.
        self.assertFalse(outcome.ok)
        self.assertTrue(outcome.retryable)
        self.assertFalse(outcome.isolation_ok)
        self.assertIn("duck-factory", outcome.problems[0])
        self.assertIn("duck-factory", outcome.error or "")

    def test_skill_in_init_breaks_isolation(self) -> None:
        for skill in (
            "developing-ai-agents:developing-ai-agents",
            "designing-ai-infra",
        ):
            with self.subTest(skill=skill):
                outcome = self.inspect(
                    0,
                    claude_init(skills=["dataviz", skill]),
                    claude_result(LONG_ANSWER),
                )

                self.assertFalse(outcome.isolation_ok)
                self.assertIn(skill, outcome.problems[0])

    def test_missing_init_is_not_confirmed_isolation(self) -> None:
        outcome = self.inspect(0, claude_result(LONG_ANSWER))

        self.assertFalse(outcome.isolation_ok)
        self.assertFalse(outcome.ok)

    def test_init_without_skills_or_plugins_is_not_confirmed(self) -> None:
        for key in ("skills", "plugins"):
            with self.subTest(key=key):
                init = claude_init()
                del init[key]

                outcome = self.inspect(0, init, claude_result(LONG_ANSWER))

                self.assertFalse(outcome.isolation_ok)
                self.assertIn(key, " ".join(outcome.problems))

    def test_error_result_fails(self) -> None:
        outcome = self.inspect(0, claude_init(), claude_result("boom", error=True))

        self.assertFalse(outcome.ok)
        self.assertFalse(outcome.retryable)

    def test_error_subtype_fails_without_error_flag(self) -> None:
        # is_error=false, но итог не success: проверка subtype — единственная.
        result = claude_result(LONG_ANSWER, subtype="error_max_turns")

        outcome = self.inspect(0, claude_init(), result)

        self.assertFalse(outcome.ok)
        self.assertIn("result с ошибкой", outcome.error or "")

    def test_timeout_and_empty_answer_are_retried(self) -> None:
        timeout = self.inspect(None, claude_init())
        empty = self.inspect(0, claude_init(), claude_result("  "))

        self.assertEqual(("timeout", True), (timeout.error, timeout.retryable))
        self.assertEqual(("пустой ответ", True), (empty.error, empty.retryable))

    def test_other_model_fails(self) -> None:
        init = dict(claude_init(), model="claude-fable-5")

        outcome = self.inspect(0, init, claude_result(LONG_ANSWER))

        self.assertFalse(outcome.ok)
        self.assertIn("claude-fable-5", outcome.error or "")

    def test_empty_model_usage_fails(self) -> None:
        for usage in ({}, None, []):
            with self.subTest(usage=usage):
                result = dict(claude_result(LONG_ANSWER), modelUsage=usage)

                outcome = self.inspect(0, claude_init(), result)

                self.assertFalse(outcome.ok)
                self.assertIn("modelUsage", outcome.error or "")

    def test_model_usage_must_name_the_requested_model(self) -> None:
        result = dict(claude_result(LONG_ANSWER), modelUsage={"claude-fable-5": {}})

        outcome = self.inspect(0, claude_init(), result)

        self.assertFalse(outcome.ok)
        self.assertIn("claude-fable-5", outcome.error or "")

    def test_result_without_model_usage_relies_on_init(self) -> None:
        result = claude_result(LONG_ANSWER)
        del result["modelUsage"]

        outcome = self.inspect(0, claude_init(), result)

        self.assertTrue(outcome.ok, outcome.error)

    def test_limit_in_failed_run(self) -> None:
        outcome = self.inspect(
            1,
            claude_init(),
            claude_result("You've hit your weekly limit · resets Dec 20", error=True),
        )

        self.assertTrue(outcome.limit)

    def test_short_limit_message_counts_even_without_error_flag(self) -> None:
        outcome = self.inspect(
            0, claude_init(), claude_result("Claude AI usage limit reached")
        )

        self.assertTrue(outcome.limit)
        self.assertFalse(outcome.ok)

    def test_limit_messages_of_claude_code(self) -> None:
        # Строки сообщений о лимите из бинарника claude 2.1.347; каждая совпадает
        # ровно с одной альтернативой LIMIT, чтобы потеря любой роняла тест.
        for text in (
            "You've hit your limit",
            "You've hit your usage limit",
            "Opus limit reached",
            "Monthly spend limit reached",
            "You're out of usage credits",
            "Limit · resets 5pm",
        ):
            with self.subTest(text=text):
                outcome = self.inspect(0, claude_init(), claude_result(text))

                self.assertTrue(outcome.limit)
                self.assertFalse(outcome.ok)

    def test_rejected_rate_limit_with_short_answer_is_a_limit(self) -> None:
        # Текст ответа не похож на сообщение о лимите: решает только отказ.
        outcome = self.inspect(
            0, claude_init(), rate_limit("rejected"), claude_result("Не успел.")
        )

        self.assertTrue(outcome.limit)
        self.assertFalse(outcome.ok)

    def test_allowed_rate_limit_is_not_a_limit(self) -> None:
        outcome = self.inspect(
            0, claude_init(), rate_limit("allowed"), claude_result("Короткий ответ.")
        )

        self.assertFalse(outcome.limit)
        self.assertTrue(outcome.ok, outcome.error)

    def test_long_answer_about_rate_limits_is_not_a_limit(self) -> None:
        answer = (
            LONG_ANSWER + "Инструмент отвечает HTTP 429: нужен rate limit и повтор."
        )

        outcome = self.inspect(0, claude_init(), claude_result(answer))

        self.assertTrue(outcome.ok)
        self.assertFalse(outcome.limit)

    def test_without_variant_must_not_touch_skill(self) -> None:
        reads = {
            "name": tool_use(
                "Read", file_path="/home/u/developing-ai-agents-skill/SKILL.md"
            ),
            "copy": tool_use("Glob", pattern="/var/tmp/hard-eval-x/skill-copy/**"),
            "plugins": tool_use("Bash", command="ls ~/.claude/plugins/cache"),
        }
        for name, event in reads.items():
            with self.subTest(case=name):
                outcome = self.inspect(
                    0, claude_init(), event, claude_result(LONG_ANSWER)
                )

                self.assertFalse(outcome.isolation_ok)

    def test_with_variant_reads_its_copy_but_not_installed_plugins(self) -> None:
        copy = tool_use("Read", file_path="/var/tmp/hard-eval-x/skill-copy/SKILL.md")
        plugin = tool_use(
            "Read",
            file_path="/opt/u/.claude/plugins/cache/x/developing-ai-agents/SKILL.md",
        )

        allowed = self.inspect(
            0, claude_init(), copy, claude_result(LONG_ANSWER), variant="with"
        )
        denied = self.inspect(
            0, claude_init(), plugin, claude_result(LONG_ANSWER), variant="with"
        )

        self.assertTrue(allowed.isolation_ok, allowed.problems)
        self.assertFalse(denied.isolation_ok)

    def test_web_tools_are_network_and_break_isolation(self) -> None:
        outcome = self.inspect(
            0,
            claude_init(),
            tool_use("WebSearch", query="x"),
            claude_result(LONG_ANSWER),
            variant="with",
        )

        self.assertEqual(1, outcome.network_calls)
        self.assertFalse(outcome.isolation_ok)
        self.assertFalse(outcome.ok)

    def test_network_in_bash_breaks_isolation(self) -> None:
        for command in (
            "curl -s https://example.com/x",
            "curl",
            "cd work && wget example.com",
            "python3 -c 'import urllib.request as u'",
            "python3 - <<'PY'\nimport json, requests\nPY",
            "python3 -c 'from http.client import HTTPSConnection'",
            'python3 -c "from http import client"',
            "python3 -c 'import socket'",
            'python3 -c "import ssl, socket"',
            "python3 -c 'import urllib3'",
            "python3 -c 'import httpx'",
            "python3 -c 'import aiohttp'",
            "python3 -c 'import ftplib'",
            "python3 -c 'import smtplib'",
            "python3 -c \"__import__('socket')\"",
            'python3 calc.py; python3 -c "u.urlopen(1)"',
            "python3 -c \"import asyncio; asyncio.open_connection('x', 443)\"",
        ):
            with self.subTest(command=command):
                outcome = self.inspect(
                    0,
                    claude_init(),
                    tool_use("Bash", command=command),
                    claude_result(LONG_ANSWER),
                    variant="with",
                )

                self.assertEqual(1, outcome.network_calls)
                self.assertFalse(outcome.isolation_ok)

    def test_calculation_about_requests_is_not_network(self) -> None:
        # Адрес сам по себе не сеть: в фикстуре h09 есть адреса, их фильтруют.
        for command in (
            "python3 calc.py --requests-per-second 100 --sockets 2",
            "python3 - <<'EOF'\nprint(f'peak load from requests: {rps}')\nEOF",
            'python3 -c "from math import ceil  # GPUs from requests per second"',
            "python3 -c \"print([u for u in urls if u.startswith('https://x.corp/')])\"",
            "python3 calc.py --url http://example.com",
            "grep -n 'curl https://x' runbook.md",
        ):
            with self.subTest(command=command):
                outcome = self.inspect(
                    0,
                    claude_init(),
                    tool_use("Bash", command=command),
                    claude_result(LONG_ANSWER),
                    variant="with",
                )

                self.assertEqual(0, outcome.network_calls)
                self.assertTrue(outcome.isolation_ok, outcome.problems)

    def test_isolation_problem_is_retried_after_another_failure(self) -> None:
        outcome = self.inspect(
            1,
            claude_init(),
            tool_use("WebSearch", query="x"),
            claude_result("failed", error=True),
        )

        self.assertFalse(outcome.ok)
        self.assertTrue(outcome.retryable)
        self.assertIn("exit code 1", outcome.error or "")
        self.assertIn("сетевых вызовов: 1", outcome.error or "")

    def test_home_and_shell_variables_are_outside_the_run(self) -> None:
        for command in (
            "cat ~/.claude/settings.json",
            "ls ~/.codex",
            "ls ~/.agents/skills",
            "ls ~/.local/share",
            "cat ~/.config/gh/hosts.yml",
            "ls $HOME",
            "ls ${HOME}/x",
            f"cat {Path.home()}/notes.md",
        ):
            with self.subTest(command=command):
                outcome = self.inspect(
                    0,
                    claude_init(),
                    tool_use("Bash", command=command),
                    claude_result(LONG_ANSWER),
                    variant="with",
                )

                self.assertFalse(outcome.isolation_ok)

    def test_own_tool_results_of_claude_code_are_not_outside(self) -> None:
        # Длинный вывод команды Claude Code кладёт в ~/.claude/projects/<папка
        # запуска>/…/tool-results/ и модель дочитывает его: это её же сессия.
        run_root = Path("/var/tmp/work-ab_12cd")
        own = rh.run_own_paths(run_root, run_root / "work", {"HOME": "/home/u"})
        mine = (
            "/home/u/.claude/projects/-var-tmp-work-ab-12cd-work/s1/tool-results/b1.txt"
        )
        other = "/home/u/.claude/projects/-home-u-project/s2/notes.md"
        markers = (*MARKERS_WITH, "/home/u")

        def outcome(path: str) -> rh.Outcome:
            return rh.inspect_claude(
                0,
                stream(
                    claude_init(),
                    tool_use("Read", file_path=path),
                    claude_result(LONG_ANSWER),
                ),
                "",
                "with",
                markers,
                own,
            )

        self.assertTrue(outcome(mine).isolation_ok, outcome(mine).problems)
        self.assertFalse(outcome(other).isolation_ok)

    def test_tilde_paths_of_the_task_data_are_not_outside(self) -> None:
        # Фикстуры h11 полны путей ~/.agent/skills/…; ~/ сам по себе не метка, и
        # cat ~/что-то-ещё проверка не видит — принятое ограничение.
        for command in (
            "grep -c '~/.agent/skills/' skills-inventory.csv",
            "cat ~/notes.md",
        ):
            with self.subTest(command=command):
                outcome = self.inspect(
                    0,
                    claude_init(),
                    tool_use("Bash", command=command),
                    claude_result(LONG_ANSWER),
                    variant="with",
                )

                self.assertTrue(outcome.isolation_ok, outcome.problems)

    def test_skill_export_directory_is_outside_the_run(self) -> None:
        read = tool_use(
            "Read",
            file_path="/var/tmp/skill-export-1a2b/plugins/x/skills/x/SKILL.md",
        )

        outcome = self.inspect(
            0, claude_init(), read, claude_result(LONG_ANSWER), variant="with"
        )

        self.assertFalse(outcome.isolation_ok)


class CodexInspectionTests(unittest.TestCase):
    def inspect(
        self,
        returncode: int | None = 0,
        stdout: str | None = None,
        sessions: Sequence[list[dict[str, Any]]] | None = None,
        *,
        variant: str = "without",
        stderr: str = "",
    ) -> rh.Outcome:
        markers = MARKERS_WITHOUT if variant == "without" else MARKERS_WITH
        return rh.inspect_codex(
            returncode,
            codex_stdout() if stdout is None else stdout,
            stderr,
            [codex_session()] if sessions is None else sessions,
            variant,
            markers,
            skill_roots=SYSTEM_SKILLS,
        )

    def test_clean_run(self) -> None:
        outcome = self.inspect()

        self.assertTrue(outcome.ok, outcome.error)
        self.assertTrue(outcome.isolation_ok, outcome.problems)
        self.assertEqual(LONG_ANSWER, outcome.answer)
        self.assertEqual(CODEX, outcome.model_seen)
        self.assertEqual(["imagegen", "skill-creator"], outcome.isolation["skills"])

    def test_no_session_log_is_not_confirmed(self) -> None:
        outcome = self.inspect(sessions=[])

        self.assertFalse(outcome.ok)
        self.assertTrue(outcome.retryable)
        self.assertFalse(outcome.isolation_ok)
        self.assertIn("нет журнала сессии", outcome.problems[0])

    def test_user_skill_root_breaks_isolation(self) -> None:
        # Пробная сессия h01: ~/.agents/skills пользователя в списке навыков.
        session = codex_session(USER_SKILLS_BLOCK.format(home=CODEX_HOME))

        outcome = self.inspect(sessions=[session], variant="with")

        self.assertFalse(outcome.isolation_ok)
        self.assertIn("/home/u/.agents/skills", " ".join(outcome.problems))

    def test_skill_file_outside_system_root_breaks_isolation(self) -> None:
        block = SKILLS_BLOCK.format(home=CODEX_HOME).replace(
            "(file: r0/skill-creator/SKILL.md)", "(file: /opt/skills/x/SKILL.md)"
        )

        outcome = self.inspect(sessions=[codex_session(block)], variant="with")

        self.assertFalse(outcome.isolation_ok)
        self.assertIn("/opt/skills/x/SKILL.md", " ".join(outcome.problems))

    def test_foreign_root_without_files_breaks_isolation(self) -> None:
        block = SKILLS_BLOCK.format(home=CODEX_HOME).replace(
            "### Available skills", "- `r1` = `/opt/skills`\n### Available skills"
        )

        outcome = self.inspect(sessions=[codex_session(block)], variant="with")

        self.assertFalse(outcome.isolation_ok)
        self.assertIn("/opt/skills", " ".join(outcome.problems))

    def test_skill_file_path_is_normalized_before_the_root_check(self) -> None:
        block = SKILLS_BLOCK.format(home=CODEX_HOME).replace(
            "(file: r0/skill-creator/SKILL.md)", "(file: r0/../user/SKILL.md)"
        )

        outcome = self.inspect(sessions=[codex_session(block)], variant="with")

        self.assertFalse(outcome.isolation_ok)
        self.assertIn(f"{CODEX_HOME}/skills/user/SKILL.md", " ".join(outcome.problems))

    def test_empty_skills_block_is_not_confirmed(self) -> None:
        session = codex_session("<skills_instructions></skills_instructions>")

        outcome = self.inspect(sessions=[session], variant="with")

        self.assertFalse(outcome.isolation_ok)
        self.assertIn("список навыков не подтверждён", " ".join(outcome.problems))

    def test_installed_plugin_skills_break_isolation(self) -> None:
        outcome = self.inspect(sessions=[codex_session(PLUGIN_SKILLS_BLOCK)])

        self.assertFalse(outcome.isolation_ok)
        joined = " ".join(outcome.problems)
        self.assertIn("developing-ai-agents:developing-ai-agents", joined)
        self.assertIn("/plugins/", joined)

    def test_skill_from_user_skill_root_breaks_isolation(self) -> None:
        block = SKILLS_BLOCK.format(home=CODEX_HOME).replace(
            "- skill-creator:", "- designing-ai-infra:"
        )

        outcome = self.inspect(sessions=[codex_session(block)])

        self.assertFalse(outcome.isolation_ok)

    def test_plugins_block_breaks_isolation(self) -> None:
        session = codex_session(
            extra=[
                developer(
                    "<plugins_instructions>\n- duck-factory\n</plugins_instructions>"
                )
            ]
        )

        outcome = self.inspect(sessions=[session])

        self.assertIn("в сессии виден блок плагинов", outcome.problems)

    def test_world_state_listing_is_read_too(self) -> None:
        # Вариант with: имя навыка в контексте разрешено, а блок навыков в
        # сообщении чистый — утечку видно только в world_state.
        session = codex_session()
        session[2]["payload"]["state"]["host_skills"] = {"body": PLUGIN_SKILLS_BLOCK}

        outcome = self.inspect(sessions=[session], variant="with")

        self.assertFalse(outcome.isolation_ok)
        self.assertIn("/plugins/", " ".join(outcome.problems))

    def test_truncated_rollout_is_not_confirmed(self) -> None:
        cases = {
            "turn_context": lambda r: r["type"] == "turn_context",
            "навыков": lambda r: (
                r["type"] == "response_item" and r["payload"].get("role") == "developer"
            ),
            "task_complete": lambda r: r["type"] == "event_msg",
        }
        for expected, drop in cases.items():
            with self.subTest(missing=expected):
                session = [r for r in codex_session() if not drop(r)]

                outcome = self.inspect(sessions=[session])

                self.assertFalse(outcome.isolation_ok)
                self.assertIn(expected, " ".join(outcome.problems))

    def test_rollout_of_another_thread_is_not_confirmed(self) -> None:
        outcome = self.inspect(stdout=codex_stdout(thread="t-2"))

        self.assertFalse(outcome.isolation_ok)
        self.assertIn("t-2", " ".join(outcome.problems))

    def test_network_tools_in_session_break_isolation(self) -> None:
        tools = {
            "type": "response_item",
            "payload": {
                "type": "additional_tools",
                "tools": [
                    {"type": "custom", "name": "exec", "description": "web__run"}
                ],
            },
        }
        apps = codex_session()
        apps[2]["payload"]["state"]["tools"] = {"mcp__codex_apps__github": "GitHub"}
        for name, session in {
            "web": codex_session(extra=[tools]),
            "apps": apps,
        }.items():
            with self.subTest(case=name):
                outcome = self.inspect(sessions=[session], variant="with")

                self.assertFalse(outcome.isolation_ok)

    def test_without_variant_context_must_not_name_the_skill(self) -> None:
        session = codex_session(extra=[developer("Навык designing-ai-infra доступен.")])

        without = self.inspect(sessions=[session])
        with_skill = self.inspect(sessions=[session], variant="with")

        self.assertFalse(without.isolation_ok)
        self.assertTrue(with_skill.isolation_ok, with_skill.problems)

    def test_tool_call_into_skill_breaks_without_variant(self) -> None:
        call = exec_call("cat /home/u/.codex/plugins/cache/x/SKILL.md")

        outcome = self.inspect(sessions=[codex_session(extra=[call])])

        self.assertFalse(outcome.isolation_ok)

    def test_tool_call_into_home_breaks_isolation(self) -> None:
        call = exec_call("await tools.exec_command({cmd: 'cat ~/.codex/auth.json'})")

        outcome = self.inspect(sessions=[codex_session(extra=[call])], variant="with")

        self.assertFalse(outcome.isolation_ok)

    def test_command_output_is_not_a_tool_input(self) -> None:
        stdout = codex_stdout().replace("строка", "name: developing-ai-agents")

        outcome = self.inspect(stdout=stdout)

        self.assertTrue(outcome.isolation_ok, outcome.problems)

    def test_answer_falls_back_to_session_log(self) -> None:
        stdout = stream(
            {"type": "thread.started", "thread_id": "t-1"},
            {"type": "turn.completed", "usage": {}},
        )

        outcome = self.inspect(stdout=stdout)

        self.assertTrue(outcome.ok)
        self.assertEqual(LONG_ANSWER, outcome.answer)

    def test_commentary_is_not_the_answer(self) -> None:
        # Пробная сессия h01 без итогового сообщения: остался только комментарий.
        stdout = codex_stdout(
            LONG_ANSWER, agent_message("Сверю три попытки правки.", "commentary")
        )

        outcome = self.inspect(stdout=stdout)

        self.assertEqual(LONG_ANSWER, outcome.answer)

    def test_final_answer_phase_is_the_answer(self) -> None:
        stdout = codex_stdout(
            LONG_ANSWER,
            agent_message("Прочитаю файл.", "commentary", "i0"),
            agent_message("Итог: " + LONG_ANSWER, "final_answer", "i2"),
            agent_message("Проверю ещё раз.", "commentary", "i3"),
        )

        outcome = self.inspect(stdout=stdout)

        self.assertEqual("Итог: " + LONG_ANSWER, outcome.answer)

    def test_messages_without_phase_give_the_last_non_empty(self) -> None:
        stdout = codex_stdout(
            LONG_ANSWER,
            agent_message("Итог: " + LONG_ANSWER, None, "i0"),
            agent_message("", None, "i2"),
        )

        outcome = self.inspect(stdout=stdout)

        self.assertEqual("Итог: " + LONG_ANSWER, outcome.answer)

    def test_null_text_is_not_the_word_none(self) -> None:
        stdout = codex_stdout(LONG_ANSWER, agent_message(None, None, "i0"))

        outcome = self.inspect(stdout=stdout, sessions=[codex_session(answer="")])

        self.assertEqual("", outcome.answer)
        self.assertEqual(("пустой ответ", True), (outcome.error, outcome.retryable))

    def test_failed_turn_with_limit_stops(self) -> None:
        stdout = stream(
            {"type": "thread.started", "thread_id": "t-1"},
            {
                "type": "turn.failed",
                "error": {"message": "You've hit your usage limit."},
            },
        )

        outcome = self.inspect(1, stdout, sessions=[codex_session(answer="")])

        self.assertFalse(outcome.ok)
        self.assertTrue(outcome.limit)

    def test_failed_turn_fails_with_exit_code_zero(self) -> None:
        # Код 0 и ответ в журнале сессии: провал виден только по turn.failed.
        stdout = stream(
            {"type": "thread.started", "thread_id": "t-1"},
            {"type": "turn.failed", "error": {"message": "stream disconnected"}},
        )

        outcome = self.inspect(0, stdout)

        self.assertFalse(outcome.ok)
        self.assertTrue((outcome.error or "").startswith("turn.failed"))

    def test_http_429_in_stderr_stops(self) -> None:
        outcome = self.inspect(
            1, "", [], stderr="unexpected status 429 Too Many Requests"
        )

        self.assertTrue(outcome.limit)

    def test_error_event_before_completed_turn_is_not_a_failure(self) -> None:
        stdout = codex_stdout().replace(
            '{"type": "turn.started"}',
            '{"type": "turn.started"}\n{"type": "error", "message": "reconnecting 1/5"}',
        )

        outcome = self.inspect(stdout=stdout)

        self.assertTrue(outcome.ok, outcome.error)

    def test_timeout_and_empty_answer_are_retried(self) -> None:
        timeout = self.inspect(None, "")
        empty = self.inspect(
            stdout=codex_stdout(""), sessions=[codex_session(answer="")]
        )

        self.assertTrue(timeout.retryable)
        self.assertEqual(("пустой ответ", True), (empty.error, empty.retryable))

    def test_other_model_fails(self) -> None:
        outcome = self.inspect(sessions=[codex_session(model="gpt-5")])

        self.assertFalse(outcome.ok)

    def test_web_search_is_network_and_breaks_isolation(self) -> None:
        call = {"type": "response_item", "payload": {"type": "web_search_call"}}

        outcome = self.inspect(sessions=[codex_session(extra=[call])], variant="with")

        self.assertEqual(1, outcome.network_calls)
        self.assertFalse(outcome.isolation_ok)

    def test_web_run_and_mcp_calls_are_network(self) -> None:
        mcp_item = {
            "type": "item.completed",
            "item": {"id": "m1", "type": "mcp_tool_call", "server": "codex_apps"},
        }
        cases: dict[str, tuple[str, list[dict[str, Any]]]] = {
            "web__run": (
                codex_stdout(),
                [exec_call("await tools.web__run({search_query: [{q: 'x'}]})")],
            ),
            "mcp in exec": (
                codex_stdout(),
                [exec_call("await tools.mcp__codex_apps__github({path: 'x'})")],
            ),
            "mcp item": (
                codex_stdout(LONG_ANSWER, agent_message(LONG_ANSWER), mcp_item),
                [],
            ),
        }
        for name, (stdout, extra) in cases.items():
            with self.subTest(case=name):
                outcome = self.inspect(
                    stdout=stdout,
                    sessions=[codex_session(extra=extra)],
                    variant="with",
                )

                self.assertEqual(1, outcome.network_calls)
                self.assertFalse(outcome.isolation_ok)

    def test_mcp_and_function_calls_in_rollout_are_network(self) -> None:
        # stdout о вызове молчит: сеть видна только в журнале сессии.
        for name, payload in {
            "mcp_tool_call": {"type": "mcp_tool_call", "server": "codex_apps"},
            "function_call": {
                "type": "function_call",
                "name": "mcp__codex_apps__github",
                "arguments": "{}",
            },
        }.items():
            with self.subTest(case=name):
                call = {"type": "response_item", "payload": payload}

                outcome = self.inspect(
                    sessions=[codex_session(extra=[call])], variant="with"
                )

                self.assertEqual(1, outcome.network_calls)
                self.assertFalse(outcome.isolation_ok)


class FixtureQuoteTests(unittest.TestCase):
    def test_quoting_task_data_in_a_command_is_not_a_leak_or_network(self) -> None:
        # Модель цитирует строки приложений в командах: метки выхода из каталога
        # и сетевая эвристика не должны срабатывать на самих данных задач.
        fixtures = [
            path
            for root in sorted((ROOT / "plugins").glob("*/evals/fixtures/hard-*"))
            for path in ([root] if root.is_file() else sorted(root.rglob("*")))
            if path.is_file()
        ]
        self.assertTrue(fixtures, "в plugins/ нет приложений трудного набора")
        outside = rh.outside_paths(
            ROOT, ROOT / "plugins" / "x" / "benchmarks" / "v8", Path("/var/tmp")
        )
        markers = rh.leak_markers("with", outside)
        found: list[str] = []
        for path in fixtures:
            text = path.read_text(encoding="utf-8", errors="replace")
            for number, line in enumerate(text.split("\n"), start=1):
                if not line.strip():
                    continue
                command = f"grep -nF {shlex.quote(line)} {path.name}"
                hits = rh._marker_hits(command, markers)
                if hits or rh.CLAUDE_NETWORK.search(command):
                    found.append(f"{path.relative_to(ROOT)}:{number}: {hits}")

        self.assertEqual([], found)


class RunProcessTests(unittest.TestCase):
    def test_stdin_is_passed_and_bad_bytes_do_not_crash(self) -> None:
        script = (
            "import sys; sys.stdout.buffer.write(sys.stdin.read().encode() + b'\\xff')"
        )

        completed = rh.run_process(
            [sys.executable, "-c", script], ROOT, {}, 30.0, input_text="запрос"
        )

        self.assertEqual(0, completed.returncode)
        self.assertEqual("запрос\ufffd", completed.stdout)

    def test_timeout_returns_none_code(self) -> None:
        completed = rh.run_process(
            [sys.executable, "-c", "import time; time.sleep(5)"], ROOT, {}, 0.2
        )

        self.assertIsNone(completed.returncode)

    def test_timeout_kills_the_whole_process_tree(self) -> None:
        temp = temp_dir()
        self.addCleanup(shutil.rmtree, temp)
        pid_file = temp / "pids"
        script = (
            "import os, subprocess, sys, time\n"
            "child = subprocess.Popen([sys.executable, '-c',"
            " 'import time; time.sleep(30)'])\n"
            f"open({str(pid_file)!r}, 'w').write(f'{{os.getpid()}} {{child.pid}}')\n"
            "time.sleep(30)\n"
        )
        started = time.monotonic()

        completed = rh.run_process([sys.executable, "-c", script], ROOT, {}, 2.0)

        # Сразу после таймаута, а не когда CLI доспит свои 30 с: без своей
        # группы процессов killpg не нашёл бы, кого убить.
        self.assertLess(time.monotonic() - started, 6.0)
        self.assertIsNone(completed.returncode)
        pids = [int(pid) for pid in pid_file.read_text(encoding="utf-8").split()]
        for pid in pids:
            self.addCleanup(kill_quietly, pid)
        deadline = time.monotonic() + 1
        while any(alive(pid) for pid in pids) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual([], [pid for pid in pids if alive(pid)])


def alive(pid: int) -> bool:
    """Процесс жив и не зомби."""
    try:
        state = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except FileNotFoundError:
        return False
    return state.rsplit(")", 1)[1].split()[0] != "Z"


def kill_quietly(pid: int) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.kill(pid, signal.SIGKILL)


class NeutralityTests(unittest.TestCase):
    def test_base_path_must_not_name_a_skill(self) -> None:
        for path in (
            "/var/tmp/designing-ai-infra-runs",
            "/var/tmp/skill-copy",
            "/var/tmp/hard-runs",
        ):
            with self.subTest(path=path), self.assertRaises(ci.NotNeutralError):
                rh.check_name_free(Path(path))

        rh.check_name_free(Path("/var/tmp/runs"))

    def test_own_run_paths_are_not_leaks(self) -> None:
        run = "/home/u/developing-ai-agents-skill/.tmp/tests/base/hard-eval-1"
        read = tool_use("Read", file_path=f"{run}/work/data.txt")
        events = stream(claude_init(), read, claude_result(LONG_ANSWER))

        blind = rh.inspect_claude(0, events, "", "without", MARKERS_WITHOUT)
        aware = rh.inspect_claude(0, events, "", "without", MARKERS_WITHOUT, [run])

        self.assertFalse(blind.isolation_ok)
        self.assertTrue(aware.isolation_ok, aware.problems)

    def test_paths_outside_the_run_are_markers(self) -> None:
        temp = temp_dir()
        self.addCleanup(shutil.rmtree, temp)
        clone = temp / "clone"
        git(temp, "init", "-q", str(clone))
        git(
            clone,
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@e",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "init",
        )
        worktree = temp / "wt"
        git(clone, "worktree", "add", "-q", str(worktree))

        outside = rh.outside_paths(worktree, temp / "results", temp / "base")

        for path in (
            str(Path.home()),
            str(worktree.resolve()),
            # Основной клон: общий git rev-parse --git-common-dir.
            str(clone.resolve()),
            str((temp / "results").resolve()),
            # Чужие каталоги запусков в той же базе.
            str((temp / "base").resolve() / rh.RUN_PREFIX),
        ):
            with self.subTest(path=path):
                self.assertIn(path, outside)
        # Внутри домашнего каталога — ещё и формы с ~/: ~/<путь от HOME>.
        for path in (worktree, clone, temp / "results", temp / "base"):
            relative = path.resolve().relative_to(Path.home())
            with self.subTest(tilde=str(relative)):
                self.assertIn(f"~/{relative}", outside)
        markers = rh.leak_markers("with", outside)
        for marker in (
            "~/.claude",
            "~/.codex",
            "~/.agents/",
            "~/.local",
            "~/.config",
            "$HOME",
            "${HOME}",
            "skill-export-",
            *rh.PLUGIN_MARKERS,
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, markers)
        self.assertNotIn("~/", markers)

    def test_agents_directory_in_ancestor_is_not_neutral(self) -> None:
        temp = temp_dir()
        self.addCleanup(shutil.rmtree, temp)
        (temp / ".agents" / "skills").mkdir(parents=True)
        base = temp / "work"
        base.mkdir()

        with self.assertRaises(ci.NotNeutralError):
            rh.check_codex_neutral(base)


# --- прогон с подставным запускателем -----------------------------------------


def git(repo: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *arguments], check=True, capture_output=True, text=True
    ).stdout.strip()


def make_repo(root: Path, data: dict[str, Any] | None = None) -> tuple[Path, Path]:
    """Репозиторий с плагином, набором и скиллом; рабочее дерево отличается от коммита."""
    repo = root / "repo"
    plugin = repo / "plugins" / SKILL
    skill = plugin / "skills" / SKILL
    (skill / "references" / "source-book").mkdir(parents=True)
    (skill / "SKILL.md").write_text(COMMITTED_SKILL, encoding="utf-8")
    (skill / "references" / "source-book" / "chapter7.md").write_text(
        "а\nб\nв\nг\n", encoding="utf-8"
    )
    (plugin / "evals" / "fixtures").mkdir(parents=True)
    (plugin / "benchmarks" / "v1").mkdir(parents=True)
    (plugin / "benchmarks" / "v1" / "benchmark.json").write_text("{}", encoding="utf-8")
    data = data or make_set()
    for task in data["evals"]:
        for path in task["files"]:
            (plugin / path).write_text(f"данные {task['id']}\n", encoding="utf-8")
    set_path = plugin / "evals" / f"{data['suite']}.json"
    set_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    git(root, "init", "-q", str(repo))
    git(repo, "add", ".")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@e", "commit", "-qm", "init")
    (skill / "SKILL.md").write_text("рабочее дерево, не коммит\n", encoding="utf-8")
    return repo, set_path


@dataclass
class Call:
    key: tuple[str, str, str]
    command: list[str]
    cwd: Path
    env: dict[str, str]
    files: list[str]
    skill_md: str | None
    skill_entries: list[str]
    codex_home: list[str]
    home: list[str]
    auth: str | None
    runs_seen: int
    started: float
    ended: float = 0.0


class FakeCli:
    """Подставной запускатель: отвечает как claude -p и codex exec, не обращаясь к API."""

    def __init__(
        self,
        out_dir: Path,
        plan: Mapping[tuple[str, str, str], Sequence[str]] | None = None,
        *,
        word: str = "Ответ",
        delay: float = 0.0,
    ) -> None:
        self.out_dir = out_dir
        self.plan = {key: list(value) for key, value in (plan or {}).items()}
        self.calls: list[Call] = []
        # Первое слово ответа: другой текст при дозапуске, как у настоящей модели.
        self.word = word
        self.delay = delay

    def __call__(
        self,
        command: Sequence[str],
        cwd: Path,
        env: Mapping[str, str],
        timeout: float,
        input_text: str | None = None,
    ) -> ci.Completed:
        command = list(command)
        if command[1:] == ["--version"]:
            return ci.Completed(0, f"{command[0]} 9.9.9\n", "")
        model = CLAUDE if command[0] == "claude" else CODEX
        prompt = command[2] if model == CLAUDE else command[-1]
        match = re.search(r"Запрос (h\d\d)", prompt)
        assert match, prompt
        variant = "with" if "--add-dir" in command else "without"
        key = (match.group(1), model, variant)
        steps = self.plan.get(key)
        behaviour = steps.pop(0) if steps else "ok"
        skill = (
            Path(command[command.index("--add-dir") + 1]) if variant == "with" else None
        )
        # CODEX_HOME и HOME запуска — только у Codex; у Claude HOME пользователя.
        home = Path(env["CODEX_HOME"]) if model == CODEX else None
        user_home = Path(env["HOME"]) if model == CODEX else None
        runs = self.out_dir / "runs.json"
        self.calls.append(
            Call(
                key=key,
                command=command,
                cwd=cwd,
                env=dict(env),
                files=sorted(str(p.relative_to(cwd)) for p in cwd.rglob("*")),
                skill_md=(skill / "SKILL.md").read_text(encoding="utf-8")
                if skill
                else None,
                skill_entries=sorted(p.name for p in skill.iterdir()) if skill else [],
                codex_home=sorted(p.name for p in home.iterdir()) if home else [],
                home=sorted(p.name for p in user_home.iterdir()) if user_home else [],
                auth=(home / "auth.json").read_text(encoding="utf-8") if home else None,
                runs_seen=len(json.loads(runs.read_text(encoding="utf-8"))["runs"])
                if runs.exists()
                else -1,
                started=time.monotonic(),
            )
        )
        call = self.calls[-1]
        time.sleep(self.delay)
        answer = f"{self.word} {key[0]} {model} {variant}. " + LONG_ANSWER
        if model == CLAUDE:
            completed = self.claude(behaviour, answer)
        else:
            assert home is not None
            completed = self.codex(behaviour, answer, home)
        call.ended = time.monotonic()
        return completed

    @staticmethod
    def claude(behaviour: str, answer: str) -> ci.Completed:
        if behaviour == "timeout":
            return ci.Completed(None, stream(claude_init()), "")
        if behaviour == "empty":
            return ci.Completed(0, stream(claude_init(), claude_result("")), "")
        if behaviour == "limit":
            result = claude_result(
                "You've hit your weekly limit · resets Dec 20", error=True
            )
            return ci.Completed(1, stream(claude_init(), result), "")
        if behaviour == "fail":
            # Сбой с подтверждённой изоляцией: не повторяется.
            failed = claude_result("boom", error=True)
            return ci.Completed(1, stream(claude_init(), failed), "boom")
        if behaviour == "crash":
            # Упал до init: изоляция не подтверждена, поэтому один повтор.
            return ci.Completed(1, "", "boom")
        plugins = [{"name": "duck", "path": "/p"}] if behaviour == "plugin" else []
        return ci.Completed(0, stream(claude_init(plugins), claude_result(answer)), "")

    @staticmethod
    def codex(behaviour: str, answer: str, home: Path) -> ci.Completed:
        if behaviour == "crash":
            return ci.Completed(1, "", "boom")
        if behaviour in REFRESHED:
            # Codex обновил токен во временной копии auth.json.
            (home / "auth.json").write_text(REFRESHED[behaviour], encoding="utf-8")
        if behaviour != "no-session":
            block = PLUGIN_SKILLS_BLOCK if behaviour == "plugin" else SKILLS_BLOCK
            session = codex_session(
                block.format(home=home), answer="" if behaviour == "empty" else answer
            )
            folder = home / "sessions" / "2026" / "12" / "16"
            folder.mkdir(parents=True)
            (folder / "rollout-2026-12-16T00-00-00-t-1.jsonl").write_text(
                stream(*session), encoding="utf-8"
            )
        if behaviour == "timeout":
            return ci.Completed(None, "", "")
        if behaviour == "empty":
            return ci.Completed(0, codex_stdout(""), "")
        if behaviour == "limit":
            failed = {"type": "turn.failed", "error": {"message": "rate limit reached"}}
            return ci.Completed(1, stream(failed), "")
        if behaviour == "fail":
            # Журнал сессии полон, CLI вышел с ошибкой: сбой без проблем изоляции.
            failed = {"type": "turn.failed", "error": {"message": "boom"}}
            return ci.Completed(1, stream(failed), "boom")
        return ci.Completed(0, codex_stdout(answer), "")


REFRESHED = {
    "refresh": json.dumps(
        {
            "auth_mode": "chatgpt",
            "tokens": {"refresh_token": "new"},
            "last_refresh": "2026-12-16T09:00:00.5Z",
        }
    ),
    # Изменилась, но обновлена раньше исходной: записывать назад нечего.
    "refresh-older": json.dumps(
        {
            "auth_mode": "chatgpt",
            "tokens": {"refresh_token": "old"},
            "last_refresh": "2026-12-14T09:00:00Z",
        }
    ),
}


def no_check(base: Path) -> None:
    return None


class RunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = temp_dir()
        self.addCleanup(shutil.rmtree, self.temp)
        self.repo, self.set_path = make_repo(self.temp)
        self.base = self.temp / "base"
        self.base.mkdir()
        self.out = self.temp / "out"
        self.auth = self.temp / "auth.json"
        self.auth.write_text(AUTH, encoding="utf-8")
        # Права исходного auth.json сохраняются при записи назад, какие бы ни были.
        self.auth.chmod(0o640)

    def main(self, fake: FakeCli, *extra: str) -> tuple[int, str]:
        stderr = io.StringIO()
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(stderr),
        ):
            code = rh.main(
                [
                    "--set",
                    str(self.set_path),
                    "--repo",
                    str(self.repo),
                    "--skill-commit",
                    "HEAD",
                    "--out-dir",
                    str(self.out),
                    "--workdir-base",
                    str(self.base),
                    "--codex-auth",
                    str(self.auth),
                    *extra,
                ],
                runner=fake,
                neutral_check=no_check,
            )
        return code, stderr.getvalue()

    def runs(self) -> dict[str, Any]:
        return json.loads((self.out / "runs.json").read_text(encoding="utf-8"))

    def test_full_run_is_complete_for_the_summary(self) -> None:
        fake = FakeCli(self.out)

        code, errors = self.main(fake)

        self.assertEqual(0, code, errors)
        self.assertEqual(48, len(fake.calls))
        runs = self.runs()
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), runs["skill_commit"])
        self.assertEqual([], hs.check_runs(make_set(), runs, self.out))
        record = runs["runs"][0]
        schema_fields = {
            "id",
            "model",
            "variant",
            "skill_commit",
            "date",
            "status",
            "answer_path",
            "isolation_ok",
        }
        self.assertLessEqual(schema_fields, set(record))
        answer = (self.out / record["answer_path"]).read_text(encoding="utf-8")
        self.assertIn(f"Ответ {record['id']}", answer)
        for path in record["raw"]:
            self.assertTrue((self.out / path).is_file(), path)
        codex = next(r for r in runs["runs"] if r["model"] == CODEX)
        self.assertTrue(any(".session-1.jsonl" in path for path in codex["raw"]))
        # Версия CLI — в каждой записи: при дозапуске она может смениться.
        self.assertEqual(
            {"claude 9.9.9", "codex 9.9.9"},
            {r["cli_version"] for r in runs["runs"]},
        )
        self.assertEqual(
            hashlib.sha256((self.out / record["answer_path"]).read_bytes()).hexdigest(),
            record["answer_sha256"],
        )
        self.assertEqual(
            hs.set_fingerprint(self.set_path, make_set(), self.set_path.parent.parent),
            runs["set_fingerprint"],
        )

    def test_every_run_gets_a_fresh_directory_with_its_files_only(self) -> None:
        fake = FakeCli(self.out)

        self.main(fake, "--only", "h01,h02")

        self.assertEqual(8, len({call.cwd for call in fake.calls}))
        for call in fake.calls:
            self.assertEqual(["data.txt"], call.files)
            self.assertEqual(self.base, call.cwd.parent.parent)
            self.assertFalse(call.cwd.exists())
        self.assertEqual([], [p.name for p in self.base.iterdir()])

    def test_with_variant_gets_a_copy_of_the_committed_skill(self) -> None:
        fake = FakeCli(self.out)

        self.main(fake, "--only", "h01")

        with_calls = [call for call in fake.calls if call.key[2] == "with"]
        without_calls = [call for call in fake.calls if call.key[2] == "without"]
        self.assertEqual(2, len(with_calls))
        for call in with_calls:
            self.assertEqual(COMMITTED_SKILL, call.skill_md)
            self.assertEqual(["SKILL.md", "references"], call.skill_entries)
            prompt = call.command[2] if call.key[1] == CLAUDE else call.command[-1]
            self.assertIn("Используй навык из каталога", prompt)
        self.assertNotEqual(
            with_calls[0].command[with_calls[0].command.index("--add-dir") + 1],
            with_calls[1].command[with_calls[1].command.index("--add-dir") + 1],
        )
        for call in without_calls:
            self.assertNotIn("Используй навык", " ".join(call.command))

    def test_codex_home_holds_only_a_copy_of_auth(self) -> None:
        fake = FakeCli(self.out)

        self.main(fake, "--only", "h01", "--models", CODEX)

        self.assertEqual(2, len(fake.calls))
        for call in fake.calls:
            self.assertEqual(["auth.json"], call.codex_home)
            self.assertEqual(AUTH, call.auth)
            self.assertNotEqual(str(self.auth.parent), call.env["CODEX_HOME"])
            # Свой пустой HOME внутри каталога запуска, не HOME пользователя.
            self.assertEqual([], call.home)
            self.assertNotEqual(str(Path.home()), call.env["HOME"])
            self.assertEqual(call.cwd.parent, Path(call.env["HOME"]).parent)

    def test_refreshed_token_is_written_back(self) -> None:
        fake = FakeCli(self.out, {("h01", CODEX, "with"): ["refresh"]})

        code, errors = self.main(fake, "--only", "h01", "--models", CODEX)

        self.assertEqual(0, code, errors)
        self.assertEqual(REFRESHED["refresh"], self.auth.read_text(encoding="utf-8"))
        self.assertEqual(0o640, self.auth.stat().st_mode & 0o777)
        record = next(r for r in self.runs()["runs"] if r["variant"] == "with")
        self.assertTrue(record["auth_refreshed"])
        self.assertTrue(record["auth_written_back"])

    def test_auth_copy_and_write_back_hold_the_lock(self) -> None:
        contexts: list[rh.Context] = []
        held: list[tuple[str, bool]] = []
        attempt = rh.attempt_once
        copyfile = shutil.copyfile
        replace = os.replace

        def spy_attempt(
            job: rh.Job, context: rh.Context, number: int
        ) -> tuple[dict[str, Any], rh.Outcome]:
            contexts.append(context)
            return attempt(job, context, number)

        def spy_copy(source: Any, target: Any, **kwargs: Any) -> Any:
            if Path(source) == self.auth:
                held.append(("copy", contexts[-1].auth_lock.locked()))
            return copyfile(source, target, **kwargs)

        def spy_replace(source: Any, target: Any) -> None:
            if Path(target) == self.auth:
                held.append(("write", contexts[-1].auth_lock.locked()))
            replace(source, target)

        fake = FakeCli(self.out, {("h01", CODEX, "with"): ["refresh"]})
        with (
            mock.patch.object(rh, "attempt_once", spy_attempt),
            mock.patch.object(rh.shutil, "copyfile", spy_copy),
            mock.patch.object(rh.os, "replace", spy_replace),
        ):
            self.main(fake, "--only", "h01", "--models", CODEX)

        self.assertEqual([("copy", True), ("write", True), ("copy", True)], held)

    def test_token_is_written_back_even_if_saving_logs_fails(self) -> None:
        write = rh.write_file

        def failing(path: Path, data: str | bytes) -> None:
            if path.parent.name == "raw" and path.name.endswith(".jsonl"):
                raise OSError("диск полон")
            write(path, data)

        fake = FakeCli(self.out, {("h01", CODEX, "with"): ["refresh"]})
        with (
            mock.patch.object(rh, "write_file", failing),
            self.assertRaises(OSError),
        ):
            self.main(fake, "--only", "h01", "--models", CODEX, "--variants", "with")

        self.assertEqual(REFRESHED["refresh"], self.auth.read_text(encoding="utf-8"))

    def test_first_codex_job_runs_alone(self) -> None:
        # Токен Codex обновляется на первом запуске: он один, и новая копия
        # успевает вернуться в auth.json до остальных запусков.
        fake = FakeCli(self.out, delay=0.05)

        code, errors = self.main(fake, "--only", "h01,h02", "--workers", "4")

        self.assertEqual(0, code, errors)
        first = fake.calls[0]
        self.assertEqual(CODEX, first.key[1])
        self.assertEqual([], [c.key for c in fake.calls[1:] if c.started < first.ended])

    def test_older_token_is_not_written_back(self) -> None:
        fake = FakeCli(self.out, {("h01", CODEX, "with"): ["refresh-older"]})

        self.main(fake, "--only", "h01", "--models", CODEX)

        self.assertEqual(AUTH, self.auth.read_text(encoding="utf-8"))
        record = next(r for r in self.runs()["runs"] if r["variant"] == "with")
        self.assertTrue(record["auth_refreshed"])
        self.assertFalse(record["auth_written_back"])

    def test_runs_file_is_rewritten_after_every_run(self) -> None:
        fake = FakeCli(self.out)

        self.main(fake, "--only", "h01,h02", "--workers", "1")

        self.assertEqual(list(range(8)), [call.runs_seen for call in fake.calls])

    def test_timeout_and_empty_answer_get_one_retry(self) -> None:
        plan = {
            ("h01", CLAUDE, "with"): ["timeout"],
            ("h01", CODEX, "without"): ["empty"],
            ("h01", CODEX, "with"): ["timeout", "timeout"],
        }
        fake = FakeCli(self.out, plan)

        code, _ = self.main(fake, "--only", "h01")

        self.assertEqual(1, code)
        attempts: dict[tuple[str, str], list[str]] = {}
        for record in self.runs()["runs"]:
            attempts.setdefault((record["model"], record["variant"]), []).append(
                record["status"]
            )
        self.assertEqual(["failed", "ok"], attempts[(CLAUDE, "with")])
        self.assertEqual(["failed", "ok"], attempts[(CODEX, "without")])
        self.assertEqual(["failed", "failed"], attempts[(CODEX, "with")])
        self.assertEqual(["ok"], attempts[(CLAUDE, "without")])

    def test_other_failures_are_not_retried(self) -> None:
        fake = FakeCli(self.out, {("h01", CLAUDE, "with"): ["fail"]})

        code, errors = self.main(fake, "--only", "h01")

        self.assertEqual(1, code)
        self.assertIn(f"h01 {CLAUDE} with", errors)
        statuses = [r["status"] for r in self.runs()["runs"] if r["variant"] == "with"]
        self.assertEqual(2, len(statuses))

    def test_limit_stops_the_whole_run_and_keeps_progress(self) -> None:
        fake = FakeCli(self.out, {("h02", CLAUDE, "with"): ["limit"]})

        code, errors = self.main(fake, "--workers", "1")

        self.assertEqual(3, code)
        self.assertIn("лимит", errors)
        # Четыре сочетания h01, затем первое сочетание h02 упирается в лимит.
        self.assertEqual(5, len(fake.calls))
        runs = self.runs()["runs"]
        self.assertEqual(5, len(runs))
        limited = [r for r in runs if r["limit"]]
        self.assertEqual(
            [("h02", CLAUDE, "with", "failed")],
            [(r["id"], r["model"], r["variant"], r["status"]) for r in limited],
        )

    def test_crash_before_init_is_retried_once(self) -> None:
        # Изоляция не подтверждена (нет init или журнала): один повтор, как
        # у любой проблемы изоляции, даже при коде выхода 1.
        plan = {("h01", CLAUDE, "with"): ["crash"], ("h01", CODEX, "with"): ["crash"]}
        fake = FakeCli(self.out, plan)

        code, errors = self.main(fake, "--only", "h01")

        self.assertEqual(0, code, errors)
        self.assertEqual(6, len(fake.calls))

    def test_rerun_finishes_only_missing_combinations(self) -> None:
        self.main(
            FakeCli(self.out, {("h03", CODEX, "with"): ["fail"]}), "--only", "h03,h04"
        )
        again = FakeCli(self.out)

        code, errors = self.main(again)

        self.assertEqual(0, code, errors)
        self.assertNotIn(("h04", CLAUDE, "with"), [call.key for call in again.calls])
        self.assertIn(("h03", CODEX, "with"), [call.key for call in again.calls])
        self.assertEqual(48 - 7, len(again.calls))
        failed = [
            r for r in self.runs()["runs"] if r["id"] == "h03" and r["model"] == CODEX
        ]
        self.assertEqual(
            [1, 2], sorted(r["attempt"] for r in failed if r["variant"] == "with")
        )
        self.assertEqual([], hs.check_runs(make_set(), self.runs(), self.out))

    def test_isolation_failure_fails_the_run_and_is_retried_once(self) -> None:
        plan = {
            ("h01", CLAUDE, "without"): ["plugin"],
            ("h01", CODEX, "with"): ["no-session"],
        }
        fake = FakeCli(self.out, plan)

        code, errors = self.main(fake, "--only", "h01")

        self.assertEqual(0, code, errors)
        for model, variant in ((CLAUDE, "without"), (CODEX, "with")):
            records = [
                r
                for r in self.runs()["runs"]
                if (r["model"], r["variant"]) == (model, variant)
            ]
            failed, retried = sorted(records, key=lambda r: r["attempt"])
            self.assertEqual("failed", failed["status"])
            self.assertFalse(failed["isolation_ok"])
            self.assertIn(failed["isolation_problems"][0], failed["error"])
            self.assertIsNone(failed["answer_path"])
            self.assertTrue(any(p.endswith(".answer.md") for p in failed["raw"]))
            self.assertEqual("ok", retried["status"])

    def test_attempts_are_counted_across_invocations(self) -> None:
        fake = FakeCli(self.out, {("h01", CLAUDE, "with"): ["timeout", "timeout"]})
        self.main(fake, "--only", "h01")
        again = FakeCli(self.out)

        code, errors = self.main(again, "--only", "h01")

        # Два таймаута — это таймаут и его повтор: третьего запуска нет.
        self.assertEqual(1, code)
        self.assertEqual([], again.calls)
        self.assertIn(f"h01 {CLAUDE} with", errors)

    def test_limit_attempts_do_not_use_up_the_retry(self) -> None:
        plan = {("h01", CLAUDE, "with"): ["limit"]}
        self.assertEqual(3, self.main(FakeCli(self.out, plan), "--only", "h01")[0])
        again = FakeCli(self.out, {("h01", CLAUDE, "with"): ["timeout"]})

        code, errors = self.main(again, "--only", "h01")

        self.assertEqual(0, code, errors)
        attempts = [c.key for c in again.calls if c.key == ("h01", CLAUDE, "with")]
        self.assertEqual(2, len(attempts))

    def test_lost_empty_or_edited_answer_is_run_again(self) -> None:
        for name, change in {
            "lost": lambda path: path.unlink(),
            "empty": lambda path: path.write_text(" \n", encoding="utf-8"),
            "edited": lambda path: path.write_text("Другой.\n", encoding="utf-8"),
        }.items():
            with self.subTest(case=name):
                shutil.rmtree(self.out, ignore_errors=True)
                self.main(FakeCli(self.out), "--only", "h01")
                record = next(
                    r
                    for r in self.runs()["runs"]
                    if (r["model"], r["variant"]) == (CLAUDE, "with")
                )
                change(self.out / record["answer_path"])
                again = FakeCli(self.out)

                code, errors = self.main(again, "--only", "h01")

                self.assertEqual(0, code, errors)
                self.assertEqual(
                    [("h01", CLAUDE, "with")], [c.key for c in again.calls]
                )

    def test_duplicate_filter_values_run_once(self) -> None:
        fake = FakeCli(self.out)

        code, errors = self.main(
            fake,
            "--only",
            "h01,h01",
            "--models",
            f"{CLAUDE},{CLAUDE}",
            "--variants",
            "with,with",
        )

        self.assertEqual(0, code, errors)
        self.assertEqual([("h01", CLAUDE, "with")], [c.key for c in fake.calls])

    def test_more_than_four_workers_are_refused(self) -> None:
        for workers in ("0", "5", "6"):
            with (
                self.subTest(workers=workers),
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                rh.parse_args(
                    [
                        "--set",
                        "s",
                        "--skill-commit",
                        "c",
                        "--out-dir",
                        "o",
                        "--workers",
                        workers,
                    ]
                )

    def test_recovered_answer_supersedes_the_old_record(self) -> None:
        import grade_hard_eval as gh

        for word in ("Ответ", "Новый ответ"):
            with self.subTest(text=word):
                shutil.rmtree(self.out, ignore_errors=True)
                self.main(FakeCli(self.out))
                old = next(r for r in self.runs()["runs"] if r["id"] == "h01")
                (self.out / old["answer_path"]).unlink()

                code, errors = self.main(FakeCli(self.out, word=word))

                self.assertEqual(0, code, errors)
                runs = self.runs()
                self.assertEqual([], hs.check_runs(make_set(), runs, self.out))
                key = (old["id"], old["model"], old["variant"])
                records = [
                    r
                    for r in runs["runs"]
                    if (r["id"], r["model"], r["variant"]) == key
                ]
                first, second = sorted(records, key=lambda r: r["attempt"])
                self.assertEqual(
                    ("failed", True, None),
                    (first["status"], first["superseded"], first["answer_path"]),
                )
                self.assertIn("нет файла ответа", first["error"])
                self.assertEqual("ok", second["status"])
                mapping = gh.build_mapping(make_set())["h01"]
                texts, _, missing = gh.task_answers(
                    "h01", mapping, runs["runs"], self.out
                )
                self.assertEqual([], missing)
                self.assertEqual(4, len(texts))

    def test_symlinked_answer_and_log_are_replaced_not_followed(self) -> None:
        self.main(FakeCli(self.out), "--only", "h01", "--models", CLAUDE)
        record = next(r for r in self.runs()["runs"] if r["variant"] == "with")
        answer = self.out / record["answer_path"]
        target = self.temp / "outside-answer.md"
        target.write_text("чужой файл\n", encoding="utf-8")
        answer.unlink()
        answer.symlink_to(target)
        log = self.out / "raw" / f"h01-{CLAUDE}-with-2.jsonl"
        log_target = self.temp / "outside-log.jsonl"
        log_target.write_text("чужой журнал\n", encoding="utf-8")
        log.symlink_to(log_target)

        code, errors = self.main(FakeCli(self.out), "--only", "h01", "--models", CLAUDE)

        self.assertEqual(0, code, errors)
        self.assertEqual("чужой файл\n", target.read_text(encoding="utf-8"))
        self.assertEqual("чужой журнал\n", log_target.read_text(encoding="utf-8"))
        self.assertFalse(answer.is_symlink())
        self.assertFalse(log.is_symlink())

    def test_stop_is_set_before_logs_of_the_limit_run_are_written(self) -> None:
        # Пока поток с лимитом пишет журналы, другой поток не начинает новых
        # запусков: остановка выставлена сразу после разбора.
        write = rh.write_file
        slow: list[float] = []
        limited = f"h01-{CLAUDE}-with-1"

        def slow_write(path: Path, data: str | bytes) -> None:
            if path.name.startswith(limited) and not slow:
                slow.append(time.monotonic())
                time.sleep(0.5)
            write(path, data)

        fake = FakeCli(self.out, {("h01", CLAUDE, "with"): ["limit"]})
        with mock.patch.object(rh, "write_file", slow_write):
            code, _ = self.main(fake, "--workers", "2", "--models", CLAUDE)

        self.assertEqual(3, code)
        late = [c.key for c in fake.calls if c.started > slow[0] + 0.1]
        self.assertEqual([], late)

    def test_stop_is_set_before_the_limit_record_is_saved(self) -> None:
        seen: list[bool] = []
        save = rh.Context.save

        def spy(context: rh.Context, record: dict[str, Any] | None = None) -> None:
            if record is not None and record["limit"]:
                seen.append(context.stop.is_set())
            save(context, record)

        fake = FakeCli(self.out, {("h01", CLAUDE, "with"): ["limit"]})
        with mock.patch.object(rh.Context, "save", spy):
            code, _ = self.main(fake, "--only", "h01", "--workers", "1")

        self.assertEqual(3, code)
        self.assertEqual([True], seen)

    def test_changed_fixture_refuses_to_mix_runs(self) -> None:
        self.main(FakeCli(self.out), "--only", "h01")
        fixture = self.set_path.parent / "fixtures" / "hard-h02-data.txt"
        fixture.write_text("другие данные\n", encoding="utf-8")

        code, errors = self.main(FakeCli(self.out))

        self.assertEqual(2, code)
        self.assertIn("другой версии набора", errors)

    def test_changed_protocol_refuses_to_mix_runs(self) -> None:
        self.main(FakeCli(self.out), "--only", "h01")

        code, errors = self.main(FakeCli(self.out), "--timeout", "99")

        self.assertEqual(2, code)
        self.assertIn("протокол", errors)

    def test_broken_runs_file_is_refused_with_a_message(self) -> None:
        self.main(FakeCli(self.out), "--only", "h01")
        good = (self.out / "runs.json").read_text(encoding="utf-8")
        data = json.loads(good)
        cases = {
            "not json": "{",
            "list": "[]",
            "record not object": json.dumps({**data, "runs": [1]}),
            "record without id": json.dumps({**data, "runs": [{"model": CLAUDE}]}),
            # «false» строкой истинно: попытка выпала бы из бюджета.
            **{
                f"{field} not bool": json.dumps(
                    {**data, "runs": [{**data["runs"][0], field: "false"}]}
                )
                for field in ("limit", "interrupted", "superseded")
            },
        }
        for name, text in cases.items():
            with self.subTest(case=name):
                (self.out / "runs.json").write_text(text, encoding="utf-8")

                code, errors = self.main(FakeCli(self.out))

                self.assertEqual(2, code)
                self.assertIn("runs.json", errors)

    def test_interrupt_stops_cli_groups_and_keeps_the_budget(self) -> None:
        for signum in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(signal=signum.name):
                shutil.rmtree(self.out, ignore_errors=True)
                self.interrupt_real_run(signum)

    def interrupt_real_run(self, signum: signal.Signals) -> None:
        """Настоящий раннер с подставным claude, который спит; сигнал раннеру."""
        bin_dir = self.temp / f"bin-{signum.name}"
        bin_dir.mkdir()
        pids = bin_dir / "pids"
        fake = bin_dir / "claude"
        fake.write_text(
            f"#!{sys.executable}\n"
            "import os, subprocess, sys, time\n"
            "if sys.argv[1:] == ['--version']:\n"
            "    print('claude 9.9.9')\n"
            "    sys.exit(0)\n"
            "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
            f"open({str(pids)!r} + '.tmp', 'w').write(f'{{os.getpid()}} {{child.pid}}')\n"
            f"os.replace({str(pids)!r} + '.tmp', {str(pids)!r})\n"
            "time.sleep(60)\n",
            encoding="utf-8",
        )
        fake.chmod(0o755)
        code = (
            "import sys\n"
            f"sys.path.insert(0, {str(ROOT / 'scripts')!r})\n"
            "import run_hard_eval as rh\n"
            "raise SystemExit(rh.main(sys.argv[1:], neutral_check=lambda base: None))\n"
        )
        env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
        arguments = [
            "--set",
            str(self.set_path),
            "--repo",
            str(self.repo),
            "--skill-commit",
            "HEAD",
            "--out-dir",
            str(self.out),
            "--workdir-base",
            str(self.base),
            "--only",
            "h01",
            "--models",
            CLAUDE,
            "--variants",
            "with",
            "--workers",
            "1",
        ]
        runner = subprocess.Popen(
            [sys.executable, "-c", code, *arguments],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(kill_quietly, runner.pid)
        deadline = time.monotonic() + 30
        while not pids.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(pids.exists(), "подставной claude не запустился")
        cli = [int(pid) for pid in pids.read_text(encoding="utf-8").split()]
        for pid in cli:
            self.addCleanup(kill_quietly, pid)
        sent = time.monotonic()

        runner.send_signal(signum)
        _, errors = runner.communicate(timeout=20)

        self.assertEqual(130, runner.returncode, errors)
        self.assertLess(time.monotonic() - sent, 10.0)
        self.assertEqual([], [pid for pid in cli if alive(pid)])
        self.assertEqual([], [p.name for p in self.base.iterdir()])
        [record] = self.runs()["runs"]
        self.assertEqual(("failed", True), (record["status"], record["interrupted"]))
        # Прерванная попытка, как лимит, не тратит бюджет: впереди обе попытки.
        again = FakeCli(self.out, {("h01", CLAUDE, "with"): ["timeout"]})
        self.main(again, "--only", "h01", "--models", CLAUDE, "--variants", "with")
        self.assertEqual(2, len(again.calls))

    def test_unnormalized_fixture_path_is_copied_from_its_normal_form(self) -> None:
        data = json.loads(self.set_path.read_text(encoding="utf-8"))
        data["evals"][0]["files"] = ["evals/fixtures/x/../hard-h01-data.txt"]
        self.set_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        fake = FakeCli(self.out)

        code, errors = self.main(fake, "--only", "h01")

        self.assertEqual(0, code, errors)
        self.assertEqual(["data.txt"], fake.calls[0].files)

    def test_changed_set_refuses_to_mix_runs(self) -> None:
        self.main(FakeCli(self.out), "--only", "h01")
        data = json.loads(self.set_path.read_text(encoding="utf-8"))
        data["evals"][0]["prompt"] += " Уточнение."
        self.set_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

        code, errors = self.main(FakeCli(self.out))

        self.assertEqual(2, code)
        self.assertIn("другой версии набора", errors)

    def test_domain_set_runs_with_attachments_without_the_prefix(self) -> None:
        self.repo, self.set_path = make_repo(self.temp / "domain", make_domain_set())
        fake = FakeCli(self.out)

        code, errors = self.main(fake, "--only", "h01")

        self.assertEqual(0, code, errors)
        self.assertEqual(4, len(fake.calls))
        for call in fake.calls:
            self.assertEqual(["data.txt"], call.files)

    def test_attachments_are_named_without_the_hard_prefix(self) -> None:
        fake = FakeCli(self.out)

        self.main(fake, "--only", "h01")

        for call in fake.calls:
            prompt = call.command[2] if call.key[1] == CLAUDE else call.command[-1]
            self.assertIn("в текущем каталоге: `data.txt`.", prompt)
            # Путь базы выбирает пользователь (у тестов в нём worktree hard);
            # всё, что ниже базы, называет сам скрипт — и там hard быть не должно.
            self.assertNotIn("hard", prompt.replace(str(self.base), "<base>"))
            self.assertNotIn("hard", str(call.cwd.relative_to(self.base)))

    def test_colliding_attachment_names_stop_before_any_run(self) -> None:
        data = json.loads(self.set_path.read_text(encoding="utf-8"))
        data["evals"][0]["files"].append("evals/fixtures/hard-h02-data.txt")
        self.set_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        fake = FakeCli(self.out)

        code, errors = self.main(fake)

        self.assertEqual(2, code)
        self.assertIn("совпадают: data.txt", errors)
        self.assertEqual([], fake.calls)

    def test_invalid_set_is_refused_before_any_run(self) -> None:
        data = json.loads(self.set_path.read_text(encoding="utf-8"))
        data["suite"] = "benchmark-v4"
        self.set_path.write_text(json.dumps(data), encoding="utf-8")
        fake = FakeCli(self.out)

        code, errors = self.main(fake)

        self.assertEqual(2, code)
        self.assertIn("suite", errors)
        self.assertEqual([], fake.calls)

    def test_unknown_filter_values_are_refused(self) -> None:
        for extra in (
            ["--only", "h99"],
            ["--models", "gpt-4"],
            ["--variants", "maybe"],
        ):
            with self.subTest(extra=extra):
                code, _ = self.main(FakeCli(self.out), *extra)

                self.assertEqual(2, code)


if __name__ == "__main__":
    unittest.main()
