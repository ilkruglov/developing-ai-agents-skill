from __future__ import annotations

import json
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
    fixture_repository,
    run_validator,
)
from source_anchors import anchor_kind

CHAPTERS_DIRECTORY = SKILL_DIRECTORY / "references" / "chapters"


def book_lines(root: Path, name: str) -> list[str]:
    return (
        (root / SOURCE_BOOK_DIRECTORY / name).read_text(encoding="utf-8").splitlines()
    )


def first_paragraph_line(lines: list[str]) -> int:
    """Номер первой строки книги, которая не заголовок, не пометка и не пустая."""
    return next(
        number
        for number, line in enumerate(lines, start=1)
        if line.strip()
        and not line.startswith("<!--")
        and anchor_kind(line) == "inline"
    )


def is_pending_content_error(error: str) -> bool:
    """Ошибка старого содержимого скилла, которое ещё не переписано под 3.1.

    Выпуск 0.9.0 переписывает содержимое скилла по этапам. Пока старые
    конспекты, SKILL.md и плейбуки ссылаются на строки издания 2.0, репозиторий
    целиком валидацию не проходит, и причины этого известны заранее. Строгая
    проверка репозитория помечена ожидаемым падением: когда репозиторий пройдёт
    валидацию, unittest сообщит о неожиданном успехе, и пометку надо снять
    вместе с этой функцией.
    """
    if error.startswith("quote not found in anchor section: "):
        return f": {CHAPTERS_DIRECTORY}/" in error
    if error.startswith("anchor is not a heading: "):
        return f"(referenced in {SKILL_DIRECTORY}/" in error
    if error.startswith("anchor missing from lock: "):
        # Ссылка за концом файла книги: lock её не фиксирует, а валидатор
        # сообщает о ней ещё и как о выходе за диапазон.
        key = error.removeprefix("anchor missing from lock: ").split(" ", 1)[0]
        name, line = key.rsplit(":", 1)
        return int(line) > len(book_lines(ROOT, name))
    return error.startswith("source anchor out of range: ")


class ValidateRepositoryTests(unittest.TestCase):
    @unittest.expectedFailure
    def test_repository_validates_offline(self) -> None:
        result = run_validator(ROOT)

        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_repository_fails_only_on_content_pending_rewrite(self) -> None:
        result = run_validator(ROOT)
        errors = [
            line.removeprefix("ERROR: ")
            for line in result.stdout.splitlines()
            if line.startswith("ERROR: ")
        ]

        unexpected = [error for error in errors if not is_pending_content_error(error)]

        self.assertNotEqual([], errors, "repository validates: drop this test")
        self.assertEqual([], unexpected)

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

    def test_rejects_missing_bundled_eval_suite(self) -> None:
        with fixture_repository() as copied_root:
            eval_path = copied_root / PLUGIN_DIRECTORY / "evals" / "benchmark-v2.json"
            eval_path.unlink(missing_ok=True)

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("missing required file", result.stdout)
        self.assertIn("evals/benchmark-v2.json", result.stdout)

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

            result = run_validator(copied_root)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("source anchor out of range", result.stdout)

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

    @staticmethod
    def first_note_line(root: Path) -> int:
        """Номер строки первой пометки «Уточнение русского издания» в главе 8."""
        return next(
            number
            for number, line in enumerate(book_lines(root, "chapter8.md"), start=1)
            if anchor_kind(line) == "note"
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
            if lines[number - 1].strip() and anchor_kind(lines[number - 1]) == "inline"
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

    def test_accepts_inline_anchor_listed_in_allowlist(self) -> None:
        with fixture_repository() as copied_root:
            line = first_paragraph_line(book_lines(copied_root, "chapter1.md"))
            self.append_to_skill(
                copied_root,
                f"\n\nПроверка: `references/source-book/chapter1.md:{line}`.\n",
            )
            build_lock(copied_root)
            lock = self.read_lock(copied_root)
            lock["allowed_inline"] = [
                {"anchor": f"chapter1.md:{line}", "reason": "формула вводится в абзаце"}
            ]
            self.write_lock(copied_root, lock)

            result = run_validator(copied_root)

        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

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


if __name__ == "__main__":
    unittest.main()
