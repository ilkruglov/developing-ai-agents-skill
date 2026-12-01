from __future__ import annotations

import hashlib
import json
import re
import unittest
from pathlib import Path

from repository_fixture import (
    ACTIVE_BENCHMARK,
    BOOK_PINS,
    FIXTURE_CHAPTER,
    FIXTURE_PLAYBOOK,
    LOCK_PATH,
    PLUGIN_DIRECTORY,
    ROOT,
    SKILL_DIRECTORY,
    SOURCE_BOOK_DIRECTORY,
    build_lock,
    first_paragraph_line,
    fixture_repository,
    run_validator,
)
from source_anchors import anchor_kind
from validate import chapter_heading_line, description_errors, parse_frontmatter

PLAYBOOK_KEY = "references/playbooks/fixture-playbook.md"
TEMPLATE_KEY = "references/templates/fixture-template.md"


def book_lines(root: Path, name: str) -> list[str]:
    return (
        (root / SOURCE_BOOK_DIRECTORY / name).read_text(encoding="utf-8").splitlines()
    )


def code_block_lines(lines: list[str]) -> list[int]:
    """Номера строк внутри блоков кода книги, без самих оград.

    Независимая от валидатора разметка для поиска примеров: книга открывает и
    закрывает блоки строкой «```» с начала строки.
    """
    numbers = []
    inside = False
    for number, line in enumerate(lines, start=1):
        if line.startswith("```"):
            inside = not inside
        elif inside:
            numbers.append(number)
    return numbers


def first_code_line(lines: list[str], prefix: str) -> int:
    """Первая строка внутри блока кода, которая начинается с ``prefix``."""
    return next(
        number
        for number in code_block_lines(lines)
        if lines[number - 1].startswith(prefix)
    )


