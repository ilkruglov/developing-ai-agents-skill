from __future__ import annotations

import contextlib
import copy
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
# Временные файлы тестов — в .tmp/ проекта, как в tests/repository_fixture.py.
TEMP_ROOT = ROOT / ".tmp" / "tests"
sys.path.insert(0, str(ROOT / "scripts"))

import eval_stats
import hard_eval_summary as hs

SKILL = "developing-ai-agents"
TRAPS = ("hidden-fact", "contradiction", "multi-defect", "false-premise")
CRITERIA = ("c1", "c2", "c3", "c4")
GOLDEN = 12
OPUS, ASTRA = hs.MODELS
COMBOS = [(model, variant) for model in hs.MODELS for variant in hs.VARIANTS]
ANSWER = "ответ\n"
ANSWER_SHA = hashlib.sha256(ANSWER.encode("utf-8")).hexdigest()

Outcome = Callable[[str, str, str, str], bool]


def temp_dir() -> Path:
    TEMP_ROOT.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(dir=TEMP_ROOT))


def task_ids(count: int = 12) -> list[str]:
    return [f"h{index:02d}" for index in range(1, count + 1)]


def make_task(task_id: str, index: int) -> dict[str, Any]:
    return {
        "id": task_id,
        "name": f"task-{task_id}",
        "prompt": f"Запрос {task_id}. Приложен файл. Ответ — до 300 слов.",
        # Имя приложения после снятия префикса hard-hNN- одно во всех задачах:
        # совпадение имён между задачами допустимо.
        "files": [f"evals/fixtures/hard-{task_id}-data.txt"],
        "trap": {
            "type": TRAPS[index % len(TRAPS)],
            "where": f"hard-{task_id}-data.txt, строка 2",
            "obvious_wrong_answer": "Поправить промпт.",
        },
        "difficulty_reason": "Факт спрятан в данных.",
        "sources": ["references/source-book/chapter7.md:3"],
        "expectations": [
            {"id": "c1", "kind": "judge", "text": "Отделяет факт от гипотезы."},
            {
                "id": "c2",
                "kind": "defect",
                "text": "Назван дефект в строке 2.",
                "golden": {"defect": "Дубль события в строке 2."},
            },
            {
                "id": "c3",
                "kind": "number",
                "text": "Итоговое число GPU.",
                "golden": {
                    "value": GOLDEN,
                    "unit": "GPU",
                    "rel_tolerance": 0.01,
                    "derivation": "python3 .tmp/golden.py",
                },
            },
            {"id": "c4", "kind": "judge", "text": "Предложен регрессионный тест."},
        ],
    }


def make_set(count: int = 12) -> dict[str, Any]:
    return {
        "skill_name": SKILL,
        "suite": "benchmark-hard-v1",
        "evals": [make_task(tid, index) for index, tid in enumerate(task_ids(count))],
    }


DOMAINS = ("evals", "memory", "tools", "safety", "voice", "multi-agent")


def make_domain_set(count: int = 24) -> dict[str, Any]:
    """Доменный набор: domains наверху, domain вместо trap, приложения domain-hNN-."""
    tasks = []
    for index, task_id in enumerate(task_ids(count)):
        task = make_task(task_id, index)
        del task["trap"]
        task["domain"] = DOMAINS[index % len(DOMAINS)]
        task["files"] = [f"evals/fixtures/domain-{task_id}-data.txt"]
        tasks.append(task)
    return {
        "skill_name": SKILL,
        "suite": "benchmark-domain-draft",
        "domains": [{"id": d, "name": f"Домен {d}"} for d in DOMAINS],
        "evals": tasks,
    }


def make_plugin(root: Path, data: dict[str, Any]) -> Path:
    plugin = root / "plugin"
    fixtures = plugin / "evals" / "fixtures"
    fixtures.mkdir(parents=True)
    for task in data["evals"]:
        for name in task["files"]:
            path = plugin / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("строка 1\nстрока 2\n", encoding="utf-8")
    book = plugin / "skills" / SKILL / "references" / "source-book"
    book.mkdir(parents=True)
    (plugin / "skills" / SKILL / "SKILL.md").write_text("---\n---\n", encoding="utf-8")
    (book / "chapter7.md").write_text("а\nб\nв\nг\nд\n", encoding="utf-8")
    return plugin


def all_pass(task_id: str, model: str, variant: str, criterion: str) -> bool:
    return True


def make_grading(
    mapping: dict[str, dict[str, dict[str, str]]], outcome: Outcome = all_pass
) -> dict[str, Any]:
    tasks = []
    for task_id, labels in mapping.items():
        answers: dict[str, dict[str, Any]] = {}
        for label, config in labels.items():
            verdicts: dict[str, Any] = {}
            for criterion in CRITERIA:
                passed = outcome(task_id, config["model"], config["variant"], criterion)
                if criterion == "c3":
                    verdicts[criterion] = {"value": float(GOLDEN) if passed else 20.0}
                else:
                    verdicts[criterion] = passed
            answers[label] = verdicts
        tasks.append(
            {
                "id": task_id,
                "answers": answers,
                "answer_sha256": dict.fromkeys(hs.LABELS, ANSWER_SHA),
                "mapping": copy.deepcopy(labels),
            }
        )
    return {"grader_model": "claude-opus-5-5", "skill": SKILL, "tasks": tasks}


def run_record(task_id: str, model: str, variant: str, **extra: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "id": task_id,
        "model": model,
        "variant": variant,
        "skill_commit": "c593b55223d05630a6329ae27296ff2e4eb26383",
        "date": "2026-12-15T10:00:00+00:00",
        "status": "ok",
        "answer_path": f"answers/{task_id}-{model}-{variant}.md",
        "answer_sha256": ANSWER_SHA,
        "isolation_ok": True,
        "isolation_problems": [],
        "network_calls": 0,
    }
    record.update(extra)
    return record


def make_runs(ids: list[str]) -> dict[str, Any]:
    return {
        "runs": [
            run_record(task_id, model, variant)
            for task_id in ids
            for model, variant in COMBOS
        ]
    }


