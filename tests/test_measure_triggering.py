from __future__ import annotations

import contextlib
import hashlib
import io
import itertools
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
# Временные файлы тестов — в .tmp/ проекта, как в tests/repository_fixture.py.
TEMP_ROOT = ROOT / ".tmp" / "tests"
sys.path.insert(0, str(ROOT / "scripts"))

import measure_triggering as mt

CANDIDATE = "developing-ai-agents"
NEIGHBOR = "designing-ai-infra"


def temp_root() -> Path:
    TEMP_ROOT.mkdir(parents=True, exist_ok=True)
    return TEMP_ROOT


def temp_dir() -> Path:
    return Path(tempfile.mkdtemp(dir=temp_root()))


def init_event(
    plugins: Mapping[str, Path | str], model: str = "claude-test"
) -> dict[str, object]:
    entries: list[dict[str, str]] = [
        {"name": name, "path": str(path), "source": f"{name}@inline"}
        for name, path in plugins.items()
    ]
    entries.append(
        {"name": "cc-plugin-privacy", "path": "builtin", "source": "x@builtin"}
    )
    return {
        "type": "system",
        "subtype": "init",
        "model": model,
        "plugins": entries,
        "skills": [f"{name}:{name}" for name in plugins] + ["dataviz"],
    }


def skill_event(name: str) -> dict[str, object]:
    return {
        "type": "assistant",
        "message": {
            "content": [{"type": "tool_use", "name": "Skill", "input": {"skill": name}}]
        },
    }


RESULT_OK: dict[str, object] = {
    "type": "result",
    "subtype": "success",
    "is_error": False,
}


def stream(*events: Mapping[str, object]) -> str:
    return "\n".join(json.dumps(event) for event in events) + "\n"


EXPECTED = {CANDIDATE: Path("/plugins/cand"), NEIGHBOR: Path("/plugins/nb")}


def inspect(returncode: int | None, *events: Mapping[str, object]) -> mt.Attempt:
    return mt.inspect_run(returncode, stream(*events), EXPECTED)


def ok_attempt(triggered: bool) -> mt.Attempt:
    return mt.Attempt(ok=True, triggered=triggered, skills=[], exit_code=0)


def failed_attempt() -> mt.Attempt:
    return mt.Attempt(ok=False, triggered=None, skills=[], exit_code=1, error="x")


def query(identifier: str, should_trigger: bool, borderline: bool = False) -> mt.Query:
    return mt.Query(
        id=identifier,
        query=f"запрос {identifier}",
        should_trigger=should_trigger,
        reason="r",
        borderline=borderline,
        group="g",
    )


class InspectRunTests(unittest.TestCase):
    def test_skill_call_after_clean_exit_counts_as_triggered(self) -> None:
        attempt = inspect(
            0, init_event(EXPECTED), skill_event(f"{CANDIDATE}:{CANDIDATE}"), RESULT_OK
        )

        self.assertTrue(attempt.ok)
        self.assertIs(True, attempt.triggered)
        self.assertEqual("claude-test", attempt.model)

    def test_bare_skill_name_also_counts(self) -> None:
        attempt = inspect(0, init_event(EXPECTED), skill_event(CANDIDATE), RESULT_OK)

        self.assertIs(True, attempt.triggered)

    def test_clean_exit_without_skill_call_is_not_triggered(self) -> None:
        attempt = inspect(0, init_event(EXPECTED), RESULT_OK)

        self.assertTrue(attempt.ok)
        self.assertIs(False, attempt.triggered)

    def test_neighbor_skill_is_recorded_but_does_not_count(self) -> None:
        attempt = inspect(
            0, init_event(EXPECTED), skill_event(f"{NEIGHBOR}:{NEIGHBOR}"), RESULT_OK
        )

        self.assertIs(False, attempt.triggered)
        self.assertEqual([f"{NEIGHBOR}:{NEIGHBOR}"], attempt.skills)

    def test_nonzero_exit_without_skill_is_failure_not_miss(self) -> None:
        attempt = inspect(1, init_event(EXPECTED), RESULT_OK)

        self.assertFalse(attempt.ok)
        self.assertIsNone(attempt.triggered)
        self.assertEqual(1, attempt.exit_code)

    def test_nonzero_exit_with_skill_is_still_failure(self) -> None:
        attempt = inspect(
            1, init_event(EXPECTED), skill_event(f"{CANDIDATE}:{CANDIDATE}"), RESULT_OK
        )

        self.assertFalse(attempt.ok)
        self.assertIsNone(attempt.triggered)

    def test_missing_result_event_is_failure(self) -> None:
        attempt = inspect(0, init_event(EXPECTED), skill_event(CANDIDATE))

        self.assertFalse(attempt.ok)

    def test_result_with_error_flag_is_failure(self) -> None:
        # Так выглядит блокировка сети: subtype success, но is_error true.
        result = {"type": "result", "subtype": "success", "is_error": True}

        attempt = inspect(0, init_event(EXPECTED), result)

        self.assertFalse(attempt.ok)

    def test_timeout_is_failure(self) -> None:
        attempt = mt.inspect_run(None, "", EXPECTED)

        self.assertFalse(attempt.ok)
        self.assertIn("timeout", attempt.error or "")

    def test_nonzero_exit_reports_result_text(self) -> None:
        result = {
            "type": "result",
            "subtype": "success",
            "is_error": True,
            "result": "You've hit your weekly limit · resets Nov 29",
        }

        attempt = inspect(1, init_event(EXPECTED), result)

        self.assertEqual(
            "exit code 1: You've hit your weekly limit · resets Nov 29", attempt.error
        )

    def test_nonzero_exit_reports_result_errors(self) -> None:
        result = {
            "type": "result",
            "subtype": "error_max_turns",
            "is_error": True,
            "errors": ["Reached maximum number of turns (10)"],
        }

        attempt = inspect(1, init_event(EXPECTED), result)

        self.assertEqual(
            "exit code 1: Reached maximum number of turns (10)", attempt.error
        )

    def test_error_result_after_clean_exit_reports_errors(self) -> None:
        result = {
            "type": "result",
            "subtype": "error_during_execution",
            "is_error": True,
            "errors": ["tool crashed"],
        }

        attempt = inspect(0, init_event(EXPECTED), result)

        self.assertFalse(attempt.ok)
        self.assertIn("tool crashed", attempt.error or "")

    def test_timeout_keeps_what_the_partial_output_shows(self) -> None:
        partial = stream(init_event(EXPECTED), skill_event(CANDIDATE))

        attempt = mt.inspect_run(None, partial, EXPECTED)

        self.assertFalse(attempt.ok)
        self.assertEqual([CANDIDATE], attempt.skills)
        self.assertEqual("claude-test", attempt.model)

    def test_garbage_lines_are_skipped(self) -> None:
        text = "not json\n" + stream(init_event(EXPECTED), RESULT_OK)

        attempt = mt.inspect_run(0, text, EXPECTED)

        self.assertTrue(attempt.ok)

    def test_missing_init_event_breaks_isolation(self) -> None:
        attempt = inspect(0, RESULT_OK)

        self.assertFalse(attempt.ok)
        self.assertIn("isolation", attempt.error or "")

    def test_extra_installed_plugin_breaks_isolation(self) -> None:
        plugins = {**EXPECTED, "duck-factory": Path("/home/u/.claude/plugins/df")}

        attempt = inspect(0, init_event(plugins), RESULT_OK)

        self.assertFalse(attempt.ok)
        self.assertIn("isolation", attempt.error or "")

    def test_installed_copy_instead_of_candidate_breaks_isolation(self) -> None:
        plugins = {**EXPECTED, CANDIDATE: Path("/home/u/.claude/plugins/cache/x")}

        attempt = inspect(0, init_event(plugins), RESULT_OK)

        self.assertFalse(attempt.ok)
        self.assertIn("isolation", attempt.error or "")


