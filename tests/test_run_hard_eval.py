from __future__ import annotations

import contextlib
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

ROOT = Path(__file__).resolve().parents[1]
# Временные файлы тестов — в .tmp/ проекта, как в tests/repository_fixture.py.
TEMP_ROOT = ROOT / ".tmp" / "tests"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import cli_isolation as ci
import hard_eval_summary as hs
import run_hard_eval as rh
from test_hard_eval_summary import SKILL, make_set

CLAUDE, CODEX = hs.MODELS
COMMITTED_SKILL = "---\nname: developing-ai-agents\n---\n\nСнимок из коммита.\n"
AUTH = '{"auth_mode": "chatgpt", "tokens": {"refresh_token": "test"}}'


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


def claude_result(text: str, *, error: bool = False) -> dict[str, Any]:
    return {
        "type": "result",
        "subtype": "success",
        "is_error": error,
        "result": text,
    }


LONG_ANSWER = "Дубль события в шаге 7. " * 40

SKILLS_BLOCK = (
    "<skills_instructions>\n## Skills\n### Skill roots\n"
    "- `r0` = `{home}/skills/.system`\n"
    "- `r1` = `/home/u/.agents/skills`\n"
    "### Available skills\n"
    "- imagegen: (file: r0/imagegen/SKILL.md)\n"
    "- speech-to-text: (file: r1/speech-to-text/SKILL.md)\n"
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
    skills_block: str = SKILLS_BLOCK.format(home="/tmp/codex-home"),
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


def codex_stdout(answer: str = LONG_ANSWER) -> str:
    return stream(
        {"type": "thread.started", "thread_id": "t-1"},
        {"type": "turn.started"},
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
        {
            "type": "item.completed",
            "item": {"id": "i2", "type": "agent_message", "text": answer},
        },
        {"type": "turn.completed", "usage": {"input_tokens": 1, "output_tokens": 1}},
    )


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


MARKERS_WITH = rh.leak_markers("with", Path("/repo"))
MARKERS_WITHOUT = rh.leak_markers("without", Path("/repo"))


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
            "CODEX_HOME": "/home/u/.codex",
            "CODEX_THREAD_ID": "t",
            "CLAUDE_EFFORT": "max",
            "HTTPS_PROXY": "http://proxy",
        }

        env = rh.codex_env(environ, Path("/var/tmp/run/codex-home"))

        self.assertEqual(
            {
                "PATH": "/bin",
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

    def test_user_plugin_breaks_isolation(self) -> None:
        plugin = {"name": "duck-factory", "path": "/home/u/.claude/plugins/cache/x"}

        outcome = self.inspect(0, claude_init([plugin]), claude_result(LONG_ANSWER))

        self.assertTrue(outcome.ok)
        self.assertFalse(outcome.isolation_ok)
        self.assertIn("duck-factory", outcome.problems[0])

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

    def test_error_result_fails(self) -> None:
        outcome = self.inspect(0, claude_init(), claude_result("boom", error=True))

        self.assertFalse(outcome.ok)
        self.assertFalse(outcome.retryable)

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
            file_path="/home/u/.claude/plugins/cache/x/developing-ai-agents/SKILL.md",
        )

        allowed = self.inspect(
            0, claude_init(), copy, claude_result(LONG_ANSWER), variant="with"
        )
        denied = self.inspect(
            0, claude_init(), plugin, claude_result(LONG_ANSWER), variant="with"
        )

        self.assertTrue(allowed.isolation_ok)
        self.assertFalse(denied.isolation_ok)

    def test_web_tools_are_counted(self) -> None:
        outcome = self.inspect(
            0,
            claude_init(),
            tool_use("WebSearch", query="x"),
            claude_result(LONG_ANSWER),
        )

        self.assertEqual(1, outcome.network_calls)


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
        )

    def test_clean_run(self) -> None:
        outcome = self.inspect()

        self.assertTrue(outcome.ok, outcome.error)
        self.assertTrue(outcome.isolation_ok, outcome.problems)
        self.assertEqual(LONG_ANSWER, outcome.answer)
        self.assertEqual(CODEX, outcome.model_seen)
        self.assertEqual(["imagegen", "speech-to-text"], outcome.isolation["skills"])

    def test_no_session_log_is_not_confirmed(self) -> None:
        outcome = self.inspect(sessions=[])

        self.assertTrue(outcome.ok)
        self.assertFalse(outcome.isolation_ok)
        self.assertIn("нет журнала сессии", outcome.problems[0])

    def test_installed_plugin_skills_break_isolation(self) -> None:
        outcome = self.inspect(sessions=[codex_session(PLUGIN_SKILLS_BLOCK)])

        self.assertFalse(outcome.isolation_ok)
        joined = " ".join(outcome.problems)
        self.assertIn("developing-ai-agents:developing-ai-agents", joined)
        self.assertIn("/plugins/", joined)

    def test_skill_from_user_skill_root_breaks_isolation(self) -> None:
        block = SKILLS_BLOCK.format(home="/tmp/h").replace(
            "- speech-to-text:", "- designing-ai-infra:"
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
        session = codex_session("")
        session[2]["payload"]["state"]["host_skills"] = {"body": PLUGIN_SKILLS_BLOCK}

        outcome = self.inspect(sessions=[session])

        self.assertFalse(outcome.isolation_ok)

    def test_without_variant_context_must_not_name_the_skill(self) -> None:
        session = codex_session(extra=[developer("Навык designing-ai-infra доступен.")])

        without = self.inspect(sessions=[session])
        with_skill = self.inspect(sessions=[session], variant="with")

        self.assertFalse(without.isolation_ok)
        self.assertTrue(with_skill.isolation_ok, with_skill.problems)

    def test_tool_call_into_skill_breaks_without_variant(self) -> None:
        call = {
            "type": "response_item",
            "payload": {
                "type": "custom_tool_call",
                "name": "exec",
                "input": "cat /home/u/.codex/plugins/cache/x/SKILL.md",
            },
        }

        outcome = self.inspect(sessions=[codex_session(extra=[call])])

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

    def test_web_search_is_counted(self) -> None:
        call = {"type": "response_item", "payload": {"type": "web_search_call"}}

        outcome = self.inspect(sessions=[codex_session(extra=[call])])

        self.assertEqual(1, outcome.network_calls)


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


def make_repo(root: Path) -> tuple[Path, Path]:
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
    data = make_set()
    for task in data["evals"]:
        for path in task["files"]:
            (plugin / path).write_text(f"данные {task['id']}\n", encoding="utf-8")
    set_path = plugin / "evals" / "benchmark-hard-v1.json"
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
    auth: str | None
    runs_seen: int


class FakeCli:
    """Подставной запускатель: отвечает как claude -p и codex exec, не обращаясь к API."""

    def __init__(
        self,
        out_dir: Path,
        plan: Mapping[tuple[str, str, str], Sequence[str]] | None = None,
    ) -> None:
        self.out_dir = out_dir
        self.plan = {key: list(value) for key, value in (plan or {}).items()}
        self.calls: list[Call] = []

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
        home = Path(env["CODEX_HOME"]) if "CODEX_HOME" in env else None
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
                auth=(home / "auth.json").read_text(encoding="utf-8") if home else None,
                runs_seen=len(json.loads(runs.read_text(encoding="utf-8"))["runs"])
                if runs.exists()
                else -1,
            )
        )
        answer = f"Ответ {key[0]} {model} {variant}. " + LONG_ANSWER
        if model == CLAUDE:
            return self.claude(behaviour, answer)
        assert home is not None
        return self.codex(behaviour, answer, home)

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
            return ci.Completed(1, "", "boom")
        plugins = [{"name": "duck", "path": "/p"}] if behaviour == "plugin" else []
        return ci.Completed(0, stream(claude_init(plugins), claude_result(answer)), "")

    @staticmethod
    def codex(behaviour: str, answer: str, home: Path) -> ci.Completed:
        if behaviour == "fail":
            return ci.Completed(1, "", "boom")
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
        return ci.Completed(0, codex_stdout(answer), "")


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
        self.assertEqual(
            {"claude": "claude 9.9.9", "codex": "codex 9.9.9"}, runs["cli_versions"]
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

    def test_isolation_failure_keeps_answer_out_of_answers(self) -> None:
        plan = {
            ("h01", CLAUDE, "without"): ["plugin"],
            ("h01", CODEX, "with"): ["no-session"],
        }
        fake = FakeCli(self.out, plan)

        code, _ = self.main(fake, "--only", "h01")

        self.assertEqual(1, code)
        records = {(r["model"], r["variant"]): r for r in self.runs()["runs"]}
        for key in ((CLAUDE, "without"), (CODEX, "with")):
            record = records[key]
            self.assertEqual("ok", record["status"])
            self.assertFalse(record["isolation_ok"])
            self.assertIsNone(record["answer_path"])
            self.assertTrue(any(p.endswith(".answer.md") for p in record["raw"]))
        rerun = FakeCli(self.out)
        self.main(rerun, "--only", "h01")
        self.assertEqual(
            sorted([("h01", CLAUDE, "without"), ("h01", CODEX, "with")]),
            sorted(call.key for call in rerun.calls),
        )

    def test_changed_set_refuses_to_mix_runs(self) -> None:
        self.main(FakeCli(self.out), "--only", "h01")
        data = json.loads(self.set_path.read_text(encoding="utf-8"))
        data["evals"][0]["prompt"] += " Уточнение."
        self.set_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

        code, errors = self.main(FakeCli(self.out))

        self.assertEqual(2, code)
        self.assertIn("другой версии набора", errors)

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