class Inputs:
    """Полный комплект входов summarize в отдельном каталоге.

    Каталог — сразу и каталог плагина (приложения в evals/fixtures/), и
    каталог прогона (ответы в answers/). Отпечаток набора пишется в runs и
    grading при записи, если тест не задал свой.
    """

    def __init__(
        self,
        root: Path,
        outcome: Outcome = all_pass,
        set_data: dict[str, Any] | None = None,
    ) -> None:
        self.root = root
        self.set_data = set_data or make_set()
        ids = [task["id"] for task in self.set_data["evals"]]
        self.mapping = hs.build_mapping(self.set_data)
        self.grading = make_grading(self.mapping, outcome)
        self.runs = make_runs(ids)
        self.out = root / "benchmark.json"

    def write(self) -> None:
        for task in self.set_data["evals"]:
            for path in task["files"]:
                fixture = self.root / path
                fixture.parent.mkdir(parents=True, exist_ok=True)
                fixture.write_text("строка 1\nстрока 2\n", encoding="utf-8")
        set_path = self.root / "set.json"
        set_path.write_text(
            json.dumps(self.set_data, ensure_ascii=False), encoding="utf-8"
        )
        fingerprint = hs.set_fingerprint(set_path, self.set_data, self.root)
        self.runs.setdefault("set_fingerprint", fingerprint)
        self.grading.setdefault("set_fingerprint", fingerprint)
        for name, data in (
            ("set.json", self.set_data),
            ("mapping.json", self.mapping),
            ("grading-raw.json", self.grading),
            ("runs.json", self.runs),
        ):
            (self.root / name).write_text(
                json.dumps(data, ensure_ascii=False), encoding="utf-8"
            )
        for record in self.runs["runs"]:
            if record.get("answer_path"):
                answer = self.root / record["answer_path"]
                answer.parent.mkdir(parents=True, exist_ok=True)
                answer.write_text(ANSWER, encoding="utf-8")

    def arguments(self, out: Path | None = None) -> list[str]:
        return [
            "summarize",
            "--set",
            str(self.root / "set.json"),
            "--mapping",
            str(self.root / "mapping.json"),
            "--grading",
            str(self.root / "grading-raw.json"),
            "--runs",
            str(self.root / "runs.json"),
            "--out",
            str(out or self.out),
            "--plugin-dir",
            str(self.root),
        ]

    def summarize(self, out: Path | None = None) -> tuple[int, str]:
        self.write()
        return self.main(out)

    def main(self, out: Path | None = None) -> tuple[int, str]:
        """Запустить summarize на уже записанных файлах."""
        stderr = io.StringIO()
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(stderr),
        ):
            code = hs.main(self.arguments(out))
        return code, stderr.getvalue()

    def result(self) -> dict[str, Any]:
        code, errors = self.summarize()
        if code != 0:
            raise AssertionError(errors)
        return json.loads(self.out.read_text(encoding="utf-8"))


class TempCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = temp_dir()
        self.addCleanup(shutil.rmtree, self.temp)