class SkillListTests(unittest.TestCase):
    def init_with_skills(self, skills: list[str]) -> dict[str, object]:
        event = init_event(EXPECTED)
        event["skills"] = skills
        return event

    def test_foreign_plugin_skill_breaks_isolation(self) -> None:
        # Плагин не в списке plugins, но его скилл виден модели.
        skills = [f"{CANDIDATE}:{CANDIDATE}", f"{NEIGHBOR}:{NEIGHBOR}", "duck:grill"]

        attempt = inspect(0, self.init_with_skills(skills), RESULT_OK)

        self.assertFalse(attempt.ok)
        self.assertIn("isolation", attempt.error or "")
        self.assertIn("duck:grill", attempt.error or "")

    def test_missing_expected_skill_breaks_isolation(self) -> None:
        skills = [f"{CANDIDATE}:{CANDIDATE}", "dataviz"]

        attempt = inspect(0, self.init_with_skills(skills), RESULT_OK)

        self.assertFalse(attempt.ok)
        self.assertIn(f"{NEIGHBOR}:{NEIGHBOR}", attempt.error or "")

    def test_skills_without_namespace_are_recorded(self) -> None:
        skills = [
            f"{CANDIDATE}:{CANDIDATE}",
            f"{NEIGHBOR}:{NEIGHBOR}",
            "dataviz",
            "run",
        ]

        attempt = inspect(0, self.init_with_skills(skills), RESULT_OK)

        self.assertTrue(attempt.ok)
        self.assertEqual(["dataviz", "run"], attempt.unnamespaced_skills)


class RunSubprocessTests(unittest.TestCase):
    def test_timeout_returns_decoded_partial_output(self) -> None:
        script = "import time; print('partial', flush=True); time.sleep(30)"

        completed = mt.run_subprocess(
            [sys.executable, "-c", script], Path.cwd(), {}, timeout=2
        )

        self.assertIsNone(completed.returncode)
        self.assertEqual("partial\n", completed.stdout)


class SlotTests(unittest.TestCase):
    def test_failure_is_retried_until_success(self) -> None:
        attempts = iter([failed_attempt(), ok_attempt(True)])

        slot = mt.run_slot(lambda: next(attempts), max_retries=2)

        self.assertEqual([False, True], [a.ok for a in slot])

    def test_no_more_than_two_retries(self) -> None:
        calls: list[int] = []

        def attempt() -> mt.Attempt:
            calls.append(1)
            return failed_attempt()

        slot = mt.run_slot(attempt, max_retries=2)

        self.assertEqual(3, len(calls))
        self.assertFalse(any(a.ok for a in slot))


