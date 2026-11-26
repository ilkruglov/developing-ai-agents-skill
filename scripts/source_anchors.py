#!/usr/bin/env python3
"""Общий разбор якорей на текст книги для валидатора и генератора lock-файла."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from functools import cache
from pathlib import Path
from types import MappingProxyType

PLUGIN_NAME = "developing-ai-agents"
SKILL_DIRECTORY = Path("plugins") / PLUGIN_NAME / "skills" / PLUGIN_NAME
SOURCE_BOOK_DIRECTORY = SKILL_DIRECTORY / "references" / "source-book"
LOCK_RELATIVE_PATH = SKILL_DIRECTORY / "references" / "source-map.lock.json"

LOCAL_SOURCE_ANCHOR = re.compile(
    r"(?<![-\w/])(?P<path>references/source-book/[A-Za-z0-9._/-]+\.md):"
    r"(?P<start>\d+)(?:-(?P<end>\d+))?"
)
HEADING = re.compile(r"^(?P<hashes>#{1,6})\s")
# Ограда блока кода по CommonMark: отступ до трёх пробелов, не меньше трёх
# символов ` или ~, дальше строка сведений — язык и т. п.
FENCE = re.compile(r"^ {0,3}(?P<fence>`{3,}|~{3,})(?P<info>.*)$")
# Строка редакционной пометки русского издания: у автора — «…», уточнение,
# источник. Пометка — самостоятельная строка с устойчивым маркером, поэтому на
# неё можно ссылаться так же адресно, как на заголовок. Обычно это абзац
# «*Уточнение русского издания: …*»; одна пометка оформлена сноской
# «[^…]: **Уточнение русского издания.** …» (chapter6.md:511 в издании 3.1);
# у сноски маркер — ровно жирное «Уточнение русского издания.».
EDITORIAL_NOTE = re.compile(
    r"^[\s>]*(?:\*Уточнение русского издания:"
    r"|\[\^[^\]\s]+\]:[ \t]*\*\*Уточнение русского издания\.\*\*)"
)

_DASHES = str.maketrans({"–": "-", "—": "-", "―": "-", "−": "-"})
_QUOTES = str.maketrans(
    {"«": '"', "»": '"', "“": '"', "”": '"', "„": '"', "‘": "'", "’": "'"}
)


def heading_levels(lines: list[str]) -> Mapping[int, int]:
    """Заголовки файла книги: номер строки (с единицы) и уровень заголовка.

    Строка «#» внутри огороженного блока кода (``` или ~~~) — не заголовок: в
    книге это комментарии кода и примеры промптов с разметкой Markdown. Блок
    закрывает строка из тех же символов, не короче открывающей и без строки
    сведений; незакрытый блок идёт до конца файла, как в CommonMark. Ограды в
    цитатах и с отступом больше трёх пробелов не отслеживаются: строки таких
    блоков начинаются с «>» или с отступа, и HEADING их не принимает.
    """
    return _heading_levels(tuple(lines))


@cache
def _heading_levels(lines: tuple[str, ...]) -> Mapping[int, int]:
    # Валидатор спрашивает о заголовках каждого якоря и каждой цитаты, а файл
    # книги один и тот же: разметка файла считается один раз.
    levels: dict[int, int] = {}
    fence = ""
    for number, line in enumerate(lines, start=1):
        match = FENCE.match(line)
        if fence:
            if (
                match is not None
                and match.group("fence")[0] == fence[0]
                and len(match.group("fence")) >= len(fence)
                and not match.group("info").strip(" \t")
            ):
                fence = ""
            continue
        # У ограды из ` в строке сведений нет `, иначе это строчный код.
        if match is not None and not (
            match.group("fence")[0] == "`" and "`" in match.group("info")
        ):
            fence = match.group("fence")
            continue
        if heading := HEADING.match(line):
            levels[number] = len(heading.group("hashes"))
    return MappingProxyType(levels)


def anchor_kind(lines: list[str], number: int) -> str:
    """Вид строки якоря ``number`` (с единицы): заголовок, редакционная
    пометка или обычный абзац."""
    if number in heading_levels(lines):
        return "heading"
    if EDITORIAL_NOTE.match(lines[number - 1]):
        return "note"
    return "inline"


def anchor_key(path: str, start: int) -> str:
    """Ключ якоря в lock-файле: имя файла книги и номер строки."""
    return f"{Path(path).name}:{start}"


def normalize(text: str) -> str:
    """Свести типографские варианты и пробелы к сравнимому виду."""
    normalized = unicodedata.normalize("NFC", text)
    normalized = normalized.translate(_DASHES).translate(_QUOTES)
    return " ".join(normalized.split())


def section_text(lines: list[str], start: int) -> str:
    """Текст секции якоря: от заголовка на строке ``start`` до следующего
    заголовка любого уровня.

    Граница проходит по ближайшему заголовку, а не по заголовку того же уровня.
    Раздел ``##`` вместе с вложенными ``###`` в этой книге достигает 42 000
    символов, поэтому цитата из чужого подраздела прошла бы проверку. Обрыв на
    ближайшем заголовке заставляет ссылаться на тот подраздел, откуда цитата
    действительно взята.

    Если якорь указывает не на заголовок, секцией считается сама строка:
    расширять окно нечем, а брать соседние абзацы означало бы принимать цитату
    не из того места. Что считается заголовком — см. ``heading_levels``.
    """
    if start < 1 or start > len(lines):
        return ""
    headings = heading_levels(lines)
    if start not in headings:
        return normalize(lines[start - 1])
    end = next((number for number in headings if number > start), len(lines) + 1)
    return normalize(" ".join(lines[start - 1 : end - 1]))


def iter_skill_documents(root: Path) -> list[Path]:
    """Markdown-файлы скилла, кроме самого текста книги."""
    skill_root = root / SKILL_DIRECTORY
    if not skill_root.is_dir():
        return []
    return [
        path
        for path in sorted(skill_root.rglob("*.md"))
        if SOURCE_BOOK_DIRECTORY.name not in path.parts
    ]