class CheckSetTests(TempCase):
    def errors(self, data: dict[str, Any], plugin: Path | None = None) -> list[str]:
        return hs.check_set(data, plugin if plugin else make_plugin(self.temp, data))

    def assert_rule(
        self, mutate: Callable[[dict[str, Any]], None], expected: str
    ) -> None:
        data = make_set()
        plugin = make_plugin(Path(tempfile.mkdtemp(dir=self.temp)), data)
        mutate(data)
        errors = hs.check_set(data, plugin)
        self.assertTrue(
            any(expected in error for error in errors),
            f"нет ошибки «{expected}» среди {errors}",
        )

    def test_valid_set_has_no_errors(self) -> None:
        self.assertEqual([], self.errors(make_set()))

    def test_suite_must_be_hard_v1(self) -> None:
        self.assert_rule(lambda d: d.update(suite="benchmark-v4"), "suite")

    def test_task_count_is_a_multiple_of_four_from_4_to_24(self) -> None:
        for count, valid in (
            (3, False),
            (4, True),
            (11, False),
            (24, True),
            (28, False),
        ):
            with self.subTest(count=count):
                data = make_set(count)
                plugin = make_plugin(Path(tempfile.mkdtemp(dir=self.temp)), data)

                errors = hs.check_set(data, plugin)

                if valid:
                    self.assertEqual([], errors)
                else:
                    self.assertTrue(any("кратно 4" in e for e in errors), errors)

    def test_ids_go_in_order(self) -> None:
        def mutate(data: dict[str, Any]) -> None:
            first, second = data["evals"][0], data["evals"][1]
            first["id"], second["id"] = second["id"], first["id"]

        self.assert_rule(mutate, "нужен h01")

    def test_domain_set_is_valid(self) -> None:
        for count in (24, 12):
            with self.subTest(count=count):
                data = make_domain_set(count)
                plugin = make_plugin(Path(tempfile.mkdtemp(dir=self.temp)), data)

                self.assertEqual([], hs.check_set(data, plugin))

    def test_attachment_prefix_comes_from_the_suite(self) -> None:
        hard_in_domain = make_domain_set()
        hard_in_domain["evals"][0]["files"] = ["evals/fixtures/hard-h01-data.txt"]
        domain_in_hard = make_set()
        domain_in_hard["evals"][0]["files"] = ["evals/fixtures/domain-h01-data.txt"]
        for name, data, expected in (
            ("hard in domain", hard_in_domain, "evals/fixtures/domain-hNN-"),
            ("domain in hard", domain_in_hard, "evals/fixtures/hard-hNN-"),
        ):
            with self.subTest(case=name):
                errors = hs.check_set(
                    data, make_plugin(Path(tempfile.mkdtemp(dir=self.temp)), data)
                )

                self.assertTrue(any(expected in e for e in errors), errors)

    def test_suite_must_be_hard_or_domain(self) -> None:
        for suite in ("benchmark-v4", "benchmark-easy-v1", "benchmark-domain-"):
            with self.subTest(suite=suite):
                self.assert_rule(lambda d, suite=suite: d.update(suite=suite), "suite")

    def test_domain_of_a_task_must_be_declared(self) -> None:
        data = make_domain_set()
        data["evals"][0]["domain"] = "unknown"

        errors = self.errors(data)

        self.assertTrue(any("h01: domain 'unknown'" in e for e in errors), errors)

    def test_domains_have_equal_task_counts(self) -> None:
        data = make_domain_set()
        data["evals"][0]["domain"] = data["evals"][1]["domain"]

        errors = self.errors(data)

        self.assertTrue(any("поровну" in e for e in errors), errors)

    def test_domains_list_needs_unique_ids_and_names(self) -> None:
        cases: dict[str, Callable[[dict[str, Any]], None]] = {
            "missing": lambda d: d.pop("domains"),
            "empty name": lambda d: d["domains"][0].update(name=" "),
            "repeated id": lambda d: d["domains"][1].update(id=d["domains"][0]["id"]),
        }
        for name, mutate in cases.items():
            with self.subTest(case=name):
                data = make_domain_set()
                plugin = make_plugin(Path(tempfile.mkdtemp(dir=self.temp)), data)
                mutate(data)

                errors = hs.check_set(data, plugin)

                self.assertTrue(any(e.startswith("domains") for e in errors), errors)

    def test_id_format(self) -> None:
        def mutate(data: dict[str, Any]) -> None:
            data["evals"][0]["id"] = "h13"

        self.assert_rule(mutate, "h13")

    def test_ids_are_unique(self) -> None:
        def mutate(data: dict[str, Any]) -> None:
            data["evals"][1]["id"] = "h01"

        self.assert_rule(mutate, "повтор id h01")

    def test_names_are_unique(self) -> None:
        def mutate(data: dict[str, Any]) -> None:
            data["evals"][1]["name"] = data["evals"][0]["name"]

        self.assert_rule(mutate, "повтор name task-h01")

    def test_prompt_is_required(self) -> None:
        def mutate(data: dict[str, Any]) -> None:
            data["evals"][0]["prompt"] = " "

        self.assert_rule(mutate, "prompt")

    def test_prompt_must_not_look_like_a_flag(self) -> None:
        # Запрос идёт отдельным словом командной строки: CLI принял бы его за флаг.
        for prompt in ("--help", " -p запрос"):
            with self.subTest(prompt=prompt):

                def mutate(data: dict[str, Any], prompt: str = prompt) -> None:
                    data["evals"][0]["prompt"] = prompt

                self.assert_rule(mutate, "начинается с «-»")

    def test_trap_type_is_known(self) -> None:
        def mutate(data: dict[str, Any]) -> None:
            data["evals"][0]["trap"]["type"] = "red-herring"

        self.assert_rule(mutate, "trap.type")

    def test_trap_where_and_obvious_answer_are_required(self) -> None:
        for field in ("where", "obvious_wrong_answer"):
            with self.subTest(field=field):

                def mutate(data: dict[str, Any], field: str = field) -> None:
                    data["evals"][0]["trap"][field] = ""

                self.assert_rule(mutate, f"trap.{field}")

    def test_fixture_must_exist(self) -> None:
        def mutate(data: dict[str, Any]) -> None:
            data["evals"][0]["files"] = ["evals/fixtures/hard-missing.txt"]

        self.assert_rule(mutate, "нет файла")

    def test_fixture_must_stay_inside_plugin(self) -> None:
        data = make_set()
        plugin = make_plugin(self.temp, data)
        (self.temp / "outside.txt").write_text("x", encoding="utf-8")
        for path in (
            "evals/fixtures/hard-x/../../../../outside.txt",
            str(self.temp / "outside.txt"),
        ):
            with self.subTest(path=path):
                changed = copy.deepcopy(data)
                changed["evals"][0]["files"] = [path]
                errors = hs.check_set(changed, plugin)
                self.assertTrue(
                    any("выходит за каталог плагина" in e for e in errors), errors
                )

    def test_fixture_name_prefix(self) -> None:
        data = make_set()
        plugin = make_plugin(self.temp, data)
        (plugin / "evals" / "fixtures" / "other.txt").write_text("x", encoding="utf-8")
        data["evals"][0]["files"] = ["evals/fixtures/other.txt"]

        errors = hs.check_set(data, plugin)

        self.assertTrue(any("evals/fixtures/hard-" in e for e in errors), errors)

    def test_fixture_name_needs_task_prefix(self) -> None:
        # Без hard-hNN- снимать нечего: слово hard осталось бы в имени файла.
        self.assert_rule(
            lambda d: d["evals"][0].update(files=["evals/fixtures/hard-billing.md"]),
            "hard-hNN-",
        )

    def test_attachment_name_must_stay_a_plain_relative_path(self) -> None:
        # После снятия hard-hNN- имя не абсолютное, без пустых, . и .. сегментов.
        for path in (
            "evals/fixtures/hard-h01-/data.txt",
            "evals/fixtures/hard-h01-../data.txt",
            "evals/fixtures/hard-h01-..",
            "evals/fixtures/hard-h01-./data.txt",
        ):
            with self.subTest(path=path):
                data = make_set()
                plugin = make_plugin(Path(tempfile.mkdtemp(dir=self.temp)), data)
                data["evals"][0]["files"] = [path]

                errors = hs.check_set(data, plugin)

                self.assertTrue(any("hard-hNN-" in e for e in errors), errors)

    def test_attachment_name_must_not_be_a_directory_of_another(self) -> None:
        # a и a/b: файл a и каталог a в одном рабочем каталоге не уживутся.
        data = make_set()
        plugin = make_plugin(self.temp, data)
        files = ["evals/fixtures/hard-h01-a", "evals/fixtures/hard-h1-a/b"]
        for path in files:
            (plugin / path).parent.mkdir(parents=True, exist_ok=True)
            (plugin / path).write_text("x\n", encoding="utf-8")
        data["evals"][0]["files"] = files

        errors = hs.check_set(data, plugin)

        self.assertTrue(any("a/b" in e and "каталог" in e for e in errors), errors)

    def test_attachment_names_are_unique_within_a_task(self) -> None:
        data = make_set()
        plugin = make_plugin(self.temp, data)
        data["evals"][0]["files"] = [
            "evals/fixtures/hard-h01-data.txt",
            "evals/fixtures/hard-h02-data.txt",
        ]

        errors = hs.check_set(data, plugin)

        self.assertEqual(
            ["h01: имена приложений без префикса hard-hNN- совпадают: data.txt"],
            errors,
        )

    def test_criteria_count(self) -> None:
        extra = [{"id": f"c{n}", "kind": "judge", "text": "Ещё."} for n in (5, 6, 7)]
        cases: dict[str, Callable[[list[dict[str, Any]]], list[dict[str, Any]]]] = {
            "three": lambda items: items[:3],
            "seven": lambda items: items + extra,
        }
        for name, change in cases.items():
            with self.subTest(case=name):

                def mutate(
                    data: dict[str, Any],
                    change: Callable[
                        [list[dict[str, Any]]], list[dict[str, Any]]
                    ] = change,
                ) -> None:
                    task = data["evals"][0]
                    task["expectations"] = change(task["expectations"])

                self.assert_rule(mutate, "критериев")

    def test_criterion_ids_are_unique(self) -> None:
        def mutate(data: dict[str, Any]) -> None:
            data["evals"][0]["expectations"][1]["id"] = "c1"

        self.assert_rule(mutate, "повтор критерия c1")

    def test_criterion_kind_is_known(self) -> None:
        def mutate(data: dict[str, Any]) -> None:
            data["evals"][0]["expectations"][0]["kind"] = "llm"

        self.assert_rule(mutate, "kind")

    def test_defect_needs_golden_defect(self) -> None:
        def mutate(data: dict[str, Any]) -> None:
            del data["evals"][0]["expectations"][1]["golden"]

        self.assert_rule(mutate, "golden.defect")

    def test_number_golden_fields(self) -> None:
        cases: dict[str, tuple[str, Any, str]] = {
            "value missing": ("value", None, "golden.value"),
            "value text": ("value", "12", "golden.value"),
            "value bool": ("value", True, "golden.value"),
            "unit empty": ("unit", "", "golden.unit"),
            "tolerance zero": ("rel_tolerance", 0, "golden.rel_tolerance"),
            "tolerance large": ("rel_tolerance", 0.06, "golden.rel_tolerance"),
            "derivation empty": ("derivation", "", "golden.derivation"),
        }
        for name, (field, value, expected) in cases.items():
            with self.subTest(case=name):

                def mutate(
                    data: dict[str, Any], field: str = field, value: Any = value
                ) -> None:
                    golden = data["evals"][0]["expectations"][2]["golden"]
                    if value is None:
                        del golden[field]
                    else:
                        golden[field] = value

                self.assert_rule(mutate, expected)

    def test_tolerance_upper_bound_is_inclusive(self) -> None:
        data = make_set()
        data["evals"][0]["expectations"][2]["golden"]["rel_tolerance"] = 0.05

        self.assertEqual([], self.errors(data))

    def test_sources_rules(self) -> None:
        cases: dict[str, tuple[list[str], str]] = {
            "empty": ([], "sources"),
            "format": (["chapter7.md:3"], "references/source-book/"),
            "missing file": (["references/source-book/chapter99.md:1"], "нет файла"),
            "line past end": (["references/source-book/chapter7.md:6"], "строки 6"),
        }
        for name, (sources, expected) in cases.items():
            with self.subTest(case=name):

                def mutate(data: dict[str, Any], sources: list[str] = sources) -> None:
                    data["evals"][0]["sources"] = sources

                self.assert_rule(mutate, expected)

    def test_without_plugin_dir_files_are_not_checked(self) -> None:
        data = make_set()
        data["evals"][0]["files"] = ["evals/fixtures/hard-h01-missing.txt"]

        self.assertEqual([], hs.check_set(data, None))

    def test_command_prints_errors_and_exits_one(self) -> None:
        data = make_set()
        plugin = make_plugin(self.temp, data)
        data["suite"] = "benchmark-v4"
        path = self.temp / "set.json"
        path.write_text(json.dumps(data), encoding="utf-8")

        result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "hard_eval_summary.py"),
                "check-set",
                str(path),
                "--plugin-dir",
                str(plugin),
            ],
            check=False,
            capture_output=True,
            text=True,
        )

        self.assertEqual(1, result.returncode)
        self.assertIn("suite", result.stdout + result.stderr)

    def test_sets_of_this_repository_pass(self) -> None:
        # Плагин — по каталогу plugins/ репозитория: тест один в обоих репозиториях.
        sets = sorted((ROOT / "plugins").glob("*/evals/benchmark-hard-v1.json"))

        self.assertTrue(sets, "в plugins/ нет трудного набора")
        for path in sets:
            with self.subTest(set=str(path.relative_to(ROOT))):
                data = json.loads(path.read_text(encoding="utf-8"))

                self.assertEqual([], hs.check_set(data, path.parent.parent))

    def test_command_passes_valid_set(self) -> None:
        data = make_set()
        plugin = make_plugin(self.temp, data)
        path = self.temp / "set.json"
        path.write_text(json.dumps(data), encoding="utf-8")

        with contextlib.redirect_stdout(io.StringIO()):
            code = hs.main(["check-set", str(path), "--plugin-dir", str(plugin)])

        self.assertEqual(0, code)


