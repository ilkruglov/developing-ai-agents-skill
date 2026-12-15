from __future__ import annotations

import inspect
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Временные файлы тестов — в .tmp/ проекта, как в tests/repository_fixture.py.
TEMP_ROOT = ROOT / ".tmp" / "tests"
sys.path.insert(0, str(ROOT / "scripts"))

import cli_isolation as ci
import measure_triggering

FUNCTIONS = (
    "NotNeutralError",
    "Completed",
    "run_subprocess",
    "_decode",
    "isolated_env",
    "check_neutral",
    "_events",
    "_result_reason",
    "_git",
)
CONSTANTS = (
    "DEFAULT_WORKDIR_BASE",
    "CONTEXT_MARKERS",
    "ISOLATION_FLAGS",
    "SESSION_ENV_PREFIXES",
    "KEEP_ENV",
    "BEHAVIOR_ENV",
)


def comparable(value: object) -> object:
    """Скомпилированное выражение сравнивается по тексту шаблона."""
    return value.pattern if isinstance(value, re.Pattern) else value


def temp_root() -> Path:
    TEMP_ROOT.mkdir(parents=True, exist_ok=True)
    return TEMP_ROOT


class SameAsTriggeringTests(unittest.TestCase):
    def test_copy_matches_measure_triggering(self) -> None:
        names = (*FUNCTIONS, *CONSTANTS)
        if not all(hasattr(measure_triggering, name) for name in names):
            # В репозитории designing-ai-infra замер срабатывания другой и
            # этих функций не содержит: сверять не с чем.
            self.skipTest("measure_triggering без общих функций")
        for name in FUNCTIONS:
            with self.subTest(name=name):
                self.assertEqual(
                    inspect.getsource(getattr(measure_triggering, name)),
                    inspect.getsource(getattr(ci, name)),
                )
        for name in CONSTANTS:
            with self.subTest(name=name):
                self.assertEqual(
                    comparable(getattr(measure_triggering, name)),
                    comparable(getattr(ci, name)),
                )


class EnvTests(unittest.TestCase):
    def test_parent_session_is_dropped_and_network_kept(self) -> None:
        environ = {
            "CLAUDECODE": "1",
            "CLAUDE_EFFORT": "xhigh",
            "CLAUDE_CODE_SESSION_ID": "s",
            "CODEX_COMPANION_SESSION_ID": "c",
            "SLASH_COMMAND_TOOL_CHAR_BUDGET": "100",
            "HTTPS_PROXY": "http://proxy",
            "PATH": "/bin",
        }

        self.assertEqual(
            {"HTTPS_PROXY": "http://proxy", "PATH": "/bin"}, ci.isolated_env(environ)
        )

    def test_auth_provider_and_config_dir_are_kept(self) -> None:
        kept = {
            "CLAUDE_CODE_OAUTH_TOKEN": "t",
            "CLAUDE_CODE_USE_BEDROCK": "1",
            "CLAUDE_CODE_SKIP_VERTEX_AUTH": "1",
            "CLAUDE_CODE_CLIENT_CERT": "c",
            "CLAUDE_CONFIG_DIR": "/cfg",
        }

        self.assertEqual(kept, ci.isolated_env(kept))

    def test_keep_patterns_match_whole_names(self) -> None:
        environ = {"CLAUDE_CONFIG_DIR_X": "1", "CLAUDE_CODE_SKIP_PROMPT_HISTORY": "1"}

        self.assertEqual({}, ci.isolated_env(environ))


class NeutralTests(unittest.TestCase):
    def test_empty_directory_is_neutral(self) -> None:
        with tempfile.TemporaryDirectory(dir=temp_root()) as raw:
            base = Path(raw) / "a" / "b"
            base.mkdir(parents=True)

            ci.check_neutral(base, stop=Path(raw))

    def test_project_markers_in_ancestors_are_not_neutral(self) -> None:
        for marker in ci.CONTEXT_MARKERS:
            with (
                self.subTest(marker=marker),
                tempfile.TemporaryDirectory(dir=temp_root()) as raw,
            ):
                (Path(raw) / marker).mkdir()
                base = Path(raw) / "work"
                base.mkdir()

                with self.assertRaises(ci.NotNeutralError):
                    ci.check_neutral(base, stop=Path(raw))


class ProcessTests(unittest.TestCase):
    def test_timeout_keeps_decoded_partial_output(self) -> None:
        script = "import time; print('partial', flush=True); time.sleep(30)"

        completed = ci.run_subprocess(
            [sys.executable, "-c", script], Path.cwd(), {}, timeout=2
        )

        self.assertIsNone(completed.returncode)
        self.assertEqual("partial\n", completed.stdout)


class ParsingTests(unittest.TestCase):
    def test_lines_that_are_not_json_objects_are_skipped(self) -> None:
        stdout = '{"type": "a"}\nшум\n[1, 2]\n{"type": "b"}\n'

        self.assertEqual([{"type": "a"}, {"type": "b"}], ci._events(stdout))

    def test_result_reason_joins_text_and_errors(self) -> None:
        result = {"result": "boom", "errors": ["first", "second"]}

        self.assertEqual("boom; first; second", ci._result_reason(result))
        self.assertEqual("", ci._result_reason(None))
        self.assertEqual("", ci._result_reason(json.loads('{"type": "result"}')))


if __name__ == "__main__":
    unittest.main()
