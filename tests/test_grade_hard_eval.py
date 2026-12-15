from __future__ import annotations

import contextlib
import copy
import hashlib
import io
import itertools
import json
import re
import shutil
import sys
import unittest
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import grade_hard_eval as gh
import hard_eval_summary as hs
import measure_triggering as mt
import run_hard_eval as rh
from test_hard_eval_summary import make_set, make_task
from test_run_hard_eval import (
    FakeCli,
    claude_init,
    claude_result,
    make_repo,
    no_check,
    stream,
    temp_dir,
)

CRITERION = re.compile(r"^- (\S+) — (да или нет|число)", re.MULTILINE)
ANSWER_BLOCK = re.compile(r"<<<ОТВЕТ ([A-D])\n(.*?)\nОТВЕТ \1>>>", re.DOTALL)


def verdicts_for(prompt: str) -> dict[str, Any]:
    return {
        criterion: {"value": 12.0} if kind == "число" else True
        for criterion, kind in CRITERION.findall(prompt)
    }


class FakeGrader:
    """Подставной оценщик: отвечает как claude -p, не обращаясь к API."""

    def __init__(self, plan: Mapping[str, Sequence[str]] | None = None) -> None:
        self.plan = {key: list(value) for key, value in (plan or {}).items()}
        self.calls: list[tuple[list[str], str | None, str]] = []

    def __call__(
        self,
        command: Sequence[str],
        cwd: Path,
        env: Mapping[str, str],
        timeout: float,
        input_text: str | None = None,
    ) -> mt.Completed:
        command = list(command)
        if command[1:] == ["--version"]:
            return mt.Completed(0, "claude 9.9.9\n", "")
        assert input_text is not None
        match = re.search(r"Запрос (h\d\d)", input_text)
        assert match, input_text[:200]
        task_id = match.group(1)
        self.calls.append((command, input_text, task_id))
        steps = self.plan.get(task_id)
        behaviour = steps.pop(0) if steps else "ok"
        verdicts = verdicts_for(input_text)
        answers = {label: dict(verdicts) for label in hs.LABELS}
        if behaviour == "missing":
            answers["D"].pop(next(iter(verdicts)))
        payload = {"answers": answers, "notes": dict.fromkeys(hs.LABELS, "суть")}
        text = json.dumps(payload, ensure_ascii=False)
        if behaviour == "fenced":
            text = f"Оценка:\n```json\n{text}\n```"
        if behaviour == "bad":
            text = "Не могу оценить без файлов. " * 30
        if behaviour == "limit":
            result = claude_result(
                "You've hit your weekly limit · resets Dec 20", error=True
            )
            return mt.Completed(1, stream(claude_init(), result), "")
        if behaviour == "timeout":
            return mt.Completed(None, stream(claude_init()), "")
        init = (
            claude_init(skills=["designing-ai-infra"])
            if behaviour == "leak"
            else claude_init()
        )
        return mt.Completed(0, stream(init, claude_result(text)), "")


class MappingTests(unittest.TestCase):
    def test_layout_is_the_permutation_picked_by_sha256_of_id(self) -> None:
        permutations = list(itertools.permutations(hs.COMBOS))
        for task_id in ("h01", "h07", "h12"):
            with self.subTest(task_id=task_id):
                digest = hashlib.sha256(task_id.encode()).digest()
                order = permutations[int.from_bytes(digest, "big") % 24]

                layout = gh.label_mapping(task_id)

                self.assertEqual(
                    list(order),
                    [(layout[l]["model"], layout[l]["variant"]) for l in hs.LABELS],
                )

    def test_mapping_is_valid_and_not_constant(self) -> None:
        data = make_set()

        mapping = gh.build_mapping(data)

        self.assertEqual(mapping, gh.build_mapping(data))
        self.assertEqual([], hs.check_mapping(data, mapping))
        self.assertGreater(len({json.dumps(layout) for layout in mapping.values()}), 1)