class RunsCompletenessTests(TempCase):
    def assert_incomplete(self, inputs: Inputs, expected: str) -> None:
        code, errors = inputs.summarize()
        self.assertEqual(1, code)
        self.assertIn(expected, errors)
        self.assertFalse(inputs.out.exists())

    def test_complete_run_is_accepted(self) -> None:
        inputs = Inputs(self.temp)

        code, errors = inputs.summarize()

        self.assertEqual(0, code, errors)

    def test_two_successful_records_for_one_combination(self) -> None:
        inputs = Inputs(self.temp)
        inputs.runs["runs"].append(run_record("h01", OPUS, "with"))

        self.assert_incomplete(inputs, f"h01 {OPUS} with")

    def test_missing_combination(self) -> None:
        inputs = Inputs(self.temp)
        inputs.runs["runs"] = [
            r
            for r in inputs.runs["runs"]
            if not (
                r["id"] == "h05" and r["model"] == ASTRA and r["variant"] == "without"
            )
        ]

        self.assert_incomplete(inputs, f"h05 {ASTRA} without")

    def test_isolation_not_confirmed(self) -> None:
        inputs = Inputs(self.temp)
        for record in inputs.runs["runs"]:
            if record["id"] == "h02" and record["model"] == OPUS:
                record["isolation_ok"] = record["variant"] != "without"

        self.assert_incomplete(inputs, f"h02 {OPUS} without")

    def test_failed_attempt_next_to_success_is_fine(self) -> None:
        inputs = Inputs(self.temp)
        inputs.runs["runs"].append(
            run_record("h01", OPUS, "with", status="failed", answer_path=None)
        )

        code, errors = inputs.summarize()

        self.assertEqual(0, code, errors)

    def test_unknown_combination(self) -> None:
        inputs = Inputs(self.temp)
        inputs.runs["runs"].append(run_record("h01", "gpt-4", "with"))

        self.assert_incomplete(inputs, "неизвестное сочетание")

    def test_success_needs_commit_date_and_answer(self) -> None:
        for field in ("skill_commit", "date", "answer_path"):
            with self.subTest(field=field):
                inputs = Inputs(self.temp / field)
                inputs.root.mkdir()
                inputs.runs["runs"][0][field] = ""

                self.assert_incomplete(inputs, field)

    def test_failed_records_count_isolation_failures(self) -> None:
        inputs = Inputs(self.temp)
        inputs.runs["runs"].append(
            run_record("h01", OPUS, "with", isolation_ok=False, answer_path=None)
        )
        inputs.runs["runs"].append(
            run_record("h01", OPUS, "without", status="failed", answer_path=None)
        )

        result = inputs.result()

        self.assertEqual(2, result["runs"]["failed_records"])

    def test_counted_record_has_no_isolation_problems_or_network(self) -> None:
        for field, value in (
            ("isolation_problems", ["вызов Bash"]),
            ("network_calls", 1),
        ):
            with self.subTest(field=field):
                inputs = Inputs(self.temp / field)
                inputs.root.mkdir()
                inputs.runs["runs"][0][field] = value

                self.assert_incomplete(inputs, field)

    def test_blank_answer_is_not_a_success(self) -> None:
        inputs = Inputs(self.temp)
        inputs.write()
        record = inputs.runs["runs"][0]
        (self.temp / record["answer_path"]).write_text(" \n", encoding="utf-8")
        record["answer_sha256"] = hashlib.sha256(b" \n").hexdigest()
        (self.temp / "runs.json").write_text(json.dumps(inputs.runs), encoding="utf-8")

        code, errors = inputs.main()

        self.assertEqual(1, code)
        self.assertIn("пустой файл ответа", errors)

    def test_answer_must_match_its_sha256(self) -> None:
        inputs = Inputs(self.temp)
        inputs.write()
        answer = self.temp / inputs.runs["runs"][0]["answer_path"]
        answer.write_text("другой ответ\n", encoding="utf-8")

        code, errors = inputs.main()

        self.assertEqual(1, code)
        self.assertIn("answer_sha256", errors)

    def test_answer_path_is_exactly_the_answers_file(self) -> None:
        outside = self.temp / "outside.md"
        outside.write_text(ANSWER, encoding="utf-8")
        name = f"answers/h01-{OPUS}-with.md"
        for case, path in {
            "absolute": str(outside),
            "dot-dot": f"answers/../{name}",
            "other name": "answers/h01.md",
        }.items():
            with self.subTest(case=case):
                inputs = Inputs(self.temp / case.replace(" ", "-"))
                inputs.root.mkdir()
                inputs.runs["runs"][0]["answer_path"] = path

                self.assert_incomplete(inputs, "answer_path")

    def test_answers_directory_must_not_lead_outside_the_run(self) -> None:
        inputs = Inputs(self.temp)
        inputs.write()
        outside = self.temp.parent / f"{self.temp.name}-answers"
        shutil.move(self.temp / "answers", outside)
        self.addCleanup(shutil.rmtree, outside, True)
        (self.temp / "answers").symlink_to(outside, target_is_directory=True)

        code, errors = inputs.main()

        self.assertEqual(1, code)
        self.assertIn("вне каталога прогона", errors)

    def test_isolation_ok_must_be_true_not_truthy(self) -> None:
        inputs = Inputs(self.temp)
        inputs.runs["runs"][0]["isolation_ok"] = 1

        self.assert_incomplete(inputs, f"h01 {OPUS} with")

    def test_answer_must_be_utf8(self) -> None:
        inputs = Inputs(self.temp)
        inputs.write()
        record = inputs.runs["runs"][0]
        data = "ответ\n".encode("cp1251")
        (self.temp / record["answer_path"]).write_bytes(data)
        record["answer_sha256"] = hashlib.sha256(data).hexdigest()
        (self.temp / "runs.json").write_text(json.dumps(inputs.runs), encoding="utf-8")

        code, errors = inputs.main()

        self.assertEqual(1, code)
        self.assertIn("не UTF-8", errors)

    def test_answer_must_not_be_a_symlink(self) -> None:
        inputs = Inputs(self.temp)
        inputs.write()
        outside = self.temp.parent / f"{self.temp.name}-outside.md"
        outside.write_text(ANSWER, encoding="utf-8")
        self.addCleanup(outside.unlink)
        answer = self.temp / inputs.runs["runs"][0]["answer_path"]
        answer.unlink()
        answer.symlink_to(outside)

        code, errors = inputs.main()

        self.assertEqual(1, code)
        self.assertIn("символическая ссылка", errors)

    def test_answer_file_must_exist(self) -> None:
        inputs = Inputs(self.temp)
        inputs.write()
        (self.temp / inputs.runs["runs"][0]["answer_path"]).unlink()

        code, errors = inputs.main()

        self.assertEqual(1, code)
        self.assertIn("нет файла ответа", errors)

    def test_runs_must_be_an_object_with_records(self) -> None:
        # Без объекта нет и отпечатка набора: сверить прогон с набором нечем.
        inputs = Inputs(self.temp)
        inputs.write()
        (self.temp / "runs.json").write_text(
            json.dumps(inputs.runs["runs"]), encoding="utf-8"
        )

        code, errors = inputs.main()

        self.assertEqual(2, code)
        self.assertIn("runs.json", errors)