class QueryResultTests(unittest.TestCase):
    def test_borderline_majority_of_three_with_all_outcomes(self) -> None:
        slots = [[ok_attempt(True)], [ok_attempt(False)], [ok_attempt(True)]]

        result = mt.query_result(query("b1", True, borderline=True), slots)

        self.assertEqual([True, False, True], result["outcomes"])
        self.assertIs(True, result["triggered"])
        self.assertIs(True, result["complete"])

    def test_borderline_counts_only_successful_runs(self) -> None:
        slots = [
            [failed_attempt(), ok_attempt(True)],
            [ok_attempt(False)],
            [ok_attempt(False)],
        ]

        result = mt.query_result(query("b2", False, borderline=True), slots)

        self.assertEqual([True, False, False], result["outcomes"])
        self.assertIs(False, result["triggered"])
        self.assertIs(True, result["pass"])
        self.assertEqual(1, result["failed_attempts"])

    def test_slot_without_success_makes_query_incomplete(self) -> None:
        slots = [[failed_attempt(), failed_attempt(), failed_attempt()]]

        result = mt.query_result(query("p1", True), slots)

        self.assertIs(False, result["complete"])
        self.assertIsNone(result["triggered"])
        self.assertIsNone(result["pass"])

    def test_majority_on_every_combination_of_three_votes(self) -> None:
        for votes in itertools.product([True, False], repeat=3):
            with self.subTest(votes=votes):
                slots = [[ok_attempt(vote)] for vote in votes]

                result = mt.query_result(query("b", True, borderline=True), slots)

                self.assertEqual(list(votes), result["outcomes"])
                self.assertIs(sum(votes) >= 2, result["triggered"])

    def test_runs_required_follows_borderline_flag(self) -> None:
        self.assertEqual(1, mt.runs_required(query("p", True)))
        self.assertEqual(3, mt.runs_required(query("b", True, borderline=True)))


def results_for(positive_hits: int, negative_hits: int) -> list[dict[str, object]]:
    results = []
    for index in range(25):
        slots = [[ok_attempt(index < positive_hits)]]
        results.append(mt.query_result(query(f"p{index}", True), slots))
    for index in range(25):
        slots = [[ok_attempt(index < negative_hits)]]
        results.append(mt.query_result(query(f"n{index}", False), slots))
    return results


FULL = (25, 25)


class SummaryTests(unittest.TestCase):
    def test_run_short_of_the_set_fails_gate_as_partial(self) -> None:
        positives_only = results_for(25, 0)[:25]

        summary = mt.summarize(
            positives_only, min_positive=23, max_negative=1, set_sizes=FULL
        )

        self.assertEqual({"triggered": 25, "total": 25}, summary["positive"])
        self.assertEqual({"triggered": 0, "total": 0}, summary["negative"])
        self.assertIs(False, summary["gate_passed"])
        self.assertTrue(any("partial run" in f for f in summary["gate_failures"]))

    def test_filtered_run_never_passes_gate(self) -> None:
        summary = mt.summarize(
            results_for(25, 0),
            min_positive=23,
            max_negative=1,
            set_sizes=FULL,
            filtered=True,
        )

        self.assertIs(False, summary["gate_passed"])
        self.assertTrue(any("partial run" in f for f in summary["gate_failures"]))

    def test_passed_gate_has_no_failures(self) -> None:
        summary = mt.summarize(
            results_for(25, 0), min_positive=23, max_negative=1, set_sizes=FULL
        )

        self.assertEqual([], summary["gate_failures"])

    def test_gate_passes_at_threshold(self) -> None:
        summary = mt.summarize(
            results_for(23, 1), min_positive=23, max_negative=1, set_sizes=FULL
        )

        self.assertEqual({"triggered": 23, "total": 25}, summary["positive"])
        self.assertEqual({"triggered": 1, "total": 25}, summary["negative"])
        self.assertIs(True, summary["gate_passed"])

    def test_too_few_positive_fails_gate(self) -> None:
        summary = mt.summarize(
            results_for(22, 0), min_positive=23, max_negative=1, set_sizes=FULL
        )

        self.assertIs(False, summary["gate_passed"])
        self.assertEqual(3, len(summary["misses"]))

    def test_too_many_negative_fails_gate(self) -> None:
        summary = mt.summarize(
            results_for(25, 2), min_positive=23, max_negative=1, set_sizes=FULL
        )

        self.assertIs(False, summary["gate_passed"])
        self.assertEqual(["n0", "n1"], summary["false_triggers"])

    def test_incomplete_query_fails_gate_even_with_good_counts(self) -> None:
        results = results_for(25, 0)
        results[-1] = mt.query_result(query("n24", False), [[failed_attempt()] * 3])

        summary = mt.summarize(results, min_positive=23, max_negative=1, set_sizes=FULL)

        self.assertEqual(["n24"], summary["incomplete"])
        self.assertEqual(3, summary["failed_attempts"])
        self.assertIs(False, summary["gate_passed"])


