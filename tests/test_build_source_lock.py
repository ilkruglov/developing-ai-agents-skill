from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_source_lock
from repository_fixture import fixture_repository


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
                "upstream_commit": "40f4ce5778e6cc93e3606c3079bf8cf13a0c4d04",
                "translation_commit": "c492b1d164efff16bef1c36886c5380c8f2a69a7",
                "translation_directory": "updates/v3.1/book",
            },
            lock["book"],
        )

    def test_committed_lock_matches_generated_lock(self) -> None:
        generated = build_source_lock.build_lock(ROOT)
        committed = json.loads(
            (ROOT / build_source_lock.LOCK_RELATIVE_PATH).read_text(encoding="utf-8")
        )

        self.assertEqual(generated, committed)


if __name__ == "__main__":
    unittest.main()