class MappingTests(TempCase):
    def test_mapping_must_cover_four_configurations(self) -> None:
        inputs = Inputs(self.temp)
        inputs.mapping["h03"]["D"] = dict(inputs.mapping["h03"]["A"])

        code, errors = inputs.summarize()

        self.assertEqual(1, code)
        self.assertIn("mapping: h03", errors)

    def test_mapping_must_cover_every_task(self) -> None:
        inputs = Inputs(self.temp)
        del inputs.mapping["h12"]

        code, errors = inputs.summarize()

        self.assertEqual(1, code)
        self.assertIn("h12", errors)

    def test_mapping_must_match_the_one_the_grader_saw(self) -> None:
        inputs = Inputs(self.temp)
        layout = inputs.grading["tasks"][0]["mapping"]
        layout["A"], layout["B"] = layout["B"], layout["A"]

        code, errors = inputs.summarize()

        self.assertEqual(1, code)
        self.assertIn("h01", errors)
        self.assertIn("grading", errors)

    def test_mapping_must_match_the_layout_computed_from_the_set(self) -> None:
        # Раскладка подменена согласованно в mapping.json и в оценке.
        inputs = Inputs(self.temp)
        for layout in (inputs.mapping["h01"], inputs.grading["tasks"][0]["mapping"]):
            layout["A"], layout["B"] = layout["B"], layout["A"]

        code, errors = inputs.summarize()

        self.assertEqual(1, code)
        self.assertIn("mapping: h01", errors)

    def test_mapping_label_must_be_an_object(self) -> None:
        inputs = Inputs(self.temp)
        inputs.mapping["h01"]["A"] = "claude-opus-5-5/with"

        code, errors = inputs.summarize()

        self.assertEqual(1, code)
        self.assertIn("mapping: h01: A: нужен объект", errors)

    def test_mapping_value_of_wrong_type_is_a_message(self) -> None:
        inputs = Inputs(self.temp)
        inputs.mapping["h02"]["C"]["variant"] = []

        code, errors = inputs.summarize()

        self.assertEqual(1, code)
        self.assertIn("mapping: h02", errors)