class PromptTests(unittest.TestCase):
    def setUp(self) -> None:
        self.task = make_task("h01", 0)
        self.task["expectations"][2]["golden"]["value"] = 4321.5
        self.answers = {label: f"Текст ответа {label}." for label in hs.LABELS}

    def test_prompt_holds_task_criteria_goldens_and_four_answers(self) -> None:
        prompt = gh.grader_prompt(self.task, self.answers)

        self.assertIn(self.task["prompt"], prompt)
        for item in self.task["expectations"]:
            self.assertIn(item["text"], prompt)
        self.assertIn("Эталон дефекта: Дубль события в строке 2.", prompt)
        self.assertIn("число в единице «GPU»", prompt)
        self.assertEqual(
            [(label, f"Текст ответа {label}.") for label in hs.LABELS],
            ANSWER_BLOCK.findall(prompt),
        )
        self.assertIn("явно и по", prompt)
        self.assertIn("Длина ответа", prompt)
        self.assertIn("null", prompt)

    def test_prompt_hides_models_variants_and_number_golden(self) -> None:
        prompt = gh.grader_prompt(self.task, self.answers)

        for hidden in (*hs.MODELS, "Opus", "Astra", "with", "without", "скилл", "4321"):
            self.assertNotIn(hidden, prompt)

    def test_grader_runs_without_tools_and_reads_prompt_from_stdin(self) -> None:
        command = gh.grader_command()

        self.assertEqual(["claude", "-p", "--model", "claude-opus-5-5"], command[:4])
        self.assertEqual("", command[command.index("--setting-sources") + 1])
        self.assertIn("--strict-mcp-config", command)
        self.assertIn("--no-session-persistence", command)
        self.assertEqual("", command[command.index("--tools") + 1])
        self.assertEqual(1, command.count("--tools"))
        self.assertNotIn("--allowedTools", command)


class ParseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.task = make_task("h01", 0)
        verdicts: dict[str, Any] = {
            "c1": True,
            "c2": False,
            "c3": {"value": 12},
            "c4": True,
        }
        self.payload = {
            "answers": {label: dict(verdicts) for label in hs.LABELS},
            "notes": {"A": "суть"},
        }

    def test_plain_and_fenced_json(self) -> None:
        text = json.dumps(self.payload)
        for raw in (text, f"Вот оценка:\n```json\n{text}\n```\n"):
            with self.subTest(raw=raw[:20]):
                answers, notes, errors = gh.parse_grading(raw, self.task)

                self.assertEqual([], errors)
                self.assertEqual(self.payload["answers"], answers)
                self.assertEqual({"A": "суть"}, notes)

    def test_grader_number_verdict_is_dropped(self) -> None:
        payload = copy.deepcopy(self.payload)
        payload["answers"]["B"]["c3"] = {"value": 11.0, "passed": True}

        answers, _, errors = gh.parse_grading(json.dumps(payload), self.task)

        self.assertEqual([], errors)
        assert answers is not None
        self.assertEqual({"value": 11.0}, answers["B"]["c3"])

    def test_incomplete_or_garbled_answer_is_rejected(self) -> None:
        missing = copy.deepcopy(self.payload)
        del missing["answers"]["C"]["c2"]
        for raw in (json.dumps(missing), "нет JSON", "{не json}"):
            with self.subTest(raw=raw[:20]):
                answers, _, errors = gh.parse_grading(raw, self.task)

                self.assertIsNone(answers)
                self.assertTrue(errors)


class GradeRunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = temp_dir()
        self.addCleanup(shutil.rmtree, self.temp)
        self.repo, self.set_path = make_repo(self.temp)
        self.base = self.temp / "base"
        self.base.mkdir()
        self.out = self.temp / "out"
        auth = self.temp / "auth.json"
        auth.write_text("{}", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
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
                    str(auth),
                ],
                runner=FakeCli(self.out),
                neutral_check=no_check,
            )
        self.assertEqual(0, code)

    def grade(self, fake: FakeGrader, *extra: str) -> tuple[int, str]:
        stderr = io.StringIO()
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(stderr),
        ):
            code = gh.main(
                [
                    "--set",
                    str(self.set_path),
                    "--runs",
                    str(self.out / "runs.json"),
                    "--workdir-base",
                    str(self.base),
                    *extra,
                ],
                runner=fake,
                neutral_check=no_check,
            )
        return code, stderr.getvalue()

    def grading(self) -> dict[str, Any]:
        return json.loads((self.out / "grading-raw.json").read_text(encoding="utf-8"))

    def test_pipeline_from_runs_to_summary(self) -> None:
        fake = FakeGrader()

        code, errors = self.grade(fake)

        self.assertEqual(0, code, errors)
        self.assertEqual(12, len(fake.calls))
        data = make_set()
        mapping = json.loads((self.out / "mapping.json").read_text(encoding="utf-8"))
        self.assertEqual(gh.build_mapping(data), mapping)
        self.assertEqual([], hs.check_grading(data, self.grading()))
        with contextlib.redirect_stdout(io.StringIO()):
            summary_code = hs.main(
                [
                    "summarize",
                    "--set",
                    str(self.set_path),
                    "--mapping",
                    str(self.out / "mapping.json"),
                    "--grading",
                    str(self.out / "grading-raw.json"),
                    "--runs",
                    str(self.out / "runs.json"),
                    "--out",
                    str(self.out / "benchmark.json"),
                ]
            )
        self.assertEqual(0, summary_code)
        summary = json.loads((self.out / "benchmark.json").read_text(encoding="utf-8"))
        self.assertEqual([1.0] * 4, [c["share"] for c in summary["by_configuration"]])

    def test_each_label_gets_the_answer_of_its_configuration(self) -> None:
        fake = FakeGrader()

        self.grade(fake)

        mapping = gh.build_mapping(make_set())
        for command, prompt, task_id in fake.calls:
            assert prompt is not None
            self.assertNotIn(prompt, command)
            blocks = dict(ANSWER_BLOCK.findall(prompt))
            for label, config in mapping[task_id].items():
                self.assertTrue(
                    blocks[label].startswith(
                        f"Ответ {task_id} {config['model']} {config['variant']}."
                    ),
                    (task_id, label),
                )
        prompt_file = self.out / "grading" / "h01.prompt.md"
        self.assertTrue(prompt_file.is_file())

    def test_unreadable_grade_gets_one_retry(self) -> None:
        fake = FakeGrader(
            {"h01": ["bad"], "h02": ["missing", "fenced"], "h03": ["bad", "bad"]}
        )

        code, errors = self.grade(fake)

        self.assertEqual(1, code)
        self.assertIn("h03", errors)
        tasks = {entry["id"]: entry for entry in self.grading()["tasks"]}
        self.assertEqual(2, tasks["h01"]["attempt"])
        self.assertEqual(2, tasks["h02"]["attempt"])
        self.assertNotIn("h03", tasks)
        # h01, h02 и h03 — по два вызова, остальные девять — по одному.
        self.assertEqual(15, len(fake.calls))

    def test_limit_stops_grading_and_keeps_finished_tasks(self) -> None:
        fake = FakeGrader({"h02": ["limit"]})

        code, errors = self.grade(fake, "--workers", "1")

        self.assertEqual(3, code)
        self.assertIn("лимит", errors)
        self.assertEqual(["h01"], [entry["id"] for entry in self.grading()["tasks"]])
        self.assertEqual(["h01", "h02"], [task_id for _, _, task_id in fake.calls])

    def test_grader_isolation_failure_is_not_retried(self) -> None:
        fake = FakeGrader({"h04": ["leak"]})

        code, errors = self.grade(fake)

        self.assertEqual(1, code)
        self.assertIn("h04", errors)
        self.assertEqual(1, sum(1 for _, _, task_id in fake.calls if task_id == "h04"))

    def test_rerun_grades_only_missing_or_changed_tasks(self) -> None:
        self.grade(FakeGrader({"h03": ["bad", "bad"]}))
        runs = json.loads((self.out / "runs.json").read_text(encoding="utf-8"))
        changed = next(r for r in runs["runs"] if r["id"] == "h05")
        (self.out / changed["answer_path"]).write_text(
            "Новый ответ.\n", encoding="utf-8"
        )
        again = FakeGrader()

        code, errors = self.grade(again)

        self.assertEqual(0, code, errors)
        self.assertEqual(
            ["h03", "h05"], sorted(task_id for _, _, task_id in again.calls)
        )
        forced = FakeGrader()
        self.grade(forced, "--only", "h01")
        self.assertEqual(["h01"], [task_id for _, _, task_id in forced.calls])

    def test_task_without_complete_answers_is_not_graded(self) -> None:
        runs = json.loads((self.out / "runs.json").read_text(encoding="utf-8"))
        record = next(r for r in runs["runs"] if r["id"] == "h06")
        (self.out / record["answer_path"]).unlink()
        fake = FakeGrader()

        code, errors = self.grade(fake)

        self.assertEqual(1, code)
        self.assertIn("h06", errors)
        self.assertNotIn("h06", [task_id for _, _, task_id in fake.calls])


if __name__ == "__main__":
    unittest.main()
