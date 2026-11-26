"""Копии репозитория для тестов валидатора и генератора lock-файла.

Содержимое скилла переписывается по этапам выпуска и в промежутке может не
проходить валидацию. Тестам нужен известный корректный репозиторий, поэтому
``fixture_repository`` подставляет в копию минимальный скилл из
``tests/fixtures/minimal-skill``: SKILL.md, образец конспекта главы 7,
один плейбук, один шаблон и три обязательных справочника. Набор сценариев
фикстуры записывается под именем активного набора, lock-файл собирается
заново. Код скриптов, манифесты, юридические файлы и текст книги остаются
настоящими.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_source_lock
import validate
from source_anchors import anchor_kind

TEMP_ROOT = ROOT / ".tmp" / "tests"
PLUGIN_DIRECTORY = validate.PLUGIN_DIRECTORY
SKILL_DIRECTORY = validate.SKILL_DIRECTORY
ACTIVE_BENCHMARK = validate.ACTIVE_BENCHMARK
REFERENCES_DIRECTORY = SKILL_DIRECTORY / "references"
SOURCE_BOOK_DIRECTORY = REFERENCES_DIRECTORY / "source-book"
LOCK_PATH = REFERENCES_DIRECTORY / "source-map.lock.json"
FIXTURE_SKILL = ROOT / "tests" / "fixtures" / "minimal-skill"
FIXTURE_BENCHMARK_NAME = "benchmark.json"
FIXTURE_CHAPTER = REFERENCES_DIRECTORY / "chapters" / "ch07-evaluation.md"
FIXTURE_PLAYBOOK = REFERENCES_DIRECTORY / "playbooks" / "fixture-playbook.md"
# Коммиты и каталог издания, по которым собраны вложенная книга и lock-файл.
BOOK_PINS = (
    build_source_lock.UPSTREAM_COMMIT,
    build_source_lock.TRANSLATION_COMMIT,
    build_source_lock.TRANSLATION_DIRECTORY,
)


def run_validator(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(root / "scripts" / "validate.py"), str(root)],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
    )


def build_lock(root: Path) -> None:
    subprocess.run(
        [sys.executable, str(root / "scripts" / "build_source_lock.py"), str(root)],
        cwd=root,
        check=True,
        capture_output=True,
    )


@contextmanager
def repository_copy() -> Iterator[Path]:
    TEMP_ROOT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=TEMP_ROOT) as temporary_directory:
        copied_root = Path(temporary_directory) / "repo"
        shutil.copytree(
            ROOT,
            copied_root,
            ignore=shutil.ignore_patterns(".git", ".tmp", "__pycache__"),
        )
        yield copied_root


def install_fixture_skill(root: Path) -> None:
    """Заменить содержимое скилла в копии на минимальный скилл фикстуры."""
    skill_root = root / SKILL_DIRECTORY
    (skill_root / "SKILL.md").unlink()
    for entry in (root / REFERENCES_DIRECTORY).iterdir():
        if entry == root / SOURCE_BOOK_DIRECTORY:
            continue
        if entry.is_dir():
            shutil.rmtree(entry)
        else:
            entry.unlink()
    shutil.copytree(
        FIXTURE_SKILL,
        skill_root,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns(FIXTURE_BENCHMARK_NAME),
    )
    shutil.copyfile(FIXTURE_SKILL / FIXTURE_BENCHMARK_NAME, root / ACTIVE_BENCHMARK)
    build_lock(root)


@contextmanager
def fixture_repository() -> Iterator[Path]:
    with repository_copy() as copied_root:
        install_fixture_skill(copied_root)
        yield copied_root


def first_paragraph_line(lines: list[str]) -> int:
    """Номер первой строки книги, которая не заголовок, не пометка и не пустая."""
    return next(
        number
        for number, line in enumerate(lines, start=1)
        if line.strip()
        and not line.startswith("<!--")
        and anchor_kind(lines, number) == "inline"
    )
