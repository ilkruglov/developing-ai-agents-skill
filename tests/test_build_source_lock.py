from __future__ import annotations

import hashlib
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_source_lock
from repository_fixture import (
    LOCK_PATH,
    SKILL_DIRECTORY,
    SOURCE_BOOK_DIRECTORY,
    first_paragraph_line,
    fixture_repository,
)


def write_lock(root: Path, lock: dict) -> None:
    (root / LOCK_PATH).write_text(
        json.dumps(lock, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


class BuildLockTests(unittest.TestCase):
    def test_lock_contains_known_anchor_with_heading_text(self) -> None:
        # Конспект фикстуры начинается со ссылки на заголовок главы 7.
        with fixture_repository() as copied_root:
            lock = build_source_lock.build_lock(copied_root)

        entry = lock["anchors"]["chapter7.md:3"]

        self.assertEqual("heading", entry["kind"])
        self.assertTrue(entry["line_text"].startswith("# "))
        self.assertEqual(64, len(entry["line_sha256"]))

    def test_lock_pins_book_commits(self) -> None:
        lock = build_source_lock.build_lock(ROOT)

        self.assertEqual(
            {
                "upstream_commit": "b8cdc9c0470836bb1e78514baeb52d831597a6ef",
                "translation_commit": "ff476269c24e5090f91341d755192af0197998a7",
                "translation_directory": "updates/v3.1/book",
            },
            lock["book"],
        )

    @staticmethod
    def reference_paragraph(root: Path) -> tuple[str, Path, int, dict]:
        """Сослаться из SKILL.md на первый абзац главы 1 и собрать lock.

        Возвращает ключ якоря, путь к файлу книги, номер строки и lock.
        """
        book = root / SOURCE_BOOK_DIRECTORY / "chapter1.md"
        number = first_paragraph_line(book.read_text(encoding="utf-8").splitlines())
        skill = root / SKILL_DIRECTORY / "SKILL.md"
        skill.write_text(
            skill.read_text(encoding="utf-8")
            + f"\n\nПроверка: `references/source-book/chapter1.md:{number}`.\n",
            encoding="utf-8",
        )
        return (
            f"chapter1.md:{number}",
            book,
            number,
            build_source_lock.build_lock(root),
        )

    @staticmethod
    def allow(root: Path, lock: dict, entries: list[dict[str, str]]) -> None:
        lock["allowed_inline"] = entries
        write_lock(root, lock)

    def test_rebuild_keeps_allowed_paragraph_while_its_line_is_unchanged(
        self,
    ) -> None:
        # Разрешение на абзац вносит человек, с причиной и хешем строки;
        # пересборка якорей не должна его стирать.
        with fixture_repository() as copied_root:
            key, _, _, lock = self.reference_paragraph(copied_root)
            entry = {
                "anchor": key,
                "reason": "формула вводится в абзаце",
                "line_sha256": lock["anchors"][key]["line_sha256"],
            }
            self.allow(copied_root, lock, [entry])

            rebuilt = build_source_lock.build_lock(copied_root)

        self.assertEqual([entry], rebuilt["allowed_inline"])

    def test_rebuild_drops_allowed_paragraph_after_its_line_changes(self) -> None:
        # После правки книги под номером другой текст: разрешение не должно
        # перейти на него молча.
        with fixture_repository() as copied_root:
            key, book, number, lock = self.reference_paragraph(copied_root)
            self.allow(
                copied_root,
                lock,
                [
                    {
                        "anchor": key,
                        "reason": "формула вводится в абзаце",
                        "line_sha256": lock["anchors"][key]["line_sha256"],
                    }
                ],
            )
            lines = book.read_text(encoding="utf-8").splitlines()
            lines[number - 1] = "Совершенно другой абзац без формулы."
            book.write_text("\n".join(lines) + "\n", encoding="utf-8")

            rebuilt = build_source_lock.build_lock(copied_root)

        self.assertEqual([], rebuilt["allowed_inline"])

    def test_rebuild_drops_entries_without_hash_or_reference(self) -> None:
        with fixture_repository() as copied_root:
            key, _, _, lock = self.reference_paragraph(copied_root)
            self.allow(
                copied_root,
                lock,
                [
                    {"anchor": key, "reason": "без хеша"},
                    {
                        "anchor": "chapter7.md:5",
                        "reason": "на якорь никто не ссылается",
                        "line_sha256": "0" * 64,
                    },
                ],
            )

            rebuilt = build_source_lock.build_lock(copied_root)

        self.assertEqual([], rebuilt["allowed_inline"])

    def test_rebuild_drops_entry_whose_anchor_is_no_longer_referenced(self) -> None:
        # Хеш верный, но ссылки на якорь в документах больше нет: разрешение
        # ничего не разрешает и не должно переживать пересборку.
        with fixture_repository() as copied_root:
            book = copied_root / SOURCE_BOOK_DIRECTORY / "chapter7.md"
            line = book.read_text(encoding="utf-8").splitlines()[4]
            self.allow(
                copied_root,
                build_source_lock.build_lock(copied_root),
                [
                    {
                        "anchor": "chapter7.md:5",
                        "reason": "ссылку удалили",
                        "line_sha256": hashlib.sha256(line.encode("utf-8")).hexdigest(),
                    }
                ],
            )

            rebuilt = build_source_lock.build_lock(copied_root)

        self.assertEqual([], rebuilt["allowed_inline"])

    def test_build_without_existing_lock_starts_empty_allowed_inline(self) -> None:
        with fixture_repository() as copied_root:
            (copied_root / build_source_lock.LOCK_RELATIVE_PATH).unlink(missing_ok=True)

            rebuilt = build_source_lock.build_lock(copied_root)

        self.assertEqual([], rebuilt["allowed_inline"])

    def test_committed_lock_matches_generated_lock(self) -> None:
        generated = build_source_lock.build_lock(ROOT)
        committed = json.loads(
            (ROOT / build_source_lock.LOCK_RELATIVE_PATH).read_text(encoding="utf-8")
        )

        self.assertEqual(generated, committed)


if __name__ == "__main__":
    unittest.main()