class ValidateRepositoryTests(unittest.TestCase):
    def test_repository_validates_offline(self) -> None:
        result = run_validator(ROOT)

        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_fixture_repository_validates(self) -> None:
        with fixture_repository() as copied_root:
            result = run_validator(copied_root)

        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_rejects_missing_plugin_manifest(self) -> None:
        with fixture_repository() as copied_root:
            manifest_path = (
                copied_root / PLUGIN_DIRECTORY / ".codex-plugin" / "plugin.json"
            )
            manifest_path.unlink(missing_ok=True)

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("missing required file", result.stdout)
        self.assertIn(".codex-plugin/plugin.json", result.stdout)

    def test_rejects_missing_marketplace_manifest(self) -> None:
        with fixture_repository() as copied_root:
            marketplace_path = copied_root / ".agents" / "plugins" / "marketplace.json"
            marketplace_path.unlink()

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("missing required file", result.stdout)
        self.assertIn(".agents/plugins/marketplace.json", result.stdout)

    def test_rejects_missing_claude_marketplace_manifest(self) -> None:
        with fixture_repository() as copied_root:
            marketplace_path = copied_root / ".claude-plugin" / "marketplace.json"
            marketplace_path.unlink(missing_ok=True)

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("missing required file", result.stdout)
        self.assertIn(".claude-plugin/marketplace.json", result.stdout)

    def test_rejects_missing_claude_plugin_manifest(self) -> None:
        with fixture_repository() as copied_root:
            manifest_path = (
                copied_root / PLUGIN_DIRECTORY / ".claude-plugin" / "plugin.json"
            )
            manifest_path.unlink(missing_ok=True)

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("missing required file", result.stdout)
        self.assertIn(".claude-plugin/plugin.json", result.stdout)

    def test_rejects_marketplace_source_that_does_not_resolve(self) -> None:
        with fixture_repository() as copied_root:
            marketplace_path = copied_root / ".agents" / "plugins" / "marketplace.json"
            payload = json.loads(marketplace_path.read_text(encoding="utf-8"))
            payload["plugins"][0]["source"]["path"] = "./plugins/missing"
            marketplace_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("invalid marketplace plugin source", result.stdout)

    def test_rejects_mismatched_marketplace_name(self) -> None:
        with fixture_repository() as copied_root:
            marketplace_path = copied_root / ".agents" / "plugins" / "marketplace.json"
            payload = json.loads(marketplace_path.read_text(encoding="utf-8"))
            payload["name"] = "wrong-marketplace"
            marketplace_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("invalid marketplace name", result.stdout)

    def test_rejects_invalid_marketplace_contract(self) -> None:
        with fixture_repository() as copied_root:
            marketplace_path = copied_root / ".agents" / "plugins" / "marketplace.json"
            payload = json.loads(marketplace_path.read_text(encoding="utf-8"))
            del payload["plugins"][0]["policy"]["installation"]
            marketplace_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("invalid marketplace contract", result.stdout)

    def test_rejects_invalid_claude_marketplace_source(self) -> None:
        with fixture_repository() as copied_root:
            marketplace_path = copied_root / ".claude-plugin" / "marketplace.json"
            payload = json.loads(marketplace_path.read_text(encoding="utf-8"))
            payload["plugins"][0]["source"] = "./plugins/missing"
            marketplace_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("invalid Claude marketplace source", result.stdout)

    def test_rejects_invalid_claude_marketplace_owner(self) -> None:
        with fixture_repository() as copied_root:
            marketplace_path = copied_root / ".claude-plugin" / "marketplace.json"
            payload = json.loads(marketplace_path.read_text(encoding="utf-8"))
            payload["owner"] = {}
            marketplace_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("invalid Claude marketplace contract", result.stdout)

    def test_rejects_missing_bundled_skill(self) -> None:
        with fixture_repository() as copied_root:
            skill_path = copied_root / SKILL_DIRECTORY / "SKILL.md"
            skill_path.unlink(missing_ok=True)

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("missing required file", result.stdout)
        self.assertIn("skills/developing-ai-agents/SKILL.md", result.stdout)

    def test_rejects_missing_reference_guide(self) -> None:
        # Справочники новой структуры обязательны: на них ведёт маршрут
        # SKILL.md. Файлы прежней структуры не требуются — фикстура состоит
        # только из новой и проходит валидацию.
        for name in ("glossary.md", "symptoms.md", "source-map.md"):
            guide = SKILL_DIRECTORY / "references" / name
            with self.subTest(guide=name):
                with fixture_repository() as copied_root:
                    (copied_root / guide).unlink(missing_ok=True)

                    result = run_validator(copied_root)

                self.assertNotEqual(0, result.returncode)
                self.assertIn(f"ERROR: missing required file: {guide}", result.stdout)

    def test_active_benchmark_is_the_v4_suite(self) -> None:
        self.assertEqual(
            PLUGIN_DIRECTORY / "evals" / "benchmark-v4.json", ACTIVE_BENCHMARK
        )

    def test_rejects_missing_active_benchmark_once(self) -> None:
        with fixture_repository() as copied_root:
            (copied_root / ACTIVE_BENCHMARK).unlink()

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertEqual(
            [f"ERROR: missing required file: {ACTIVE_BENCHMARK}"],
            [line for line in result.stdout.splitlines() if "missing" in line],
        )

    def test_does_not_require_historical_benchmarks(self) -> None:
        # Прежние наборы и замеры — история: покрытие по ним не считается,
        # и ни одна проверка на них не опирается.
        with fixture_repository() as copied_root:
            for relative_path in (
                PLUGIN_DIRECTORY / "evals" / "benchmark-v2.json",
                PLUGIN_DIRECTORY / "evals" / "benchmark-v3.json",
                PLUGIN_DIRECTORY / "benchmarks" / "v2" / "benchmark.json",
            ):
                (copied_root / relative_path).unlink()

            result = run_validator(copied_root)

        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_rejects_plugin_without_legal_source_files(self) -> None:
        for relative_path in ("LICENSE", "NOTICE", "SOURCE.json"):
            with (
                self.subTest(relative_path=relative_path),
                fixture_repository() as copied_root,
            ):
                target_path = copied_root / PLUGIN_DIRECTORY / relative_path
                target_path.unlink(missing_ok=True)

                result = run_validator(copied_root)

                self.assertNotEqual(0, result.returncode)
                self.assertIn("missing required file", result.stdout)
                self.assertIn(
                    str(PLUGIN_DIRECTORY / relative_path),
                    result.stdout,
                )

    def test_rejects_mismatched_plugin_manifest(self) -> None:
        with fixture_repository() as copied_root:
            manifest_path = (
                copied_root / PLUGIN_DIRECTORY / ".codex-plugin" / "plugin.json"
            )
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
            payload["name"] = "wrong-plugin"
            manifest_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("invalid plugin manifest", result.stdout)

    def test_rejects_invalid_plugin_manifest_contract(self) -> None:
        with fixture_repository() as copied_root:
            manifest_path = (
                copied_root / PLUGIN_DIRECTORY / ".codex-plugin" / "plugin.json"
            )
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
            payload["version"] = "v0.2"
            manifest_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("invalid plugin manifest", result.stdout)

    def test_rejects_unsupported_plugin_manifest_field(self) -> None:
        with fixture_repository() as copied_root:
            manifest_path = (
                copied_root / PLUGIN_DIRECTORY / ".codex-plugin" / "plugin.json"
            )
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
            payload["hooks"] = "./hooks.json"
            manifest_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("invalid plugin manifest", result.stdout)

    def test_rejects_invalid_claude_plugin_manifest_contract(self) -> None:
        with fixture_repository() as copied_root:
            manifest_path = (
                copied_root / PLUGIN_DIRECTORY / ".claude-plugin" / "plugin.json"
            )
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
            payload["version"] = "v0.2"
            manifest_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("invalid Claude plugin manifest", result.stdout)

    def test_rejects_unsynchronized_plugin_versions(self) -> None:
        with fixture_repository() as copied_root:
            manifest_path = (
                copied_root / PLUGIN_DIRECTORY / ".claude-plugin" / "plugin.json"
            )
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
            payload["version"] = "0.2.1"
            manifest_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("plugin versions differ", result.stdout)

    def test_rejects_unsynchronized_claude_marketplace_version(self) -> None:
        with fixture_repository() as copied_root:
            marketplace_path = copied_root / ".claude-plugin" / "marketplace.json"
            payload = json.loads(marketplace_path.read_text(encoding="utf-8"))
            payload["plugins"][0]["version"] = "0.2.1"
            marketplace_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("plugin versions differ", result.stdout)

    def test_rejects_non_local_book_anchor(self) -> None:
        with fixture_repository() as copied_root:
            skill_path = copied_root / SKILL_DIRECTORY / "SKILL.md"
            skill_path.write_text(
                skill_path.read_text(encoding="utf-8")
                + "\nLegacy source: `book/chapter1.md:1`.\n",
                encoding="utf-8",
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("non-local source anchor", result.stdout)

    def test_rejects_non_local_book_anchor_in_eval_json(self) -> None:
        with fixture_repository() as copied_root:
            eval_path = copied_root / ACTIVE_BENCHMARK
            payload = json.loads(eval_path.read_text(encoding="utf-8"))
            payload["legacy_anchor"] = "book/*.md:line"
            eval_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("non-local source anchor", result.stdout)

    def test_rejects_out_of_range_local_anchor(self) -> None:
        with fixture_repository() as copied_root:
            skill_path = copied_root / SKILL_DIRECTORY / "SKILL.md"
            skill_path.write_text(
                skill_path.read_text(encoding="utf-8")
                + "\nBroken source: `references/source-book/chapter1.md:999999`.\n",
                encoding="utf-8",
            )
            line_count = len(book_lines(copied_root, "chapter1.md"))

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        # Ссылающийся файл назван: по нему видно, чьё содержимое устарело.
        self.assertIn(
            "source anchor out of range: references/source-book/chapter1.md:999999 "
            f"(file has {line_count} lines; referenced in {SKILL_DIRECTORY}/SKILL.md)",
            result.stdout,
        )

    def test_rejects_broken_markdown_link(self) -> None:
        with fixture_repository() as copied_root:
            readme_path = copied_root / "README.md"
            readme_path.write_text(
                readme_path.read_text(encoding="utf-8")
                + "\n[Broken local link](missing-file.md)\n",
                encoding="utf-8",
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("broken Markdown link", result.stdout)

    def test_ignores_markdown_under_tmp(self) -> None:
        with fixture_repository() as copied_root:
            temporary_markdown = copied_root / ".tmp" / "race.md"
            temporary_markdown.parent.mkdir(parents=True)
            temporary_markdown.write_text(
                "[Transient broken link](missing-file.md)\n",
                encoding="utf-8",
            )

            result = run_validator(copied_root)

        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_rejects_missing_author_attribution(self) -> None:
        with fixture_repository() as copied_root:
            readme_path = copied_root / "README.md"
            readme_path.write_text(
                readme_path.read_text(encoding="utf-8").replace(
                    "https://github.com/bojieli",
                    "https://example.invalid/author",
                ),
                encoding="utf-8",
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("missing attribution", result.stdout)

    def test_rejects_readme_with_stale_book_pins(self) -> None:
        # README называет издание короткими коммитами и каталогом перевода.
        upstream, translation, directory = BOOK_PINS
        for pin in (upstream[:8], translation[:8], directory):
            with self.subTest(pin=pin), fixture_repository() as copied_root:
                readme_path = copied_root / "README.md"
                readme_path.write_text(
                    readme_path.read_text(encoding="utf-8").replace(pin, "stale"),
                    encoding="utf-8",
                )

                result = run_validator(copied_root)

                self.assertIn(f"missing attribution in README.md: {pin}", result.stdout)

    def test_rejects_source_metadata_with_stale_book_pins(self) -> None:
        # Метаданные издания обязаны называть те же коммиты и каталог, по
        # которым собрана вложенная книга и lock-файл.
        for relative_path in (
            Path("NOTICE"),
            Path("SOURCE.json"),
            PLUGIN_DIRECTORY / "NOTICE",
            PLUGIN_DIRECTORY / "SOURCE.json",
        ):
            for pin in BOOK_PINS:
                with (
                    self.subTest(path=str(relative_path), pin=pin),
                    fixture_repository() as copied_root,
                ):
                    path = copied_root / relative_path
                    path.write_text(
                        path.read_text(encoding="utf-8").replace(pin, "stale"),
                        encoding="utf-8",
                    )

                    result = run_validator(copied_root)

                    self.assertIn(
                        f"missing attribution in {relative_path}: {pin}",
                        result.stdout,
                    )

    def test_rejects_invalid_json(self) -> None:
        with fixture_repository() as copied_root:
            (copied_root / ACTIVE_BENCHMARK).write_text("{\n", encoding="utf-8")

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("invalid JSON", result.stdout)

    def test_rejects_invalid_jsonl(self) -> None:
        with fixture_repository() as copied_root:
            trace_path = (
                copied_root
                / PLUGIN_DIRECTORY
                / "evals"
                / "fixtures"
                / "context-loop-trace.jsonl"
            )
            trace_path.write_text("{\n", encoding="utf-8")

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("invalid JSONL", result.stdout)

    def test_rejects_invalid_skill_frontmatter(self) -> None:
        with fixture_repository() as copied_root:
            skill_path = copied_root / SKILL_DIRECTORY / "SKILL.md"
            skill_path.write_text(
                skill_path.read_text(encoding="utf-8").replace(
                    "name: developing-ai-agents",
                    "name: wrong-skill-name",
                    1,
                ),
                encoding="utf-8",
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("invalid SKILL.md frontmatter", result.stdout)

    def write_description(self, root: Path, description: str) -> None:
        skill_path = root / SKILL_DIRECTORY / "SKILL.md"
        text, count = re.subn(
            r"^description: .*$",
            lambda _: f"description: {description}",
            skill_path.read_text(encoding="utf-8"),
            count=1,
            flags=re.MULTILINE,
        )
        self.assertEqual(1, count)
        skill_path.write_text(text, encoding="utf-8")

    def test_rejects_description_over_agent_skills_limit(self) -> None:
        # Спецификация Agent Skills: description не длиннее 1024 символов.
        with fixture_repository() as copied_root:
            self.write_description(copied_root, "a" * 1025)

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("SKILL.md description has 1025 characters", result.stdout)

    def test_rejects_quoted_description(self) -> None:
        with fixture_repository() as copied_root:
            self.write_description(copied_root, '"Use when testing"')

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("пиши description одной простой строкой", result.stdout)

    def test_accepts_description_at_agent_skills_limit(self) -> None:
        with fixture_repository() as copied_root:
            self.write_description(copied_root, "a" * 1024)

            result = run_validator(copied_root)

        self.assertEqual(0, result.returncode, result.stdout)


def skill_md(*frontmatter: str) -> str:
    return "\n".join(["---", "name: developing-ai-agents", *frontmatter, "---", "# X"])


class DescriptionLineTests(unittest.TestCase):
    """description в SKILL.md — одна простая строка YAML.

    Только для такой строки построчный разбор и YAML дают одно значение, и
    только её длину и хеш можно считать без парсера YAML.
    """

    def assert_rejected(self, text: str) -> None:
        errors = description_errors(text)
        self.assertEqual(1, len(errors), errors)
        self.assertIn("пиши description одной простой строкой", errors[0])

    def test_plain_line_passes(self) -> None:
        self.assertEqual([], description_errors(skill_md("description: Use - a b, c")))

    def test_block_scalar_is_rejected(self) -> None:
        self.assert_rejected(skill_md("description: |-", "  " + "a" * 1025))

    def test_quoted_values_are_rejected(self) -> None:
        for value in ('"hello world"', "'hello world'"):
            with self.subTest(value=value):
                self.assert_rejected(skill_md(f"description: {value}"))

    def test_space_before_colon_is_rejected(self) -> None:
        self.assert_rejected(skill_md("description : actual"))
        # Этот вход ловит только проверка начала строки: «: » внутри нет.
        self.assert_rejected(skill_md("description :actual"))

    def test_missing_space_after_colon_is_rejected(self) -> None:
        # Без пробела YAML не разбирает frontmatter вовсе.
        self.assert_rejected(skill_md("description:Use when agents"))

    def test_value_ending_with_colon_is_rejected(self) -> None:
        self.assert_rejected(skill_md("description: Use for:"))

    def test_empty_nested_description_does_not_hide_the_top_level_one(
        self,
    ) -> None:
        # Вложенный пустой description под другим ключом не делает описание
        # пустым ни для одной проверки валидатора.
        text = skill_md("description: Use when x", "metadata:", "  description:")

        self.assertEqual([], description_errors(text))
        self.assertEqual("Use when x", parse_frontmatter(text)["description"])

    def test_comment_after_value_is_rejected(self) -> None:
        self.assert_rejected(skill_md("description: actual # note"))

    def test_colon_space_inside_value_is_rejected(self) -> None:
        self.assert_rejected(skill_md("description: Use for: agents"))

    def test_continuation_line_is_rejected(self) -> None:
        self.assert_rejected(skill_md("description: actual", "  more"))

    def test_continuation_after_blank_line_is_rejected(self) -> None:
        self.assert_rejected(skill_md("description: actual", "", "  more"))

    def test_every_special_first_character_is_rejected(self) -> None:
        for first in "'\"|>&*!%@`[{#?-":
            with self.subTest(first=first):
                self.assert_rejected(skill_md(f"description: {first}value"))

    def test_nested_description_does_not_replace_top_level(self) -> None:
        long = "a" * 1025
        nested_long = skill_md(
            "description: Top", "metadata:", f"  description: {long}"
        )
        top_long = skill_md(f"description: {long}", "metadata:", "  description: x")

        self.assertEqual([], description_errors(nested_long))
        errors = description_errors(top_long)
        self.assertEqual(1, len(errors), errors)
        self.assertIn("has 1025 characters", errors[0])

    def test_missing_top_level_description_is_rejected(self) -> None:
        self.assert_rejected(skill_md("metadata:", "  description: nested"))

    def test_length_is_counted_on_the_value(self) -> None:
        self.assertEqual([], description_errors(skill_md("description: " + "a" * 1024)))
        self.assertIn(
            "has 1025 characters",
            description_errors(skill_md("description: " + "a" * 1025))[0],
        )


class SourceLockTests(unittest.TestCase):
    def write_lock(self, root: Path, lock: dict) -> None:
        (root / LOCK_PATH).write_text(
            json.dumps(lock, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    @staticmethod
    def read_lock(root: Path) -> dict:
        return json.loads((root / LOCK_PATH).read_text(encoding="utf-8"))

    def test_rejects_anchor_missing_from_lock(self) -> None:
        with fixture_repository() as copied_root:
            lock = self.read_lock(copied_root)
            key = next(iter(lock["anchors"]))
            lock["anchors"].pop(key)
            self.write_lock(copied_root, lock)

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn(f"anchor missing from lock: {key}", result.stdout)

    def test_rejects_anchor_drift(self) -> None:
        with fixture_repository() as copied_root:
            lock = self.read_lock(copied_root)
            key = next(iter(lock["anchors"]))
            lock["anchors"][key]["line_sha256"] = "0" * 64
            self.write_lock(copied_root, lock)

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn(f"anchor drift: {key}", result.stdout)

    def test_rejects_missing_lock_file(self) -> None:
        with fixture_repository() as copied_root:
            (copied_root / LOCK_PATH).unlink()

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("source-map.lock.json", result.stdout)

    @staticmethod
    def append_to_skill(root: Path, text: str) -> None:
        skill_path = root / SKILL_DIRECTORY / "SKILL.md"
        skill_path.write_text(
            skill_path.read_text(encoding="utf-8") + text,
            encoding="utf-8",
        )

    def test_rejects_inline_anchor_without_allowlist(self) -> None:
        with fixture_repository() as copied_root:
            line = first_paragraph_line(book_lines(copied_root, "chapter1.md"))
            self.append_to_skill(
                copied_root,
                f"\n\nПроверка: `references/source-book/chapter1.md:{line}`.\n",
            )
            build_lock(copied_root)

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn(f"anchor is not a heading: chapter1.md:{line}", result.stdout)

    def test_rejects_anchor_on_hash_comment_inside_code_block(self) -> None:
        # В главе 2 блок кода содержит комментарии «# …»; это не заголовки.
        with fixture_repository() as copied_root:
            comment = first_code_line(book_lines(copied_root, "chapter2.md"), "# ")
            self.append_to_skill(
                copied_root,
                f"\n\nКомментарий: `references/source-book/chapter2.md:{comment}`.\n",
            )
            build_lock(copied_root)
            lock = self.read_lock(copied_root)

            result = run_validator(copied_root)

        self.assertEqual("inline", lock["anchors"][f"chapter2.md:{comment}"]["kind"])
        self.assertNotEqual(0, result.returncode)
        self.assertIn(f"anchor is not a heading: chapter2.md:{comment}", result.stdout)

    @staticmethod
    def first_note_line(root: Path) -> int:
        """Номер строки первой пометки «Уточнение русского издания» в главе 8."""
        lines = book_lines(root, "chapter8.md")
        return next(
            number
            for number in range(1, len(lines) + 1)
            if anchor_kind(lines, number) == "note"
        )

    def test_accepts_anchor_on_editorial_note_line(self) -> None:
        with fixture_repository() as copied_root:
            note_line = self.first_note_line(copied_root)
            self.append_to_skill(
                copied_root,
                f"\n\nПометка: `references/source-book/chapter8.md:{note_line}`.\n",
            )
            build_lock(copied_root)
            lock = self.read_lock(copied_root)

            result = run_validator(copied_root)

        self.assertEqual("note", lock["anchors"][f"chapter8.md:{note_line}"]["kind"])
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    @classmethod
    def paragraph_before_note(cls, root: Path) -> int:
        """Номер обычного абзаца, ближайшего к первой пометке главы 8."""
        lines = book_lines(root, "chapter8.md")
        note_line = cls.first_note_line(root)
        return next(
            number
            for number in range(note_line - 1, 0, -1)
            if lines[number - 1].strip() and anchor_kind(lines, number) == "inline"
        )

    def append_anchor_and_build_lock(self, root: Path, line: int) -> None:
        self.append_to_skill(
            root,
            f"\n\nАбзац: `references/source-book/chapter8.md:{line}`.\n",
        )
        build_lock(root)

    def test_rejects_paragraph_next_to_editorial_note(self) -> None:
        with fixture_repository() as copied_root:
            line = self.paragraph_before_note(copied_root)
            self.append_anchor_and_build_lock(copied_root, line)

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn(f"anchor is not a heading: chapter8.md:{line}", result.stdout)

    def test_rejects_forged_anchor_kind_in_lock(self) -> None:
        with fixture_repository() as copied_root:
            line = self.paragraph_before_note(copied_root)
            self.append_anchor_and_build_lock(copied_root, line)
            lock = self.read_lock(copied_root)
            lock["anchors"][f"chapter8.md:{line}"]["kind"] = "note"
            self.write_lock(copied_root, lock)

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn(f"anchor kind mismatch: chapter8.md:{line}", result.stdout)

    def allow_paragraph(self, root: Path, **overrides: object) -> str:
        """Сослаться на абзац книги и разрешить его в allowed_inline.

        Запись получает причину и хеш строки из lock; ``overrides`` заменяет
        поля записи, а значение ``None`` убирает поле. Возвращает ключ якоря.
        """
        line = first_paragraph_line(book_lines(root, "chapter1.md"))
        key = f"chapter1.md:{line}"
        self.append_to_skill(
            root,
            f"\n\nПроверка: `references/source-book/chapter1.md:{line}`.\n",
        )
        build_lock(root)
        lock = self.read_lock(root)
        entry: dict[str, object] = {
            "anchor": key,
            "reason": "формула вводится в абзаце",
            "line_sha256": lock["anchors"][key]["line_sha256"],
        }
        for field, value in overrides.items():
            if value is None:
                entry.pop(field, None)
            else:
                entry[field] = value
        lock["allowed_inline"] = [entry]
        self.write_lock(root, lock)
        return key

    def test_accepts_inline_anchor_listed_in_allowlist(self) -> None:
        with fixture_repository() as copied_root:
            self.allow_paragraph(copied_root)

            result = run_validator(copied_root)

        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_rejects_allowlist_entry_without_line_hash(self) -> None:
        # Без хеша разрешение привязано к номеру, а не к абзацу: после сдвига
        # книги оно молча перешло бы на другой текст.
        with fixture_repository() as copied_root:
            key = self.allow_paragraph(copied_root, line_sha256=None)

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn(
            f"allowed_inline entry does not match the book line: {key}", result.stdout
        )

    def test_rejects_allowlist_entry_when_both_hashes_are_missing(self) -> None:
        # Два отсутствующих или одинаково негодных хеша не должны считаться
        # совпавшими: запись обязана нести настоящий sha256 строки.
        for digest in (None, "", "x"):
            with self.subTest(digest=digest), fixture_repository() as copied_root:
                key = self.allow_paragraph(copied_root, line_sha256=digest)
                lock = self.read_lock(copied_root)
                if digest is None:
                    lock["anchors"][key].pop("line_sha256")
                else:
                    lock["anchors"][key]["line_sha256"] = digest
                self.write_lock(copied_root, lock)

                result = run_validator(copied_root)

                self.assertNotEqual(0, result.returncode)
                self.assertIn(
                    f"allowed_inline entry does not match the book line: {key}",
                    result.stdout,
                )

    def test_rejects_allowlist_entry_bound_to_another_line(self) -> None:
        with fixture_repository() as copied_root:
            key = self.allow_paragraph(copied_root, line_sha256="0" * 64)

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn(
            f"allowed_inline entry does not match the book line: {key}", result.stdout
        )

    def test_rejects_allowlist_entry_without_reason(self) -> None:
        for reason in (None, "", "   "):
            with self.subTest(reason=reason), fixture_repository() as copied_root:
                key = self.allow_paragraph(copied_root, reason=reason)

                result = run_validator(copied_root)

                self.assertNotEqual(0, result.returncode)
                self.assertIn(
                    f"allowed_inline entry needs a reason: {key}", result.stdout
                )

    def test_rejects_allowlist_that_is_not_a_list(self) -> None:
        with fixture_repository() as copied_root:
            lock = self.read_lock(copied_root)
            for value in ({}, "chapter1.md:5"):
                with self.subTest(value=value):
                    lock["allowed_inline"] = value
                    self.write_lock(copied_root, lock)

                    result = run_validator(copied_root)

                    self.assertNotEqual(0, result.returncode)
                    self.assertIn(
                        "invalid lock: allowed_inline must be a list", result.stdout
                    )

    def test_rejects_allowlist_entry_for_unknown_anchor_without_reading_files(
        self,
    ) -> None:
        # Разрешение действует только на якорь из lock: ключ не превращается в
        # путь, поэтому чужой файл, абсолютный путь или странный номер строки
        # дают ошибку, а не чтение файла или падение.
        readme = ROOT / "README.md"
        readme_hash = hashlib.sha256(
            readme.read_text(encoding="utf-8").splitlines()[0].encode("utf-8")
        ).hexdigest()
        with fixture_repository() as copied_root:
            lock = self.read_lock(copied_root)
            for anchor, digest in (
                (f"{readme}:1", readme_hash),
                ("chapter1.md:²", "0" * 64),
                ("../../README.md:1", readme_hash),
            ):
                with self.subTest(anchor=anchor):
                    lock["allowed_inline"] = [
                        {"anchor": anchor, "reason": "проверка", "line_sha256": digest}
                    ]
                    self.write_lock(copied_root, lock)

                    result = run_validator(copied_root)

                    self.assertNotIn("Traceback", result.stderr)
                    self.assertNotEqual(0, result.returncode)
                    self.assertIn(
                        f"allowed_inline entry does not match the book line: {anchor}",
                        result.stdout,
                    )

    def test_rejects_malformed_allowlist_entry_without_crashing(self) -> None:
        # Список в поле anchor раньше ронял валидатор на построении множества.
        with fixture_repository() as copied_root:
            lock = self.read_lock(copied_root)
            for entry in (["chapter1.md:5"], {"anchor": []}, {"anchor": 5}):
                with self.subTest(entry=entry):
                    lock["allowed_inline"] = [entry]
                    self.write_lock(copied_root, lock)

                    result = run_validator(copied_root)

                    self.assertNotIn("Traceback", result.stderr)
                    self.assertNotEqual(0, result.returncode)
                    self.assertIn("invalid allowed_inline entry", result.stdout)

    def test_rejects_anchor_range_beyond_file(self) -> None:
        with fixture_repository() as copied_root:
            playbook_path = copied_root / FIXTURE_PLAYBOOK
            playbook_path.write_text(
                playbook_path.read_text(encoding="utf-8")
                + "\n\nИсточник: `references/source-book/chapter1.md:3-99999`.\n",
                encoding="utf-8",
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("source anchor out of range", result.stdout)


class ChapterQuoteTests(unittest.TestCase):
    """Цитаты проверяются в конспекте фикстуры — образце главы 7."""

    @staticmethod
    def section_start(root: Path) -> int:
        """Первый раздел ``##`` главы 7; образец ссылается на него, он есть в lock."""
        return next(
            number
            for number, line in enumerate(book_lines(root, "chapter7.md"), start=1)
            if line.startswith("## ")
        )

    def append_quote(self, root: Path, quote: str) -> None:
        start = self.section_start(root)
        path = root / FIXTURE_CHAPTER
        path.write_text(
            path.read_text(encoding="utf-8")
            + f"\n> «{quote}» — `references/source-book/chapter7.md:{start}`\n",
            encoding="utf-8",
        )

    def test_rejects_quote_absent_from_anchor_section(self) -> None:
        with fixture_repository() as copied_root:
            self.append_quote(copied_root, "этой фразы нет ни в одной секции книги")

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("quote not found in anchor section", result.stdout)

    def test_accepts_quote_present_in_anchor_section(self) -> None:
        with fixture_repository() as copied_root:
            lines = book_lines(copied_root, "chapter7.md")
            start = self.section_start(copied_root)
            paragraph = next(line.strip() for line in lines[start:] if line.strip())
            self.append_quote(copied_root, paragraph[:60])

            result = run_validator(copied_root)

        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_checks_quote_containing_nested_guillemets(self) -> None:
        with fixture_repository() as copied_root:
            self.append_quote(
                copied_root,
                "эта цитата содержит «вложенные» кавычки и в книге отсутствует",
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("quote not found in anchor section", result.stdout)

    def test_rejects_chapter_summary_without_quotes(self) -> None:
        with fixture_repository() as copied_root:
            (copied_root / FIXTURE_CHAPTER).write_text(
                "# Глава 7\n\nБез цитат.\n", encoding="utf-8"
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("chapter summary without verified quotes", result.stdout)

    def test_rejects_quote_line_that_does_not_parse(self) -> None:
        with fixture_repository() as copied_root:
            path = copied_root / FIXTURE_CHAPTER
            path.write_text(
                path.read_text(encoding="utf-8")
                + "\n> «цитата без ссылки на источник»\n",
                encoding="utf-8",
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("unparsed chapter quote", result.stdout)

    def test_rejects_quote_taken_from_a_neighbouring_section(self) -> None:
        with fixture_repository() as copied_root:
            lines = book_lines(copied_root, "chapter7.md")
            start = self.section_start(copied_root)
            next_heading = next(
                number
                for number in range(start + 1, len(lines) + 1)
                if lines[number - 1].startswith("#")
            )
            foreign = next(
                line.strip()
                for line in lines[next_heading:]
                if len(line.strip()) > 40 and not line.startswith("#")
            )
            self.append_quote(copied_root, foreign[:60])

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("quote not found in anchor section", result.stdout)

    def test_accepts_quote_after_code_block_with_hash_comment(self) -> None:
        # Раздел главы 2 с примером кода: комментарий «# …» внутри блока не
        # обрывает раздел, и абзац после блока остаётся в разделе.
        with fixture_repository() as copied_root:
            lines = book_lines(copied_root, "chapter2.md")
            code_lines = set(code_block_lines(lines))
            comment = first_code_line(lines, "# ")
            heading = next(
                number
                for number in range(comment - 1, 0, -1)
                if lines[number - 1].startswith("#") and number not in code_lines
            )
            closing = next(
                number
                for number in range(comment + 1, len(lines) + 1)
                if lines[number - 1].startswith("```")
            )
            paragraph = next(line.strip() for line in lines[closing:] if line.strip())
            path = copied_root / FIXTURE_CHAPTER
            path.write_text(
                path.read_text(encoding="utf-8") + f"\n> «{paragraph[:60]}» — "
                f"`references/source-book/chapter2.md:{heading}`\n",
                encoding="utf-8",
            )
            build_lock(copied_root)

            result = run_validator(copied_root)

        self.assertEqual(0, result.returncode, result.stdout + result.stderr)


class SectionTitleTests(unittest.TestCase):
    """Запись конспекта и строка «Раздел» под ней указывают на один раздел книги.

    Каждый отрицательный тест проверяет диагностику ``section title mismatch``:
    обычный сдвиг строк при неизменном lock-файле ловит хеш, а эта проверка
    нужна для случая, когда lock уже пересобран по новой книге.
    """

    CHAPTER7_REFERENCE = re.compile(r"references/source-book/chapter7\.md:(\d+)")

    @staticmethod
    def chapter_lines(root: Path) -> list[str]:
        return (root / FIXTURE_CHAPTER).read_text(encoding="utf-8").splitlines()

    @staticmethod
    def write_chapter(root: Path, lines: list[str]) -> None:
        (root / FIXTURE_CHAPTER).write_text("\n".join(lines) + "\n", encoding="utf-8")

    @classmethod
    def entry_with_subsections(cls, lines: list[str]) -> tuple[int, str, int, int]:
        """Первая запись со строкой «Раздел» и подразделами.

        Возвращает номер строки «Раздел» в конспекте (с нуля), заголовок записи,
        номер строки раздела и номер строки первого подраздела в книге.
        """
        title = ""
        for index, line in enumerate(lines):
            if line.startswith("## "):
                title = line.removeprefix("## ")
            numbers = cls.CHAPTER7_REFERENCE.findall(line)
            if line.startswith("Раздел: ") and len(numbers) >= 2:
                return index, title, int(numbers[0]), int(numbers[1])
        raise AssertionError("fixture has no section line with subsections")

    @staticmethod
    def source_line_index(lines: list[str]) -> int:
        return next(
            index for index, line in enumerate(lines) if line.startswith("Источник: ")
        )

    @staticmethod
    def intro_section_index(lines: list[str]) -> int:
        heading = lines.index("## Вступление главы")
        return next(
            index
            for index in range(heading + 1, len(lines))
            if lines[index].startswith("Раздел: ")
        )

    @staticmethod
    def errors(stdout: str) -> list[str]:
        return [line for line in stdout.splitlines() if line.startswith("ERROR: ")]

    @staticmethod
    def entries_without_section_line(lines: list[str]) -> list[str]:
        entries: list[tuple[str, bool]] = []
        for line in lines:
            if re.match(r"#{2,3} ", line):
                entries.append((line.lstrip("#").strip(), False))
            elif line.startswith("Раздел: ") and entries:
                entries[-1] = (entries[-1][0], True)
        return [title for title, has_section in entries if not has_section]

    def test_sample_summary_passes_the_check(self) -> None:
        with fixture_repository() as copied_root:
            lines = self.chapter_lines(copied_root)
            section_lines = [
                line
                for line in lines
                if line.startswith("Раздел: `references/source-book/")
            ]

            result = run_validator(copied_root)

        # В образце 31 запись; без строки «Раздел» — только две служебные.
        self.assertEqual(29, len(section_lines))
        # Первая ссылка каждой строки «Раздел» ведёт в файл из «Источник:».
        self.assertEqual(
            {"references/source-book/chapter7.md"},
            {line.split("`")[1].rsplit(":", 1)[0] for line in section_lines},
        )
        self.assertEqual(
            ["Что решает глава", "Связи"], self.entries_without_section_line(lines)
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_rejects_entry_without_section_line(self) -> None:
        with fixture_repository() as copied_root:
            lines = self.chapter_lines(copied_root)
            index, title, _, _ = self.entry_with_subsections(lines)
            heading = lines.index(f"## {title}")
            del lines[index]
            self.write_chapter(copied_root, lines)

            result = run_validator(copied_root)

        expected = (
            f"ERROR: missing section line: {FIXTURE_CHAPTER}:{heading + 1}: "
            f'entry "{title}" has no line '
            "Раздел: `references/source-book/<file>.md:N`"
        )
        self.assertEqual([expected], self.errors(result.stdout))

    def test_rejects_last_entry_without_section_line(self) -> None:
        with fixture_repository() as copied_root:
            lines = self.chapter_lines(copied_root)
            lines += ["", "### Запись в конце файла", "", "Текст без ссылки."]
            self.write_chapter(copied_root, lines)

            result = run_validator(copied_root)

        self.assertIn(
            f"missing section line: {FIXTURE_CHAPTER}:{len(lines) - 2}: "
            'entry "Запись в конце файла"',
            result.stdout,
        )

    def test_rejects_entry_heading_that_differs_from_book_heading(self) -> None:
        with fixture_repository() as copied_root:
            lines = self.chapter_lines(copied_root)
            index, title, start, _ = self.entry_with_subsections(lines)
            heading = lines.index(f"## {title}")
            lines[heading] = f"## {title} (изменено)"
            self.write_chapter(copied_root, lines)

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        expected = (
            f"ERROR: section title mismatch: {FIXTURE_CHAPTER}:{index + 1}: "
            f'entry "{title} (изменено)" points at '
            f'references/source-book/chapter7.md:{start} "{title}"'
        )
        self.assertEqual([expected], self.errors(result.stdout))

    def test_rejects_section_line_pointing_at_another_heading(self) -> None:
        with fixture_repository() as copied_root:
            lines = self.chapter_lines(copied_root)
            index, title, start, subsection = self.entry_with_subsections(lines)
            lines[index] = lines[index].replace(
                f"chapter7.md:{start}`", f"chapter7.md:{subsection}`", 1
            )
            self.write_chapter(copied_root, lines)

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        errors = self.errors(result.stdout)
        self.assertEqual(1, len(errors), result.stdout)
        self.assertIn(
            f'section title mismatch: {FIXTURE_CHAPTER}:{index + 1}: entry "{title}" '
            f"points at references/source-book/chapter7.md:{subsection}",
            errors[0],
        )

    def test_rejects_summary_after_book_shift_with_rebuilt_lock(self) -> None:
        with fixture_repository() as copied_root:
            book_path = copied_root / SOURCE_BOOK_DIRECTORY / "chapter7.md"
            lines = book_path.read_text(encoding="utf-8").splitlines(keepends=True)
            book_path.write_text(
                lines[0] + "Новый абзац в начале главы.\n" + "".join(lines[1:]),
                encoding="utf-8",
            )
            build_lock(copied_root)

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertNotIn("anchor drift", result.stdout)
        self.assertIn("section title mismatch", result.stdout)

    def test_chapter_intro_must_point_at_chapter_heading(self) -> None:
        with fixture_repository() as copied_root:
            lines = self.chapter_lines(copied_root)
            index = self.intro_section_index(lines)
            _, _, section, _ = self.entry_with_subsections(lines)
            lines[index] = self.CHAPTER7_REFERENCE.sub(
                f"references/source-book/chapter7.md:{section}", lines[index], count=1
            )
            self.write_chapter(copied_root, lines)

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn(
            f"section title mismatch: {FIXTURE_CHAPTER}:{index + 1}: entry "
            '"Вступление главы" must point at the chapter heading '
            "references/source-book/chapter7.md:3, "
            f"references/source-book/chapter7.md:{section} is ",
            result.stdout,
        )

    @classmethod
    def cite_chapter2(cls, lines: list[str], book: list[str]) -> None:
        """Перевести шапку «Источник» конспекта на главу 2."""
        chapter_heading = next(
            number for number, line in enumerate(book, start=1) if line.startswith("# ")
        )
        source = cls.source_line_index(lines)
        lines[source] = cls.CHAPTER7_REFERENCE.sub(
            f"references/source-book/chapter2.md:{chapter_heading}",
            lines[source],
            count=1,
        )

    def test_chapter_intro_rejects_hash_line_inside_code_block(self) -> None:
        # В главе 2 после заголовка главы есть строки «# …» — комментарии в
        # блоках кода; это не заголовки, и вступление на них ссылаться не может.
        with fixture_repository() as copied_root:
            book = book_lines(copied_root, "chapter2.md")
            code_comment = first_code_line(book, "# ")
            lines = self.chapter_lines(copied_root)
            self.cite_chapter2(lines, book)
            index = self.intro_section_index(lines)
            lines[index] = self.CHAPTER7_REFERENCE.sub(
                f"references/source-book/chapter2.md:{code_comment}",
                lines[index],
                count=1,
            )
            self.write_chapter(copied_root, lines)
            build_lock(copied_root)

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn(
            f"section title mismatch: {FIXTURE_CHAPTER}:{index + 1}: "
            f"references/source-book/chapter2.md:{code_comment} is not a heading",
            result.stdout,
        )

    def test_rejects_entry_pointing_at_heading_inside_code_block(self) -> None:
        # В главе 2 блок кода показывает промпт с разметкой «## …»; запись
        # конспекта с тем же текстом заголовка на эту строку ссылаться не может.
        with fixture_repository() as copied_root:
            book = book_lines(copied_root, "chapter2.md")
            code_heading = first_code_line(book, "## ")
            title = book[code_heading - 1].removeprefix("## ")
            lines = self.chapter_lines(copied_root)
            self.cite_chapter2(lines, book)
            lines += [
                "",
                f"### {title}",
                "",
                f"Раздел: `references/source-book/chapter2.md:{code_heading}`",
            ]
            self.write_chapter(copied_root, lines)
            build_lock(copied_root)

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn(
            f"section title mismatch: {FIXTURE_CHAPTER}:{len(lines)}: "
            f"references/source-book/chapter2.md:{code_heading} is not a heading",
            result.stdout,
        )

    def test_chapter_heading_skips_hash_line_inside_code_block(self) -> None:
        book = ["```bash", "# установка зависимостей", "```", "", "# Глава 9"]

        self.assertEqual(5, chapter_heading_line(book))

    def test_chapter_intro_must_cite_the_summary_source_file(self) -> None:
        # Заголовок другой главы — тоже первая строка «#» своего файла, но
        # конспект главы 7 по шапке «Источник:» пересказывает chapter7.md.
        with fixture_repository() as copied_root:
            lines = self.chapter_lines(copied_root)
            index = self.intro_section_index(lines)
            lines[index] = self.CHAPTER7_REFERENCE.sub(
                "references/source-book/chapter6.md:3", lines[index], count=1
            )
            self.write_chapter(copied_root, lines)
            build_lock(copied_root)

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertEqual(
            [
                (
                    "ERROR: section line points outside the summary's book file: "
                    f"{FIXTURE_CHAPTER}:{index + 1}: "
                    "references/source-book/chapter6.md:3 is not in "
                    "references/source-book/chapter7.md"
                )
            ],
            self.errors(result.stdout),
        )

    def test_rejects_entry_pointing_into_another_book_file(self) -> None:
        with fixture_repository() as copied_root:
            other_section = next(
                number
                for number, line in enumerate(
                    book_lines(copied_root, "chapter6.md"), start=1
                )
                if line.startswith("## ")
            )
            lines = self.chapter_lines(copied_root)
            index, _, start, _ = self.entry_with_subsections(lines)
            lines[index] = lines[index].replace(
                f"chapter7.md:{start}`", f"chapter6.md:{other_section}`", 1
            )
            self.write_chapter(copied_root, lines)
            build_lock(copied_root)

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertEqual(
            [
                (
                    "ERROR: section line points outside the summary's book file: "
                    f"{FIXTURE_CHAPTER}:{index + 1}: "
                    f"references/source-book/chapter6.md:{other_section} is not in "
                    "references/source-book/chapter7.md"
                )
            ],
            self.errors(result.stdout),
        )

    def test_rejects_summary_header_without_source_line(self) -> None:
        variants = {
            "removed": None,
            "unparsed": "Источник: глава 7, русское издание 3.1.",
        }
        for name, replacement in variants.items():
            with self.subTest(variant=name), fixture_repository() as copied_root:
                lines = self.chapter_lines(copied_root)
                source = self.source_line_index(lines)
                if replacement is None:
                    del lines[source]
                else:
                    lines[source] = replacement
                self.write_chapter(copied_root, lines)

                result = run_validator(copied_root)

                self.assertEqual(
                    [
                        (
                            f"ERROR: missing source line: {FIXTURE_CHAPTER}: the header "
                            "before the first entry has no line "
                            "Источник: `references/source-book/<file>.md:N`"
                        )
                    ],
                    self.errors(result.stdout),
                )

    def test_ignores_heading_attributes_and_extra_spaces(self) -> None:
        # Атрибут {.unnumbered} в заголовке книги и лишние пробелы в заголовке
        # записи не мешают совпадению.
        with fixture_repository() as copied_root:
            lines = self.chapter_lines(copied_root)
            _, title, start, _ = self.entry_with_subsections(lines)
            book_path = copied_root / SOURCE_BOOK_DIRECTORY / "chapter7.md"
            book = book_path.read_text(encoding="utf-8").splitlines(keepends=True)
            book[start - 1] = book[start - 1].rstrip("\n") + " {.unnumbered}\n"
            book_path.write_text("".join(book), encoding="utf-8")
            heading = lines.index(f"## {title}")
            lines[heading] = "##   " + "   ".join(title.split(" "))
            self.write_chapter(copied_root, lines)
            build_lock(copied_root)

            result = run_validator(copied_root)

        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_rejects_section_line_without_entry_heading(self) -> None:
        with fixture_repository() as copied_root:
            lines = self.chapter_lines(copied_root)
            lines.insert(1, "Раздел: `references/source-book/chapter7.md:3`.")
            self.write_chapter(copied_root, lines)

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn(
            f"section title mismatch: {FIXTURE_CHAPTER}:2: "
            "no entry heading (## or ###) above the section line",
            result.stdout,
        )

    def test_rejects_section_line_pointing_at_paragraph(self) -> None:
        with fixture_repository() as copied_root:
            paragraph = first_paragraph_line(book_lines(copied_root, "chapter7.md"))
            lines = self.chapter_lines(copied_root)
            index, _, start, _ = self.entry_with_subsections(lines)
            lines[index] = lines[index].replace(
                f"chapter7.md:{start}`", f"chapter7.md:{paragraph}`", 1
            )
            self.write_chapter(copied_root, lines)
            build_lock(copied_root)

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn(
            f"section title mismatch: {FIXTURE_CHAPTER}:{index + 1}: "
            f"references/source-book/chapter7.md:{paragraph} is not a heading",
            result.stdout,
        )

    def test_rejects_unparsed_section_lines(self) -> None:
        # Строка «Раздел» не того формата иначе молча выпала бы из сверки.
        variants = (
            "**Раздел:** `references/source-book/chapter7.md:{start}`.",
            "Раздел: references/source-book/chapter7.md:{start}.",
            "- Раздел: `references/source-book/chapter7.md:{start}`.",
            "Раздел: `references/chapters/ch02-context-engineering.md`.",
        )
        for variant in variants:
            with self.subTest(variant=variant), fixture_repository() as copied_root:
                lines = self.chapter_lines(copied_root)
                index, _, start, _ = self.entry_with_subsections(lines)
                lines[index] = variant.format(start=start)
                self.write_chapter(copied_root, lines)

                result = run_validator(copied_root)

                self.assertNotEqual(0, result.returncode)
                self.assertIn(
                    f"unparsed section line: {FIXTURE_CHAPTER}:{index + 1}; "
                    "expected format: Раздел: "
                    "`references/source-book/<file>.md:N`",
                    result.stdout,
                )

    def test_section_marker_ignores_ordinary_words(self) -> None:
        with fixture_repository() as copied_root:
            lines = self.chapter_lines(copied_root)
            index, _, _, _ = self.entry_with_subsections(lines)
            lines[index + 1 : index + 1] = [
                "",
                "Разделение ответственности между агентами.",
                "",
                "**Разделение масштабов.** Текст абзаца.",
                "",
                "Раздел 7.3 описывает среду оценки.",
                "",
                "Раздельные проверки состояния и ответа.",
            ]
            self.write_chapter(copied_root, lines)

            result = run_validator(copied_root)

        self.assertEqual(0, result.returncode, result.stdout + result.stderr)


class SkillRoutingTests(unittest.TestCase):
    @staticmethod
    def skill_path(root: Path) -> Path:
        return root / SKILL_DIRECTORY / "SKILL.md"

    def test_rejects_reference_file_missing_from_skill(self) -> None:
        with fixture_repository() as copied_root:
            orphan_path = (
                copied_root / SKILL_DIRECTORY / "references" / "orphan-note.md"
            )
            orphan_path.write_text("# Осиротевший файл\n", encoding="utf-8")

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("reference file not listed in SKILL.md", result.stdout)
        self.assertIn("orphan-note.md", result.stdout)

    def test_rejects_skill_listing_missing_reference(self) -> None:
        with fixture_repository() as copied_root:
            path = self.skill_path(copied_root)
            path.write_text(
                path.read_text(encoding="utf-8")
                + "\n- `references/playbooks/nonexistent.md`\n",
                encoding="utf-8",
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("SKILL.md lists missing reference file", result.stdout)

    def test_rejects_oversized_skill_document(self) -> None:
        with fixture_repository() as copied_root:
            path = self.skill_path(copied_root)
            path.write_text(
                path.read_text(encoding="utf-8") + "строка\n" * 400,
                encoding="utf-8",
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("SKILL.md exceeds", result.stdout)


class BenchmarkCoverageTests(unittest.TestCase):
    def test_rejects_playbook_without_benchmark_coverage(self) -> None:
        with fixture_repository() as copied_root:
            new_playbook = (
                copied_root
                / SKILL_DIRECTORY
                / "references"
                / "playbooks"
                / "uncovered.md"
            )
            new_playbook.write_text("# Новый playbook\n", encoding="utf-8")
            skill_path = copied_root / SKILL_DIRECTORY / "SKILL.md"
            skill_path.write_text(
                skill_path.read_text(encoding="utf-8")
                + "\n- [uncovered](references/playbooks/uncovered.md)\n",
                encoding="utf-8",
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("insufficient benchmark coverage", result.stdout)

    def test_rejects_benchmark_pointing_at_missing_file(self) -> None:
        with fixture_repository() as copied_root:
            path = copied_root / ACTIVE_BENCHMARK
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["evals"][0]["covers"].append("references/playbooks/ghost.md")
            path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("benchmark covers a missing file", result.stdout)

    @staticmethod
    def rewrite_benchmark(root: Path, scenarios: list[dict]) -> None:
        path = root / ACTIVE_BENCHMARK
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["evals"] = scenarios
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    def test_rejects_path_repeated_within_one_scenario(self) -> None:
        with fixture_repository() as copied_root:
            self.rewrite_benchmark(
                copied_root,
                [
                    {"name": "first", "covers": [PLAYBOOK_KEY, TEMPLATE_KEY]},
                    {"name": "second", "covers": [PLAYBOOK_KEY, PLAYBOOK_KEY]},
                ],
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn(
            f"benchmark scenario covers a file twice: {PLAYBOOK_KEY} (scenario second)",
            result.stdout,
        )

    def test_counts_distinct_scenarios_not_occurrences(self) -> None:
        # Один сценарий, дважды перечисливший плейбук, — это один сценарий:
        # минимум в два сценария он не выполняет.
        with fixture_repository() as copied_root:
            self.rewrite_benchmark(
                copied_root,
                [
                    {
                        "name": "only",
                        "covers": [PLAYBOOK_KEY, TEMPLATE_KEY, PLAYBOOK_KEY],
                    }
                ],
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn(
            f"insufficient benchmark coverage: {PLAYBOOK_KEY} "
            "covered by 1 scenarios, need 2",
            result.stdout,
        )

    def test_rejects_duplicate_scenario_name(self) -> None:
        # Имя сценария связывает оценки и замеры со сценарием: повтор имени
        # смешал бы результаты двух разных сценариев.
        with fixture_repository() as copied_root:
            self.rewrite_benchmark(
                copied_root,
                [
                    {"name": "same", "covers": [PLAYBOOK_KEY, TEMPLATE_KEY]},
                    {"name": "same", "covers": [PLAYBOOK_KEY]},
                ],
            )

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("duplicate benchmark scenario name: same", result.stdout)

    def test_accepts_fixture_coverage_at_the_minimums(self) -> None:
        with fixture_repository() as copied_root:
            payload = json.loads(
                (copied_root / ACTIVE_BENCHMARK).read_text(encoding="utf-8")
            )

            result = run_validator(copied_root)

        scenarios_by_key = {
            key: sum(key in scenario["covers"] for scenario in payload["evals"])
            for key in (PLAYBOOK_KEY, TEMPLATE_KEY)
        }
        self.assertEqual({PLAYBOOK_KEY: 2, TEMPLATE_KEY: 1}, scenarios_by_key)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()


class SkillFirstLineTests(unittest.TestCase):
    """Первая строка тела SKILL.md велит дочитать файл до конца.

    В Codex модели gpt-6.x сами читают SKILL.md и часто ограничиваются
    `head`, `rg` или обрезанным `cat` (01.12.2026, журналы ~/.codex/sessions;
    правило openai/codex#16479 в их промпты не попало). Строку видно даже при
    чтении начала файла; число токенов держится в шаге с размером файла.
    """

    def test_skill_says_on_its_first_line_to_be_read_whole(self) -> None:
        path = ROOT / SKILL_DIRECTORY / "SKILL.md"
        text = path.read_text(encoding="utf-8")
        body = text.split("---", 2)[2]
        first = body.lstrip("\n").split("\n", 1)[0]
        found = re.match(
            r"Read this whole file before you act - about (\d+) tokens\. ", first
        )
        self.assertIsNotNone(found, first)
        assert found is not None
        size = len(path.read_bytes()) // 4
        self.assertLessEqual(size, int(found.group(1)))
        self.assertLessEqual(int(found.group(1)), size + 1000)
        self.assertTrue(
            first.startswith(
                found.group(0)
                + "Unless the whole file is already in your context, use `cat`"
            ),
            first,
        )
        self.assertIn("if the output is cut, read the rest in parts", first)
        self.assertIn("never stop at `head`, `rg` or a few lines", first)