class ProvenanceTests(TempCase):
    def test_runs_and_grading_must_be_of_this_set(self) -> None:
        for name in ("runs", "grading"):
            with self.subTest(file=name):
                inputs = Inputs(self.temp / name)
                inputs.root.mkdir()
                getattr(inputs, name)["set_fingerprint"] = "0" * 64

                code, errors = inputs.summarize()

                self.assertEqual(2, code)
                self.assertIn("отпечаток набора", errors)
                self.assertFalse(inputs.out.exists())

    def test_changed_fixture_is_another_set(self) -> None:
        inputs = Inputs(self.temp)
        inputs.write()
        (self.temp / "evals" / "fixtures" / "hard-h03-data.txt").write_text(
            "строка 1\nдругая строка 2\n", encoding="utf-8"
        )

        code, errors = inputs.main()

        self.assertEqual(2, code)
        self.assertIn("отпечаток набора", errors)

    def test_graded_answer_must_be_the_answer_of_the_run(self) -> None:
        inputs = Inputs(self.temp)
        inputs.grading["tasks"][0]["answer_sha256"]["B"] = "0" * 64

        code, errors = inputs.summarize()

        self.assertEqual(1, code)
        self.assertIn("h01 B", errors)

    def test_broken_input_file_is_a_message(self) -> None:
        for name in ("mapping.json", "grading-raw.json", "runs.json"):
            with self.subTest(file=name):
                inputs = Inputs(self.temp / name)
                inputs.root.mkdir()
                inputs.write()
                (inputs.root / name).write_text("{", encoding="utf-8")

                code, errors = inputs.main()

                self.assertEqual(2, code)
                self.assertIn(name, errors)

    def test_input_that_is_json_but_not_an_object_is_a_message(self) -> None:
        for name in ("mapping.json", "grading-raw.json"):
            with self.subTest(file=name):
                inputs = Inputs(self.temp / name)
                inputs.root.mkdir()
                inputs.write()
                (inputs.root / name).write_text("[]", encoding="utf-8")

                code, errors = inputs.main()

                self.assertEqual(2, code)
                self.assertIn(f"{name}: не объект JSON", errors)

    def test_repeated_key_in_an_input_file_is_a_message(self) -> None:
        inputs = Inputs(self.temp)
        inputs.write()
        path = self.temp / "grading-raw.json"
        text = path.read_text(encoding="utf-8")
        path.write_text(
            text.replace('"skill": ', '"skill": "x", "skill": ', 1), encoding="utf-8"
        )

        code, errors = inputs.main()

        self.assertEqual(2, code)
        self.assertIn("повтор ключа 'skill'", errors)


class GradingCompletenessTests(TempCase):
    def assert_invalid(self, inputs: Inputs, expected: str) -> None:
        code, errors = inputs.summarize()
        self.assertEqual(1, code)
        self.assertIn(expected, errors)

    def test_missing_task(self) -> None:
        inputs = Inputs(self.temp)
        inputs.grading["tasks"].pop()

        self.assert_invalid(inputs, "нет оценки задачи h12")

    def test_missing_label(self) -> None:
        inputs = Inputs(self.temp)
        del inputs.grading["tasks"][0]["answers"]["C"]

        self.assert_invalid(inputs, "grading: h01")

    def test_missing_criterion_verdict(self) -> None:
        inputs = Inputs(self.temp)
        del inputs.grading["tasks"][1]["answers"]["B"]["c4"]

        self.assert_invalid(inputs, "h02 B: нет вердикта по c4")

    def test_extra_criterion_verdict(self) -> None:
        inputs = Inputs(self.temp)
        inputs.grading["tasks"][1]["answers"]["B"]["c9"] = True

        self.assert_invalid(inputs, "c9")

    def test_wrong_verdict_types(self) -> None:
        cases: dict[str, tuple[str, Any]] = {
            "judge as text": ("c1", "да"),
            "defect as number": ("c2", 1),
            "number as bool": ("c3", True),
            "number value as text": ("c3", {"value": "12"}),
            "number without value": ("c3", {}),
        }
        for name, (criterion, verdict) in cases.items():
            with self.subTest(case=name):
                inputs = Inputs(self.temp / name.replace(" ", "-"))
                inputs.root.mkdir()
                inputs.grading["tasks"][0]["answers"]["A"][criterion] = verdict

                self.assert_invalid(inputs, f"h01 A {criterion}")

    def test_duplicate_task(self) -> None:
        inputs = Inputs(self.temp)
        inputs.grading["tasks"].append(copy.deepcopy(inputs.grading["tasks"][0]))

        self.assert_invalid(inputs, "повтор оценки задачи h01")

    def test_skill_must_match_set(self) -> None:
        inputs = Inputs(self.temp)
        inputs.grading["skill"] = "designing-ai-infra"

        self.assert_invalid(inputs, "skill")

    def test_grader_must_be_opus(self) -> None:
        inputs = Inputs(self.temp)
        inputs.grading["grader_model"] = "claude-fable-5"

        self.assert_invalid(inputs, "grader_model")

    def test_entry_needs_answer_hashes_and_mapping(self) -> None:
        for field in ("answer_sha256", "mapping"):
            with self.subTest(field=field):
                inputs = Inputs(self.temp / field)
                inputs.root.mkdir()
                del inputs.grading["tasks"][3][field]

                self.assert_invalid(inputs, f"h04: {field}")