class EvalSetTests(unittest.TestCase):
    def write(self, queries: list[dict[str, object]]) -> Path:
        directory = temp_dir()
        self.addCleanup(shutil.rmtree, directory)
        path = directory / "set.json"
        path.write_text(json.dumps({"queries": queries}), encoding="utf-8")
        return path

    def valid(self, identifier: str) -> dict[str, object]:
        return {
            "id": identifier,
            "query": "q",
            "should_trigger": True,
            "reason": "r",
            "borderline": False,
            "group": "g",
        }

    def test_loads_valid_set(self) -> None:
        queries = mt.load_eval_set(self.write([self.valid("a"), self.valid("b")]))

        self.assertEqual(["a", "b"], [q.id for q in queries])

    def test_missing_field_is_rejected(self) -> None:
        entry = self.valid("a")
        del entry["borderline"]

        with self.assertRaises(mt.EvalSetError):
            mt.load_eval_set(self.write([entry]))

    def test_non_bool_flag_is_rejected(self) -> None:
        entry = self.valid("a")
        entry["should_trigger"] = "yes"

        with self.assertRaises(mt.EvalSetError):
            mt.load_eval_set(self.write([entry]))

    def test_id_that_is_unsafe_in_a_file_name_is_rejected(self) -> None:
        for identifier in ("../x", "p 1", "p/1", ""):
            with (
                self.subTest(identifier=identifier),
                self.assertRaises(mt.EvalSetError),
            ):
                mt.load_eval_set(self.write([self.valid(identifier)]))

    def test_id_with_trailing_newline_is_rejected(self) -> None:
        with self.assertRaises(mt.EvalSetError):
            mt.load_eval_set(self.write([self.valid("p1\n")]))

    def test_id_longer_than_64_is_rejected(self) -> None:
        with self.assertRaises(mt.EvalSetError):
            mt.load_eval_set(self.write([self.valid("a" * 65)]))
        self.assertEqual(
            "a" * 64, mt.load_eval_set(self.write([self.valid("a" * 64)]))[0].id
        )

    def test_id_with_letters_digits_dash_underscore_is_accepted(self) -> None:
        queries = mt.load_eval_set(self.write([self.valid("p_01-a")]))

        self.assertEqual("p_01-a", queries[0].id)

    def test_duplicate_id_is_rejected(self) -> None:
        with self.assertRaises(mt.EvalSetError):
            mt.load_eval_set(self.write([self.valid("a"), self.valid("a")]))


