from __future__ import annotations

import sys
import unittest
from pathlib import Path
from typing import ClassVar

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import source_anchors


class SectionTextTests(unittest.TestCase):
    def test_section_stops_at_nested_heading(self) -> None:
        lines = [
            "## Первый раздел",
            "тело первого",
            "### Подраздел",
            "тело подраздела",
            "## Второй раздел",
            "тело второго",
        ]

        result = source_anchors.section_text(lines, 1)

        self.assertIn("тело первого", result)
        self.assertNotIn("тело подраздела", result)
        self.assertNotIn("тело второго", result)

    def test_section_stops_at_higher_level_heading(self) -> None:
        lines = ["### Подраздел", "тело", "## Раздел", "чужое тело"]

        result = source_anchors.section_text(lines, 1)

        self.assertIn("тело", result)
        self.assertNotIn("чужое тело", result)

    def test_section_for_non_heading_anchor_is_the_line_itself(self) -> None:
        lines = ["## Раздел", "первый абзац", "второй абзац"]

        result = source_anchors.section_text(lines, 2)

        self.assertEqual("первый абзац", result)

    def test_normalize_unifies_quotes_dashes_and_spaces(self) -> None:
        raw = "«контекст»  —   не   transcript"

        self.assertEqual('"контекст" - не transcript', source_anchors.normalize(raw))

    def test_anchor_key_is_stable(self) -> None:
        key = source_anchors.anchor_key("references/source-book/chapter2.md", 401)

        self.assertEqual("chapter2.md:401", key)


class AnchorKindTests(unittest.TestCase):
    def test_heading_and_note_lines(self) -> None:
        lines = ["## Раздел", "> *Уточнение русского издания: у автора — «x».*"]

        self.assertEqual("heading", source_anchors.anchor_kind(lines, 1))
        self.assertEqual("note", source_anchors.anchor_kind(lines, 2))

    def test_marker_inside_paragraph_stays_inline(self) -> None:
        lines = ["Текст абзаца, *Уточнение русского издания: у автора — «x».*"]

        self.assertEqual("inline", source_anchors.anchor_kind(lines, 1))

    def test_footnote_note_is_a_note(self) -> None:
        # Так оформлена пометка издания в сноске главы 6 (chapter6.md:511).
        lines = ["[^ch6-aside-results]: **Уточнение русского издания.** В тексте…"]

        self.assertEqual("note", source_anchors.anchor_kind(lines, 1))

    def test_ordinary_footnote_stays_inline(self) -> None:
        for line in (
            "[^ch6-17]: Pine AI, *The Most Natural Human-Computer Interface*.",
            "[^n]: Текст сноски, **Уточнение русского издания.** в середине.",
            # Маркер сноски — ровно «**Уточнение русского издания.**»: жирное
            # название, которое продолжается после точки, пометкой не считается.
            "[^n]: **Уточнение русского издания. Продолжение названия**.",
            "Абзац, где **Уточнение русского издания** упомянуто в тексте.",
        ):
            with self.subTest(line=line):
                self.assertEqual("inline", source_anchors.anchor_kind([line], 1))


class CodeFenceTests(unittest.TestCase):
    """Строка «#» внутри огороженного блока кода — комментарий, а не заголовок:
    она не обрывает раздел и не годится в якорь."""

    LINES: ClassVar[list[str]] = [
        "## Раздел с примером",
        "до кода",
        "```python",
        "# комментарий в коде",
        "x = 1",
        "```",
        "после кода",
        "## Следующий раздел",
        "чужое тело",
    ]

    def test_code_comment_does_not_end_the_section(self) -> None:
        result = source_anchors.section_text(self.LINES, 1)

        self.assertIn("после кода", result)
        self.assertNotIn("чужое тело", result)

    def test_code_comment_is_not_a_heading(self) -> None:
        self.assertEqual("inline", source_anchors.anchor_kind(self.LINES, 4))
        self.assertEqual(
            "# комментарий в коде", source_anchors.section_text(self.LINES, 4)
        )

    def test_headings_after_the_block_stay_headings(self) -> None:
        self.assertEqual("heading", source_anchors.anchor_kind(self.LINES, 8))
        self.assertEqual(
            "## Следующий раздел чужое тело",
            source_anchors.section_text(self.LINES, 8),
        )

    def test_tilde_fence_with_info_string_and_indent(self) -> None:
        lines = [
            "## Раздел",
            "  ~~~bash title=install.sh",
            "# комментарий",
            "~~~",
            "после кода",
            "# Заголовок",
        ]

        self.assertEqual("inline", source_anchors.anchor_kind(lines, 3))
        self.assertEqual("heading", source_anchors.anchor_kind(lines, 6))
        self.assertIn("после кода", source_anchors.section_text(lines, 1))

    def test_block_closes_only_with_its_own_fence(self) -> None:
        # Закрывает ограда из тех же символов, не короче открывающей и без
        # строки сведений; остальные похожие строки — содержимое блока.
        lines = [
            "## Раздел",
            "````markdown",
            "```",
            "# не заголовок",
            "~~~~",
            "````python",
            "## тоже не заголовок",
            "`````",
            "после кода",
        ]

        self.assertEqual("inline", source_anchors.anchor_kind(lines, 4))
        self.assertEqual("inline", source_anchors.anchor_kind(lines, 7))
        self.assertIn("после кода", source_anchors.section_text(lines, 1))

    def test_unclosed_fence_runs_to_the_end_of_the_file(self) -> None:
        lines = ["## Раздел", "```", "# комментарий", "после"]

        self.assertEqual("inline", source_anchors.anchor_kind(lines, 3))

    def test_backtick_line_with_backticks_in_info_opens_no_block(self) -> None:
        # «```x```» в начале строки — строчный код, а не ограда блока.
        lines = ["## Раздел", "```x``` в тексте", "# Заголовок", "тело"]

        self.assertEqual("heading", source_anchors.anchor_kind(lines, 3))
        self.assertNotIn("тело", source_anchors.section_text(lines, 1))


if __name__ == "__main__":
    unittest.main()