class AttachmentNameTests(unittest.TestCase):
    def test_prefix_is_dropped(self) -> None:
        cases = {
            "evals/fixtures/hard-h07-billing-api.md": "billing-api.md",
            "evals/fixtures/hard-h12-configs/app.yaml": "configs/app.yaml",
        }
        for path, name in cases.items():
            with self.subTest(path=path):
                self.assertEqual(name, hs.attachment_name(path))

    def test_domain_prefix_is_dropped(self) -> None:
        self.assertEqual(
            "billing-api.md",
            hs.attachment_name("evals/fixtures/domain-h07-billing-api.md"),
        )

    def test_path_without_task_prefix_has_no_name(self) -> None:
        for path in (
            "evals/fixtures/hard-billing.md",
            "evals/fixtures/hard-h07.md",
            "evals/fixtures/billing.md",
            "evals/other/hard-h07-billing.md",
        ):
            with self.subTest(path=path):
                self.assertIsNone(hs.attachment_name(path))


class NumberToleranceTests(unittest.TestCase):
    def test_boundary_is_inclusive_on_both_sides(self) -> None:
        for value in (12.12, 11.88, 12, 12.0):
            with self.subTest(value=value):
                self.assertTrue(hs.number_passed(12, 0.01, value))

    def test_just_outside_boundary_fails(self) -> None:
        for value in (12.1201, 11.8799):
            with self.subTest(value=value):
                self.assertFalse(hs.number_passed(12, 0.01, value))

    def test_missing_number_fails(self) -> None:
        self.assertFalse(hs.number_passed(12, 0.01, None))

    def test_negative_golden_uses_absolute_value(self) -> None:
        self.assertTrue(hs.number_passed(-200, 0.05, -210))
        self.assertFalse(hs.number_passed(-200, 0.05, -211))


class DomainSummaryTests(TempCase):
    def test_domain_set_is_summarized_by_domain(self) -> None:
        def outcome(task_id: str, model: str, variant: str, criterion: str) -> bool:
            # В домене evals (h01, h07, h13, h19) без скилла провален c1.
            return not (
                variant == "without"
                and criterion == "c1"
                and task_id in ("h01", "h07", "h13", "h19")
            )

        result = Inputs(self.temp, outcome, make_domain_set()).result()

        configs = {(c["model"], c["variant"]): c for c in result["by_configuration"]}
        without = configs[(OPUS, "without")]
        self.assertNotIn("by_trap", without)
        self.assertEqual(list(DOMAINS), list(without["by_domain"]))
        self.assertEqual(
            (12, 16),
            (
                without["by_domain"]["evals"]["passed"],
                without["by_domain"]["evals"]["total"],
            ),
        )
        self.assertEqual(16, without["by_domain"]["memory"]["passed"])
        self.assertEqual("evals", result["tasks"][0]["domain"])
        self.assertEqual(24, result["tasks_count"])

    def test_hard_set_keeps_the_trap_breakdown(self) -> None:
        result = Inputs(self.temp).result()

        config = result["by_configuration"][0]
        self.assertEqual(list(TRAPS), list(config["by_trap"]))
        self.assertNotIn("by_domain", config)
        self.assertIn("trap_type", result["tasks"][0])


class NumberCriterionInSummaryTests(TempCase):
    def test_number_is_judged_by_tolerance_not_by_grader(self) -> None:
        inputs = Inputs(self.temp)
        answers = inputs.grading["tasks"][0]["answers"]
        # Оценщик «не засчитал», но число в допуске; второе — вне допуска при «да».
        answers["A"]["c3"] = {"value": 12.12, "passed": False}
        answers["B"]["c3"] = {"value": 12.13, "passed": True}

        result = inputs.result()

        task = result["tasks"][0]
        configs = {label: inputs.mapping["h01"][label] for label in ("A", "B")}
        a = configs["A"]
        b = configs["B"]
        self.assertTrue(
            task["results"][f"{a['model']}/{a['variant']}"]["criteria"]["c3"]
        )
        self.assertFalse(
            task["results"][f"{b['model']}/{b['variant']}"]["criteria"]["c3"]
        )


def known_example(task_id: str, model: str, variant: str, criterion: str) -> bool:
    """Opus: без скилла c1 провален в h01–h06; в h07 со скиллом провален c2 и c4.

    Пары критериев Opus: только со скиллом — 6, только без — 2 (h07 c2, c4).
    Задачи Opus: со скиллом лучше в шести, без — в одной (h07), ничьих пять.
    Astra: всё выполнено в обоих вариантах.
    """
    if model != OPUS:
        return True
    number = int(task_id[1:])
    if variant == "without" and criterion == "c1" and number <= 6:
        return False
    return not (variant == "with" and number == 7 and criterion in ("c2", "c4"))