class FrontmatterTests(unittest.TestCase):
    """Замер не разбирает frontmatter: он хеширует весь блок как есть."""

    def test_block_between_the_first_two_dashes_is_taken_verbatim(self) -> None:
        text = '---\nname: x\ndescription: "quoted" # c\n  more\n---\n# Body\n---\n'

        self.assertEqual(
            'name: x\ndescription: "quoted" # c\n  more', mt.frontmatter_block(text)
        )

    def test_missing_frontmatter_is_an_error(self) -> None:
        for text in ("# Body\n", "---\nname: x\n"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                mt.frontmatter_block(text)

    def test_runs_as_a_module_despite_a_foreign_validate_package(self) -> None:
        # В системе есть чужой пакет validate; запуск через -m не должен его брать.
        result = subprocess.run(
            [sys.executable, "-B", "-m", "scripts.measure_triggering", "--help"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(0, result.returncode, result.stderr)


class IsolationTests(unittest.TestCase):
    def test_command_uses_only_given_plugins_without_user_settings(self) -> None:
        command = mt.build_command("q", [Path("/c"), Path("/n")], model=None)

        self.assertEqual(["claude", "-p", "q"], command[:3])
        index = command.index("--setting-sources")
        self.assertEqual("", command[index + 1])
        self.assertIn("--strict-mcp-config", command)
        self.assertIn("--no-session-persistence", command)
        self.assertNotIn("--safe-mode", command)
        plugin_dirs = [
            command[i + 1] for i, arg in enumerate(command) if arg == "--plugin-dir"
        ]
        self.assertEqual(["/c", "/n"], plugin_dirs)
        self.assertNotIn("--model", command)

    def test_model_is_passed_when_given(self) -> None:
        command = mt.build_command("q", [Path("/c")], model="claude-x")

        self.assertEqual("claude-x", command[command.index("--model") + 1])

    def test_env_drops_parent_session_variables_and_keeps_network(self) -> None:
        environ = {
            "CLAUDECODE": "1",
            "CLAUDE_EFFORT": "xhigh",
            "CLAUDE_CODE_SESSION_ID": "s",
            "CODEX_COMPANION_SESSION_ID": "c",
            "HTTPS_PROXY": "http://proxy",
            "PATH": "/bin",
        }

        env = mt.isolated_env(environ)

        self.assertEqual({"HTTPS_PROXY": "http://proxy", "PATH": "/bin"}, env)

    def test_env_keeps_auth_provider_and_config_dir(self) -> None:
        kept = {
            "CLAUDE_CODE_OAUTH_TOKEN": "t",
            "CLAUDE_CODE_USE_BEDROCK": "1",
            "CLAUDE_CODE_USE_VERTEX": "1",
            "CLAUDE_CODE_USE_FOUNDRY": "1",
            "CLAUDE_CONFIG_DIR": "/cfg",
        }

        self.assertEqual(kept, mt.isolated_env(kept))

    def test_env_keeps_provider_and_auth_families_by_pattern(self) -> None:
        # Имена из бинарника Claude Code 2.1.332, которых нет в явном перечне.
        names = [
            "CLAUDE_CODE_USE_MANTLE",
            "CLAUDE_CODE_USE_GATEWAY",
            "CLAUDE_CODE_USE_ANTHROPIC_AWS",
            "CLAUDE_CODE_SKIP_BEDROCK_AUTH",
            "CLAUDE_CODE_CLIENT_CERT",
            "CLAUDE_CODE_CLIENT_KEY",
            "CLAUDE_CODE_OAUTH_REFRESH_TOKEN",
        ]
        environ = dict.fromkeys(names, "x")

        self.assertEqual(environ, mt.isolated_env(environ))

    def test_env_drops_skip_variables_that_are_not_auth(self) -> None:
        env = mt.isolated_env({"CLAUDE_CODE_SKIP_PROMPT_HISTORY": "1"})

        self.assertEqual({}, env)

    def test_env_keep_patterns_match_whole_names(self) -> None:
        env = mt.isolated_env({"CLAUDE_CONFIG_DIR_X": "1", "CLAUDE_CONFIG_DIR": "/c"})

        self.assertEqual({"CLAUDE_CONFIG_DIR": "/c"}, env)

    def test_env_drops_skill_listing_budget(self) -> None:
        env = mt.isolated_env({"SLASH_COMMAND_TOOL_CHAR_BUDGET": "100", "PATH": "/b"})

        self.assertEqual({"PATH": "/b"}, env)

    def test_env_drops_every_session_variable_seen_in_v7(self) -> None:
        # Переменные родительской сессии, которые были при замере v7.
        seen = [
            "CLAUDECODE",
            "CLAUDE_CODE_BRIDGE_SESSION_ID",
            "CLAUDE_CODE_CHILD_NOTES_DIR",
            "CLAUDE_CODE_CHILD_SESSION",
            "CLAUDE_CODE_ENABLE_TELEMETRY",
            "CLAUDE_CODE_ENTRYPOINT",
            "CLAUDE_CODE_EXECPATH",
            "CLAUDE_CODE_MAX_WEB_SEARCHES_PER_SESSION",
            "CLAUDE_CODE_MESSAGING_SOCKET",
            "CLAUDE_CODE_MESSAGING_TOKEN",
            "CLAUDE_CODE_SESSION_ATTENDED",
            "CLAUDE_CODE_SESSION_ID",
            "CLAUDE_EFFORT",
            "CLAUDE_PID",
            "CLAUDE_PLUGIN_DATA",
            "CODEX_COMPANION_SESSION_ID",
            "CODEX_COMPANION_TRANSCRIPT_PATH",
        ]

        self.assertEqual({}, mt.isolated_env(dict.fromkeys(seen, "x")))

    def test_neutral_base_passes(self) -> None:
        with tempfile.TemporaryDirectory(dir=temp_root()) as raw:
            base = Path(raw) / "a" / "b"
            base.mkdir(parents=True)

            mt.check_neutral(base, stop=Path(raw))

    def test_git_repository_is_not_neutral(self) -> None:
        with tempfile.TemporaryDirectory(dir=temp_root()) as raw:
            (Path(raw) / ".git").mkdir()
            base = Path(raw) / "work"
            base.mkdir()

            with self.assertRaises(mt.NotNeutralError):
                mt.check_neutral(base, stop=Path(raw))

    def test_claude_md_in_ancestor_is_not_neutral(self) -> None:
        with tempfile.TemporaryDirectory(dir=temp_root()) as raw:
            (Path(raw) / "CLAUDE.md").write_text("x", encoding="utf-8")
            base = Path(raw) / "work"
            base.mkdir()

            with self.assertRaises(mt.NotNeutralError):
                mt.check_neutral(base, stop=Path(raw))


def git(repo: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *arguments],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def make_plugin_repo(root: Path, name: str, version: str, description: str) -> Path:
    repo = root / f"{name}-repo"
    plugin = repo / "plugins" / name
    (plugin / ".claude-plugin").mkdir(parents=True)
    (plugin / ".claude-plugin" / "plugin.json").write_text(
        json.dumps({"name": name, "version": version}), encoding="utf-8"
    )
    skill = plugin / "skills" / name
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n\n# Body\n",
        encoding="utf-8",
    )
    git(repo.parent, "init", "-q", str(repo))
    git(repo, "add", ".")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@e", "commit", "-qm", "init")
    return repo


class FakeClaude:
    """Подставной запускатель: отвечает как claude -p, не обращаясь к API."""

    def __init__(
        self,
        triggers: Mapping[str, bool],
        failures: Mapping[str, int] | None = None,
        leftover: str | None = None,
    ) -> None:
        self.triggers = triggers
        self.failures = dict(failures or {})
        self.leftover = leftover
        self.calls: list[tuple[list[str], Path, dict[str, str]]] = []
        self.descriptions: list[str] = []

    def __call__(
        self,
        command: Sequence[str],
        cwd: Path,
        env: Mapping[str, str],
        timeout: float,
    ) -> mt.Completed:
        self.calls.append((list(command), cwd, dict(env)))
        if list(command) == ["claude", "--version"]:
            return mt.Completed(0, "9.9.9 (Claude Code)\n", "")
        text = command[2]
        plugin_dirs = [
            Path(command[i + 1])
            for i, arg in enumerate(command)
            if arg == "--plugin-dir"
        ]
        skill_md = plugin_dirs[0] / "skills" / CANDIDATE / "SKILL.md"
        self.descriptions.append(skill_md.read_text(encoding="utf-8"))
        if self.leftover:
            (cwd / self.leftover).write_text("x", encoding="utf-8")
        if self.failures.get(text, 0) > 0:
            self.failures[text] -= 1
            return mt.Completed(1, "", "boom")
        events: list[Mapping[str, object]] = [
            init_event({CANDIDATE: plugin_dirs[0], NEIGHBOR: plugin_dirs[1]})
        ]
        if self.triggers[text]:
            events.append(skill_event(f"{CANDIDATE}:{CANDIDATE}"))
        events.append(RESULT_OK)
        return mt.Completed(0, stream(*events), "")


def no_check(base: Path) -> None:
    return None


class MainTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = temp_dir()
        self.addCleanup(shutil.rmtree, self.temp)
        self.repo = make_plugin_repo(self.temp, CANDIDATE, "9.0.0", "Committed text")
        self.neighbor = make_plugin_repo(self.temp, NEIGHBOR, "1.2.3", "Infra text")
        self.base = self.temp / "work"
        self.base.mkdir()
        self.output = self.temp / "out.json"
        self.eval_set = self.temp / "set.json"
        queries = [
            {
                "id": "p1",
                "query": "нужный",
                "should_trigger": True,
                "reason": "r",
                "borderline": False,
                "group": "g",
            },
            {
                "id": "n1",
                "query": "лишний",
                "should_trigger": False,
                "reason": "r",
                "borderline": True,
                "group": "g",
            },
        ]
        self.eval_set.write_text(json.dumps({"queries": queries}), encoding="utf-8")

    def run_main(
        self, runner: Callable[..., mt.Completed], *extra: str
    ) -> tuple[int, dict[str, Any]]:
        with contextlib.redirect_stdout(io.StringIO()):
            code = self.main(runner, *extra)
        return code, json.loads(self.output.read_text(encoding="utf-8"))

    def main(self, runner: Callable[..., mt.Completed], *extra: str) -> int:
        return mt.main(
            [
                "--repo",
                str(self.repo),
                "--candidate",
                "HEAD",
                "--neighbor-repo",
                str(self.neighbor),
                "--neighbor-commit",
                "HEAD",
                "--eval-set",
                str(self.eval_set),
                "--output",
                str(self.output),
                "--workdir-base",
                str(self.base),
                "--min-positive",
                "1",
                "--max-negative",
                "0",
                "--workers",
                "2",
                *extra,
            ],
            runner=runner,
            neutral_check=no_check,
        )

    def test_candidate_comes_from_commit_not_working_tree(self) -> None:
        skill_md = self.repo / "plugins" / CANDIDATE / "skills" / CANDIDATE / "SKILL.md"
        skill_md.write_text(
            "---\nname: x\ndescription: Uncommitted\n---\n", encoding="utf-8"
        )
        fake = FakeClaude({"нужный": True, "лишний": False})

        code, payload = self.run_main(fake)

        self.assertEqual(0, code)
        self.assertTrue(all("Committed text" in d for d in fake.descriptions))
        candidate = payload["meta"]["candidate"]
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), candidate["commit"])
        self.assertEqual("9.0.0", candidate["version"])
        block = f"name: {CANDIDATE}\ndescription: Committed text"
        self.assertEqual(block, candidate["frontmatter"])
        self.assertEqual(
            hashlib.sha256(block.encode()).hexdigest(), candidate["frontmatter_sha256"]
        )
        self.assertNotIn("description_sha256", candidate)
        skill_dir = f"HEAD:plugins/{CANDIDATE}/skills/{CANDIDATE}"
        self.assertEqual(
            git(self.repo, "rev-parse", skill_dir), candidate["skill_tree"]
        )
        neighbor = payload["meta"]["neighbor"]
        self.assertEqual(git(self.neighbor, "rev-parse", "HEAD"), neighbor["commit"])
        self.assertEqual("1.2.3", neighbor["version"])
        self.assertEqual(
            f"name: {NEIGHBOR}\ndescription: Infra text", neighbor["frontmatter"]
        )
        self.assertEqual("9.9.9 (Claude Code)", payload["meta"]["claude_version"])
        self.assertEqual(["claude-test"], payload["meta"]["models_seen"])
        self.assertIn("date_started", payload["meta"])
        script = ROOT / "scripts" / "measure_triggering.py"
        self.assertEqual(
            hashlib.sha256(script.read_bytes()).hexdigest(),
            payload["meta"]["script_sha256"],
        )

    def test_script_hash_is_taken_when_the_script_is_loaded(self) -> None:
        # Скрипт могут править во время долгого замера: в результат идёт хеш
        # того кода, который работал, а не файла на диске в конце.
        original = mt.SCRIPT_SHA256
        self.addCleanup(setattr, mt, "SCRIPT_SHA256", original)
        mt.SCRIPT_SHA256 = "loaded"

        _, payload = self.run_main(FakeClaude({"нужный": True, "лишний": False}))

        self.assertEqual("loaded", payload["meta"]["script_sha256"])

    def test_saved_metadata_has_no_local_absolute_paths(self) -> None:
        fake = FakeClaude({"нужный": True, "лишний": False})

        _, payload = self.run_main(fake)

        candidate = payload["meta"]["candidate"]
        self.assertNotIn("path", candidate)
        self.assertEqual(f"{self.repo.name}@{candidate['commit']}", candidate["source"])
        self.assertNotIn(str(self.temp), json.dumps(payload["meta"]["candidate"]))
        self.assertNotIn(str(self.temp), json.dumps(payload["meta"]["neighbor"]))

    def test_unnamespaced_skills_are_collected_in_meta(self) -> None:
        _, payload = self.run_main(FakeClaude({"нужный": True, "лишний": False}))

        self.assertEqual(
            ["dataviz"], payload["meta"]["isolation"]["unnamespaced_skills"]
        )

    def test_plugins_are_unpacked_under_the_workdir_base(self) -> None:
        fake = FakeClaude({"нужный": True, "лишний": False})

        self.run_main(fake)

        runs = [call[0] for call in fake.calls if call[0][:2] == ["claude", "-p"]]
        plugin_dirs = {
            Path(command[i + 1])
            for command in runs
            for i, arg in enumerate(command)
            if arg == "--plugin-dir"
        }
        self.assertEqual(2, len(plugin_dirs))
        self.assertTrue(all(d.is_relative_to(self.base) for d in plugin_dirs))

    def test_runs_in_fresh_neutral_directories_with_clean_env(self) -> None:
        fake = FakeClaude({"нужный": True, "лишний": False})

        self.run_main(fake)

        runs = [call for call in fake.calls if call[0][:2] == ["claude", "-p"]]
        directories = {cwd for _, cwd, _ in runs}
        self.assertEqual(4, len(runs))  # 1 обычный + 3 пограничных
        self.assertEqual(4, len(directories))
        self.assertTrue(all(cwd.parent == self.base for cwd in directories))
        self.assertTrue(all("CLAUDECODE" not in env for _, _, env in runs))
        self.assertEqual([], list(self.base.iterdir()))

    def write_full_set(self) -> FakeClaude:
        queries = []
        triggers: dict[str, bool] = {}
        for kind, should in (("p", True), ("n", False)):
            for index in range(25):
                text = f"{kind}{index} запрос"
                triggers[text] = should
                queries.append(
                    {
                        "id": f"{kind}{index:02d}",
                        "query": text,
                        "should_trigger": should,
                        "reason": "r",
                        "borderline": False,
                        "group": "g",
                    }
                )
        self.eval_set.write_text(json.dumps({"queries": queries}), encoding="utf-8")
        return FakeClaude(triggers)

    def test_limited_run_fails_gate_as_partial(self) -> None:
        fake = self.write_full_set()

        code, payload = self.run_main(
            fake, "--limit", "25", "--min-positive", "23", "--max-negative", "1"
        )

        self.assertEqual(1, code)
        summary = payload["summary"]
        self.assertEqual({"triggered": 25, "total": 25}, summary["positive"])
        self.assertEqual({"triggered": 0, "total": 0}, summary["negative"])
        self.assertIs(False, summary["gate_passed"])
        self.assertTrue(any("partial run" in f for f in summary["gate_failures"]))

    def test_empty_filters_still_count_as_partial(self) -> None:
        for extra in (["--limit", "0"], ["--ids", ""]):
            with self.subTest(extra=extra):
                fake = self.write_full_set()

                code, payload = self.run_main(
                    fake, *extra, "--min-positive", "0", "--max-negative", "0"
                )

                self.assertEqual(1, code)
                failures = payload["summary"]["gate_failures"]
                self.assertTrue(any("partial run" in f for f in failures))
                # Пустой фильтр выбирает ноль запросов, а не весь набор.
                runs = [c for c in fake.calls if c[0][:2] == ["claude", "-p"]]
                self.assertEqual([], runs)

    def test_full_run_of_the_same_set_passes(self) -> None:
        fake = self.write_full_set()

        code, payload = self.run_main(
            fake, "--min-positive", "23", "--max-negative", "1"
        )

        self.assertEqual(0, code)
        self.assertIs(True, payload["summary"]["gate_passed"])

    def test_gate_failure_gives_exit_code_one(self) -> None:
        fake = FakeClaude({"нужный": False, "лишний": False})

        code, payload = self.run_main(fake)

        self.assertEqual(1, code)
        self.assertIs(False, payload["summary"]["gate_passed"])

    def test_failed_run_is_retried_and_recorded(self) -> None:
        fake = FakeClaude({"нужный": True, "лишний": False}, failures={"нужный": 1})

        code, payload = self.run_main(fake)

        self.assertEqual(0, code)
        self.assertEqual(1, payload["summary"]["failed_attempts"])

    def test_query_without_successful_run_fails_gate(self) -> None:
        fake = FakeClaude({"нужный": True, "лишний": False}, failures={"нужный": 3})

        code, payload = self.run_main(fake)

        self.assertEqual(1, code)
        self.assertEqual(["p1"], payload["summary"]["incomplete"])

    def test_launch_error_is_a_failed_attempt_not_a_crash(self) -> None:
        fake = FakeClaude({"нужный": True, "лишний": False})

        def runner(
            command: Sequence[str], cwd: Path, env: Mapping[str, str], timeout: float
        ) -> mt.Completed:
            if list(command[:3]) == ["claude", "-p", "нужный"]:
                raise FileNotFoundError(2, "No such file or directory", "claude")
            return fake(command, cwd, env, timeout)

        code, payload = self.run_main(runner)

        self.assertEqual(1, code)
        self.assertEqual(["p1"], payload["summary"]["incomplete"])
        errors = [a["error"] for a in payload["results"][0]["attempts"][0]]
        self.assertEqual(3, len(errors))
        self.assertTrue(all("FileNotFoundError" in str(e) for e in errors))
        self.assertIs(True, payload["results"][1]["complete"])

    def test_version_launch_error_does_not_stop_the_run(self) -> None:
        fake = FakeClaude({"нужный": True, "лишний": False})

        def runner(
            command: Sequence[str], cwd: Path, env: Mapping[str, str], timeout: float
        ) -> mt.Completed:
            if list(command) == ["claude", "--version"]:
                raise PermissionError(13, "Permission denied", "claude")
            return fake(command, cwd, env, timeout)

        code, payload = self.run_main(runner)

        self.assertEqual(0, code)
        self.assertIn("PermissionError", payload["meta"]["claude_version"])

    def test_failed_or_timed_out_version_records_the_error(self) -> None:
        cases = {
            "exit": (mt.Completed(1, "", "permission denied"), "permission denied"),
            "timeout": (mt.Completed(None, "partial", ""), "timeout"),
        }
        for name, (version, expected) in cases.items():
            with self.subTest(name):
                fake = FakeClaude({"нужный": True, "лишний": False})

                def runner(
                    command: Sequence[str],
                    cwd: Path,
                    env: Mapping[str, str],
                    timeout: float,
                    version: mt.Completed = version,
                    fake: FakeClaude = fake,
                ) -> mt.Completed:
                    if list(command) == ["claude", "--version"]:
                        return version
                    return fake(command, cwd, env, timeout)

                _, payload = self.run_main(runner)

                recorded = payload["meta"]["claude_version"]
                self.assertIn(expected, recorded)
                self.assertNotEqual("partial", recorded)
                self.assertTrue(recorded.startswith("неизвестна"), recorded)

    def test_leftover_files_are_recorded_and_kept(self) -> None:
        fake = FakeClaude({"нужный": True, "лишний": False}, leftover="notes.md")

        _, payload = self.run_main(fake, "--ids", "p1")

        attempt = payload["results"][0]["attempts"][0][0]
        self.assertEqual(["notes.md"], attempt["leftovers"])
        self.assertTrue(Path(attempt["workdir_kept"]).is_dir())
        self.assertEqual([attempt["workdir_kept"]], payload["summary"]["leftover_dirs"])

    def test_raw_output_is_saved_per_attempt_when_asked(self) -> None:
        fake = FakeClaude({"нужный": True, "лишний": False}, failures={"нужный": 1})
        raw = self.temp / "raw"

        _, payload = self.run_main(fake, "--ids", "p1", "--raw-dir", str(raw))

        attempts = payload["results"][0]["attempts"][0]
        self.assertEqual(2, len(attempts))
        names = [attempt["raw"] for attempt in attempts]
        self.assertEqual(2, len(set(names)))
        self.assertTrue(all(name.startswith("p1-") for name in names))
        saved = (raw / names[1]).read_text(encoding="utf-8")
        self.assertIn('"subtype": "init"', saved)

    def test_candidate_without_frontmatter_exits_two(self) -> None:
        skill_md = self.repo / "plugins" / CANDIDATE / "skills" / CANDIDATE / "SKILL.md"
        skill_md.write_text("# Body only\n", encoding="utf-8")
        git(
            self.repo,
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@e",
            "commit",
            "-qam",
            "x",
        )
        fake = FakeClaude({"нужный": True, "лишний": False})

        with contextlib.redirect_stderr(io.StringIO()):
            code = self.main(fake)

        self.assertEqual(2, code)
        self.assertEqual([], [c for c in fake.calls if c[0][:2] == ["claude", "-p"]])

    def test_empty_neighbor_commit_with_neighbor_dir_is_rejected(self) -> None:
        fake = FakeClaude({"нужный": True, "лишний": False})
        argv = ["--candidate", "HEAD", "--neighbor-dir", str(self.neighbor)]
        argv += ["--neighbor-commit", "", "--output", str(self.output)]

        with (
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit) as raised,
        ):
            mt.main(argv, runner=fake, neutral_check=no_check)

        self.assertEqual(2, raised.exception.code)
        self.assertEqual([], fake.calls)

    def test_neighbor_commit_with_neighbor_dir_is_rejected(self) -> None:
        fake = FakeClaude({"нужный": True, "лишний": False})
        argv = [
            "--candidate",
            "HEAD",
            "--neighbor-dir",
            str(self.neighbor),
            "--neighbor-commit",
            "HEAD",
            "--output",
            str(self.output),
        ]

        with (
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit) as raised,
        ):
            mt.main(argv, runner=fake, neutral_check=no_check)

        self.assertEqual(2, raised.exception.code)
        self.assertEqual([], fake.calls)

    def test_source_names_the_repository_not_the_worktree(self) -> None:
        worktree = self.temp / "wt-s6"
        git(self.repo, "worktree", "add", "-q", str(worktree))

        _, payload = self.run_main(
            FakeClaude({"нужный": True, "лишний": False}), "--repo", str(worktree)
        )

        candidate = payload["meta"]["candidate"]
        self.assertEqual(f"{self.repo.name}@{candidate['commit']}", candidate["source"])

    def test_resume_option_is_gone(self) -> None:
        # Склейка прогонов дала три ошибки; полный прогон идёт около 10 минут.
        fake = FakeClaude({"нужный": True, "лишний": False})

        with (
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit) as raised,
        ):
            self.main(fake, "--resume", str(self.output))

        self.assertEqual(2, raised.exception.code)
        self.assertEqual([], fake.calls)

    def test_raw_output_is_not_saved_by_default(self) -> None:
        fake = FakeClaude({"нужный": True, "лишний": False})

        _, payload = self.run_main(fake, "--ids", "p1")

        self.assertIsNone(payload["results"][0]["attempts"][0][0]["raw"])


if __name__ == "__main__":
    unittest.main()