class StatisticsTests(TempCase):
    def test_mcnemar_and_sign_test_on_known_example(self) -> None:
        result = Inputs(self.temp, known_example).result()

        opus = result["per_model"][OPUS]
        self.assertEqual(
            {"pairs": 48, "only_with": 6, "only_without": 2},
            {k: opus["mcnemar"][k] for k in ("pairs", "only_with", "only_without")},
        )
        # Точный биномиальный тест: 2·(C(8,0)+C(8,1)+C(8,2))/2^8 = 74/256.
        self.assertAlmostEqual(74 / 256, opus["mcnemar"]["p_value"], places=6)
        self.assertEqual(
            {"tasks": 12, "with_better": 6, "without_better": 1, "ties": 5},
            {
                k: opus["sign_test"][k]
                for k in ("tasks", "with_better", "without_better", "ties")
            },
        )
        # 2·(C(7,0)+C(7,1))/2^7 = 16/128.
        self.assertAlmostEqual(16 / 128, opus["sign_test"]["p_value"], places=6)

        astra = result["per_model"][ASTRA]
        self.assertEqual(
            0, astra["mcnemar"]["only_with"] + astra["mcnemar"]["only_without"]
        )
        self.assertEqual(1.0, astra["mcnemar"]["p_value"])
        self.assertEqual(12, astra["sign_test"]["ties"])
        self.assertEqual(1.0, astra["sign_test"]["p_value"])

    def test_tests_come_from_eval_stats(self) -> None:
        inputs = Inputs(self.temp, known_example)
        with mock.patch.object(
            eval_stats, "binomial_two_sided", wraps=eval_stats.binomial_two_sided
        ) as binomial:
            inputs.result()

        self.assertIn(mock.call(2, 8), binomial.call_args_list)
        self.assertIn(mock.call(1, 7), binomial.call_args_list)

    def test_configuration_shares(self) -> None:
        result = Inputs(self.temp, known_example).result()

        configs = {(c["model"], c["variant"]): c for c in result["by_configuration"]}
        self.assertEqual(
            [(m, v) for m in hs.MODELS for v in hs.VARIANTS], list(configs)
        )
        opus_with = configs[(OPUS, "with")]
        self.assertEqual((46, 48), (opus_with["passed"], opus_with["total"]))
        self.assertAlmostEqual(46 / 48, opus_with["share"], places=4)
        low, high = eval_stats.wilson_interval(46, 48)
        self.assertEqual([round(low, 4), round(high, 4)], opus_with["interval_95"])
        opus_without = configs[(OPUS, "without")]
        self.assertEqual((42, 48), (opus_without["passed"], opus_without["total"]))
        self.assertEqual(
            {"judge": (18, 24), "defect": (12, 12), "number": (12, 12)},
            {
                kind: (value["passed"], value["total"])
                for kind, value in opus_without["by_kind"].items()
            },
        )
        # Ловушки идут по кругу: провалы c1 в h01–h06 дают по два у hidden-fact
        # (h01, h05) и contradiction (h02, h06), по одному у остальных.
        self.assertEqual(
            {
                "hidden-fact": (10, 12),
                "contradiction": (10, 12),
                "multi-defect": (11, 12),
                "false-premise": (11, 12),
            },
            {
                trap: (value["passed"], value["total"])
                for trap, value in opus_without["by_trap"].items()
            },
        )

    def test_models_are_compared_only_descriptively(self) -> None:
        result = Inputs(self.temp, known_example).result()

        compared = result["models_compared"]
        self.assertNotIn("p_value", json.dumps(compared))
        with_skill = compared["by_variant"]["with"]
        self.assertAlmostEqual(46 / 48, with_skill[OPUS], places=4)
        self.assertAlmostEqual(1.0, with_skill[ASTRA], places=4)
        self.assertAlmostEqual(
            round((46 / 48 - 1.0) * 100, 1), with_skill["difference_pp"], places=1
        )


class ListsTests(TempCase):
    def test_tasks_where_skill_did_not_help(self) -> None:
        result = Inputs(self.temp, known_example).result()

        no_gain = result["no_gain_tasks"]
        self.assertEqual(
            ["h07", "h08", "h09", "h10", "h11", "h12"],
            [task["id"] for task in no_gain[OPUS]],
        )
        self.assertEqual(
            {"id": "h07", "with": 2, "without": 4, "total": 4}, no_gain[OPUS][0]
        )
        self.assertEqual(task_ids(), [task["id"] for task in no_gain[ASTRA]])

    def test_criteria_failed_in_all_four_answers(self) -> None:
        def outcome(task_id: str, model: str, variant: str, criterion: str) -> bool:
            if task_id == "h04" and criterion == "c2":
                return False
            if task_id == "h09" and criterion == "c3":
                return False
            # Три провала из четырёх — не «провален везде».
            if task_id == "h10" and criterion == "c1":
                return model == ASTRA and variant == "with"
            return True

        result = Inputs(self.temp, outcome).result()

        self.assertEqual(
            [("h04", "c2", "defect"), ("h09", "c3", "number")],
            [(f["id"], f["criterion"], f["kind"]) for f in result["failed_everywhere"]],
        )


class DeterminismTests(TempCase):
    def test_repeated_summary_is_byte_identical(self) -> None:
        inputs = Inputs(self.temp, known_example)
        first_out = self.temp / "first" / "benchmark.json"
        second_out = self.temp / "second" / "benchmark.json"

        self.assertEqual(0, inputs.summarize(first_out)[0])
        self.assertEqual(0, inputs.summarize(second_out)[0])
        self.assertEqual(0, inputs.summarize(first_out)[0])

        self.assertEqual(first_out.read_bytes(), second_out.read_bytes())

    def test_summary_does_not_depend_on_record_order(self) -> None:
        inputs = Inputs(self.temp, known_example)
        inputs.summarize()
        first = inputs.out.read_text(encoding="utf-8")
        inputs.runs["runs"].reverse()
        inputs.grading["tasks"].reverse()

        inputs.summarize()
        second = json.loads(inputs.out.read_text(encoding="utf-8"))

        expected = json.loads(first)
        for name in ("runs", "grading"):
            expected["inputs"][name]["sha256"] = second["inputs"][name]["sha256"]
        self.assertEqual(expected, second)

    def test_output_has_no_absolute_paths(self) -> None:
        inputs = Inputs(self.temp, known_example)
        text = json.dumps(inputs.result(), ensure_ascii=False)

        self.assertNotIn(str(self.temp), text)


if __name__ == "__main__":
    unittest.main()
