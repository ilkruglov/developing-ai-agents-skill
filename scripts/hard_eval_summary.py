#!/usr/bin/env python3
"""Проверка трудного набора задач и сводка его прогона.

Две команды:

- `check-set` проверяет правила набора `evals/benchmark-hard-*.json` или
  `evals/benchmark-domain-*.json`: число сценариев кратно 4 (от 4 до 24),
  id h01…hNN подряд, у трудного набора — ловушка с типом и местом в данных,
  у доменного — домен из списка `domains`, поровну задач на домен;
  приложенные файлы внутри плагина с префиксом из `suite` (`hard-` или
  `domain-`), 4–6 критериев, эталоны чисел и дефектов, ссылки на книгу;
- `summarize` собирает `benchmark.json` из раскладки меток (`mapping.json`),
  сырых оценок (`grading-raw.json`) и журнала прогона (`runs.json`).

Сводка считается только по полному прогону: на каждое сочетание задача ×
модель × вариант ровно одна засчитанная запись (`run_problem` — одна
проверка для дозапуска, оценщика и сводки), у каждой задачи четыре ответа
A–D с вердиктом по каждому критерию от оценщика `claude-opus-5-5`. Входы
связаны между собой: отпечаток набора (JSON и приложенные файлы) в
`runs.json` и `grading-raw.json` совпадает с текущим — иначе код 2;
раскладка `mapping.json` совпадает с вычисленной из набора и с той, что
видел оценщик; sha256 оценённого ответа каждой метки совпадает с ответом
прогона. Иначе скрипт перечисляет пробелы (код 1) и ничего не пишет; файл
не JSON или не объект — код 2. Числовой критерий засчитывает скрипт по
допуску к эталону; вердикт оценщика для числа не используется.
Статистика — функции `scripts/eval_stats.py`; модели между собой сравниваются
только описательно. Повторный запуск на тех же файлах даёт побайтно тот же
результат: в нём нет времени запуска и абсолютных путей.

Формат файлов — `.tmp/plans/hard-evals/schema.md`, доменных наборов —
`.tmp/plans/domain-evals/format.md`. Сводка доменного набора разбита по
доменам (`by_domain`), трудного — по типам ловушек (`by_trap`).

Примеры:

    python3 scripts/hard_eval_summary.py check-set \\
        plugins/<плагин>/evals/benchmark-hard-v1.json \\
        --plugin-dir plugins/<плагин>

    python3 scripts/hard_eval_summary.py summarize \\
        --set plugins/<плагин>/evals/benchmark-hard-v1.json \\
        --mapping plugins/<плагин>/benchmarks/<замер>/mapping.json \\
        --grading plugins/<плагин>/benchmarks/<замер>/grading-raw.json \\
        --runs plugins/<плагин>/benchmarks/<замер>/runs.json \\
        --out plugins/<плагин>/benchmarks/<замер>/benchmark.json
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
import posixpath
import re
import sys
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any, TypeGuard

import eval_stats

# Вид набора — из suite: от него зависят префикс приложений и разметка задач.
SUITE = re.compile(r"benchmark-(hard|domain)-[a-z0-9][a-z0-9.-]*")
MIN_TASKS, MAX_TASKS = 4, 24
MODELS = ("claude-opus-5-5", "gpt-6.3-astra")
VARIANTS = ("with", "without")
COMBOS = tuple((model, variant) for model in MODELS for variant in VARIANTS)
LABELS = ("A", "B", "C", "D")
PERMUTATIONS = tuple(itertools.permutations(COMBOS))
# Оценщик — только Opus: одна константа для оценщика и сводки.
GRADER_MODEL = "claude-opus-5-5"
SHA256 = re.compile(r"[0-9a-f]{64}")
TRAP_TYPES = ("hidden-fact", "contradiction", "multi-defect", "false-premise")
KINDS = ("judge", "defect", "number")
TASK_ID = re.compile(r"h[0-9]{2}")
FIXTURES_DIR = "evals/fixtures/"
# Приложение задачи — evals/fixtures/hard-hNN-<имя>; модель получает его как
# <имя>: слово hard в имени файла подсказало бы, что в данных ловушка.
ATTACHMENT = re.compile(r"(?:hard|domain)-h[0-9]+-(.+)")
SOURCE_REF = re.compile(r"(references/source-book/[^/\s:]+\.md):([1-9][0-9]*)")
MIN_CRITERIA = 4
MAX_CRITERIA = 6
MAX_TOLERANCE = 0.05
NUMBER_RULE = (
    "|x − golden| ≤ rel_tolerance·|golden|, x — число из ответа, извлечённое"
    " оценщиком; вердикт оценщика для числа не используется"
)


class InputError(ValueError):
    pass


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _number(value: object) -> TypeGuard[int | float]:
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


# --- проверка набора ---------------------------------------------------------


def check_set(data: Any, plugin_dir: Path | None) -> list[str]:
    """Ошибки набора; без plugin_dir файлы и ссылки проверяются только по форме."""
    if not isinstance(data, dict):
        return ["набор: не объект JSON"]
    errors: list[str] = []
    kind = suite_kind(data.get("suite"))
    if kind is None:
        errors.append(
            f"suite: {data.get('suite')!r}, нужен benchmark-hard-… или benchmark-domain-…"
        )
    domains = _check_domains(data.get("domains")) if kind == "domain" else None
    if domains is not None:
        errors += domains[1]
    skill = data.get("skill_name")
    skill_dir: Path | None = None
    if not _text(skill):
        errors.append("skill_name: нужна непустая строка")
    elif plugin_dir is not None:
        skill_dir = plugin_dir / "skills" / str(skill)
        if not (skill_dir / "SKILL.md").is_file():
            errors.append(f"skill_name: нет skills/{skill}/SKILL.md в каталоге плагина")
    evals = data.get("evals")
    if not isinstance(evals, list):
        return [*errors, "evals: нужен список сценариев"]
    # Кратно 4: сбалансированная раскладка A–D сдвигает перестановку на i mod 4.
    if not (MIN_TASKS <= len(evals) <= MAX_TASKS and len(evals) % 4 == 0):
        errors.append(
            f"evals: сценариев {len(evals)}, нужно от {MIN_TASKS} до {MAX_TASKS},"
            " кратно 4"
        )
    ids: set[str] = set()
    names: set[str] = set()
    for index, task in enumerate(evals):
        label = f"сценарий {index}"
        if not isinstance(task, dict):
            errors.append(f"{label}: не объект")
            continue
        task_id = task.get("id")
        expected = f"h{index + 1:02d}"
        if isinstance(task_id, str) and TASK_ID.fullmatch(task_id):
            label = task_id
            if task_id in ids:
                errors.append(f"повтор id {task_id}")
            ids.add(task_id)
        if task_id != expected:
            errors.append(
                f"{label}: id {task_id!r} — нужен {expected} (h01…hNN подряд)"
            )
        name = task.get("name")
        if not _text(name):
            errors.append(f"{label}: name — нужна непустая строка")
        elif name in names:
            errors.append(f"{label}: повтор name {name}")
        else:
            names.add(str(name))
        prompt = task.get("prompt")
        if not _text(prompt):
            errors.append(f"{label}: prompt — нужна непустая строка")
        elif str(prompt).strip().startswith("-"):
            # Запрос идёт отдельным словом командной строки claude и codex.
            errors.append(f"{label}: prompt начинается с «-»: CLI примет его за флаг")
        if kind == "domain":
            if domains is not None and task.get("domain") not in domains[0]:
                errors.append(
                    f"{label}: domain {task.get('domain')!r} — один из id в domains"
                )
        else:
            errors += _check_trap(label, task.get("trap"))
        errors += _check_files(label, task.get("files"), plugin_dir, kind or "hard")
        errors += _check_expectations(label, task.get("expectations"))
        errors += _check_sources(label, task.get("sources"), skill_dir)
    if domains is not None and domains[0]:
        counts = Counter(task.get("domain") for task in evals if isinstance(task, dict))
        per_domain = {domain: counts.get(domain, 0) for domain in domains[0]}
        if len(set(per_domain.values())) > 1:
            errors.append(f"domains: задач в доменах не поровну: {per_domain}")
    return errors


def suite_kind(suite: object) -> str | None:
    """hard или domain по suite; None — не набор этих видов."""
    match = SUITE.fullmatch(suite) if isinstance(suite, str) else None
    return match.group(1) if match else None


def _check_domains(domains: object) -> tuple[list[str], list[str]]:
    """id доменов и ошибки списка domains: объекты с непустыми id и name."""
    if not isinstance(domains, list) or not domains:
        return [], ["domains: нужен непустой список объектов с id и name"]
    ids: list[str] = []
    errors: list[str] = []
    for index, domain in enumerate(domains):
        if not (
            isinstance(domain, dict)
            and _text(domain.get("id"))
            and _text(domain.get("name"))
        ):
            errors.append(f"domains: домен {index} — нужны непустые id и name")
        elif domain["id"] in ids:
            errors.append(f"domains: повтор id {domain['id']}")
        else:
            ids.append(domain["id"])
    return ids, errors


def _check_trap(label: str, trap: object) -> list[str]:
    if not isinstance(trap, dict):
        return [f"{label}: trap — нужен объект с type, where, obvious_wrong_answer"]
    errors: list[str] = []
    if trap.get("type") not in TRAP_TYPES:
        errors.append(
            f"{label}: trap.type {trap.get('type')!r} — одно из {', '.join(TRAP_TYPES)}"
        )
    for field in ("where", "obvious_wrong_answer"):
        if not _text(trap.get(field)):
            errors.append(f"{label}: trap.{field} — нужна непустая строка")
    return errors


def _check_files(
    label: str, files: object, plugin_dir: Path | None, kind: str
) -> list[str]:
    if not isinstance(files, list):
        return [f"{label}: files — нужен список путей"]
    errors: list[str] = []
    names: list[str] = []
    for path in files:
        if not _text(path):
            errors.append(f"{label}: files — путь должен быть непустой строкой")
            continue
        text = str(path)
        normal = posixpath.normpath(text)
        outside = text.startswith("/") or normal == ".." or normal.startswith("../")
        if plugin_dir is not None and not outside:
            resolved = (plugin_dir / normal).resolve()
            outside = not resolved.is_relative_to(plugin_dir.resolve())
        if outside:
            errors.append(f"{label}: {text} выходит за каталог плагина")
            continue
        name = attachment_name(normal)
        if name is None or not normal.startswith(f"{FIXTURES_DIR}{kind}-"):
            errors.append(
                f"{label}: {text} — путь должен быть вида {FIXTURES_DIR}{kind}-hNN-<имя>,"
                " <имя> — относительный путь без пустых, . и .. сегментов"
            )
        else:
            names.append(name)
        if plugin_dir is not None and not (plugin_dir / normal).is_file():
            errors.append(f"{label}: нет файла {text}")
    repeated = sorted(name for name, count in Counter(names).items() if count > 1)
    if repeated:
        errors.append(
            f"{label}: имена приложений без префикса {kind}-hNN- совпадают:"
            f" {', '.join(repeated)}"
        )
    # Файл a и файл a/b в одном рабочем каталоге: a был бы и файлом, и каталогом.
    nested = sorted(
        f"{inner} внутри {outer}"
        for outer in set(names)
        for inner in set(names)
        if inner.startswith(f"{outer}/")
    )
    if nested:
        errors.append(
            f"{label}: имя приложения — каталог другого приложения: {', '.join(nested)}"
        )
    return errors


def attachment_name(path: str) -> str | None:
    """Имя приложения в рабочем каталоге модели: путь от evals/fixtures/ без hard-hNN-.

    Префикс — hard-hNN- или domain-hNN-; какой из них нужен набору, проверяет
    check_set по suite. None — путь не такого вида или имя без префикса не
    простой относительный путь.
    """
    normal = posixpath.normpath(path)
    if not normal.startswith(FIXTURES_DIR):
        return None
    match = ATTACHMENT.fullmatch(normal.removeprefix(FIXTURES_DIR))
    if match is None:
        return None
    # Имя без префикса — путь внутри рабочего каталога: не абсолютный, без
    # пустых, . и .. сегментов (hard-h01-../x вывел бы за каталог, hard-h01-/x
    # дал бы абсолютный путь), равный своей нормализации.
    name = match.group(1)
    parts = name.split("/")
    if (
        any(part in ("", ".", "..") for part in parts)
        or posixpath.normpath(name) != name
    ):
        return None
    return name


def _check_expectations(label: str, items: object) -> list[str]:
    if not isinstance(items, list):
        return [f"{label}: expectations — нужен список критериев"]
    errors: list[str] = []
    if not MIN_CRITERIA <= len(items) <= MAX_CRITERIA:
        errors.append(
            f"{label}: критериев {len(items)}, нужно от {MIN_CRITERIA} до {MAX_CRITERIA}"
        )
    seen: set[str] = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append(f"{label}: критерий {index} — не объект")
            continue
        criterion = item.get("id")
        if not _text(criterion):
            errors.append(f"{label}: критерий {index} — нужен непустой id")
            criterion = f"#{index}"
        elif criterion in seen:
            errors.append(f"{label}: повтор критерия {criterion}")
        seen.add(str(criterion))
        where = f"{label} {criterion}"
        if not _text(item.get("text")):
            errors.append(f"{where}: text — нужна непустая строка")
        kind = item.get("kind")
        if kind not in KINDS:
            errors.append(f"{where}: kind {kind!r} — одно из {', '.join(KINDS)}")
            continue
        golden = item.get("golden")
        if kind == "defect":
            if not (isinstance(golden, dict) and _text(golden.get("defect"))):
                errors.append(f"{where}: golden.defect — нужна непустая строка")
        elif kind == "number":
            errors += _check_number_golden(where, golden)
    return errors


def _check_number_golden(where: str, golden: object) -> list[str]:
    if not isinstance(golden, dict):
        return [f"{where}: golden — нужен объект с value, unit, rel_tolerance"]
    errors: list[str] = []
    if not _number(golden.get("value")):
        errors.append(f"{where}: golden.value — нужно число")
    if not _text(golden.get("unit")):
        errors.append(f"{where}: golden.unit — нужна непустая строка")
    tolerance = golden.get("rel_tolerance")
    if not (_number(tolerance) and 0 < tolerance <= MAX_TOLERANCE):
        errors.append(
            f"{where}: golden.rel_tolerance {tolerance!r} — нужно число"
            f" больше 0 и не больше {MAX_TOLERANCE}"
        )
    if not _text(golden.get("derivation")):
        errors.append(f"{where}: golden.derivation — нужна непустая строка")
    return errors


def _check_sources(label: str, sources: object, skill_dir: Path | None) -> list[str]:
    if not isinstance(sources, list) or not sources:
        problem = (
            "нужен непустой список ссылок references/source-book/<файл>.md:<строка>"
        )
        return [f"{label}: sources — {problem}"]
    errors: list[str] = []
    for ref in sources:
        match = SOURCE_REF.fullmatch(ref) if isinstance(ref, str) else None
        if match is None:
            errors.append(
                f"{label}: ссылка {ref!r} — нужен вид"
                " references/source-book/<файл>.md:<строка>"
            )
            continue
        if skill_dir is None:
            continue
        path = skill_dir / match.group(1)
        if not path.is_file():
            errors.append(f"{label}: нет файла {match.group(1)} в каталоге скилла")
            continue
        line = int(match.group(2))
        if line > len(path.read_text(encoding="utf-8").splitlines()):
            errors.append(f"{label}: {ref} — в файле нет строки {line}")
    return errors


# --- проверка раскладки, оценки и прогона ------------------------------------


def build_mapping(set_data: Mapping[str, Any]) -> dict[str, dict[str, dict[str, str]]]:
    """Раскладка меток A–D: каждая конфигурация под каждой меткой поровну.

    Базовая перестановка четырёх конфигураций выбирается по sha256 от
    `suite`; задача с индексом i в порядке набора получает её циклический
    сдвиг на i mod 4. При 12 задачах каждая конфигурация стоит под каждой
    меткой ровно 3 раза, и метка ничего не говорит о конфигурации.
    """
    digest = hashlib.sha256(str(set_data["suite"]).encode("utf-8")).digest()
    base = PERMUTATIONS[int.from_bytes(digest, "big") % len(PERMUTATIONS)]
    mapping: dict[str, dict[str, dict[str, str]]] = {}
    for index, task in enumerate(set_data["evals"]):
        shift = index % len(LABELS)
        order = base[shift:] + base[:shift]
        mapping[task["id"]] = {
            label: {"model": model, "variant": variant}
            for label, (model, variant) in zip(LABELS, order, strict=True)
        }
    return mapping


def mapping_problem(labels: object) -> str | None:
    """Почему раскладка одной задачи неверна; None — верна."""
    if not isinstance(labels, dict) or sorted(labels) != list(LABELS):
        return f"нужны метки {', '.join(LABELS)}"
    pairs: list[tuple[str, str]] = []
    for label in LABELS:
        config = labels[label]
        if not isinstance(config, dict):
            return f"{label}: нужен объект с model и variant"
        model, variant = config.get("model"), config.get("variant")
        if not isinstance(model, str) or not isinstance(variant, str):
            return f"{label}: model и variant — строки"
        pairs.append((model, variant))
    if set(pairs) != set(COMBOS):
        return "метки должны покрывать четыре сочетания модель × вариант по одному разу"
    return None


def check_mapping(set_data: Mapping[str, Any], mapping: object) -> list[str]:
    """Раскладка верна и совпадает с вычисленной из набора (`build_mapping`)."""
    if not isinstance(mapping, dict):
        return ["mapping: не объект JSON"]
    ids = [task["id"] for task in set_data["evals"]]
    expected = build_mapping(set_data)
    errors: list[str] = []
    for task_id in ids:
        if task_id not in mapping:
            errors.append(f"mapping: нет раскладки задачи {task_id}")
            continue
        problem = mapping_problem(mapping[task_id])
        if problem:
            errors.append(f"mapping: {task_id}: {problem}")
        elif mapping[task_id] != expected[task_id]:
            errors.append(
                f"mapping: {task_id}: раскладка не совпадает с вычисленной из набора"
            )
    errors += [f"mapping: лишняя задача {key}" for key in mapping if key not in ids]
    return errors


def _verdict_problem(kind: str, verdict: object) -> str | None:
    if kind == "number":
        if not isinstance(verdict, dict) or "value" not in verdict:
            return 'нужно {"value": число или null}'
        value = verdict["value"]
        if value is not None and not _number(value):
            return f"value {value!r} — нужно число или null"
        return None
    if not isinstance(verdict, bool):
        return f"{verdict!r} — нужно true или false"
    return None


def check_answers(task: Mapping[str, Any], answers: object) -> list[str]:
    """Ошибки оценки одной задачи: четыре метки, вердикт по каждому критерию."""
    task_id = task["id"]
    if not isinstance(answers, dict) or sorted(answers) != list(LABELS):
        found = sorted(answers) if isinstance(answers, dict) else answers
        return [f"grading: {task_id}: метки {found!r}, нужны {', '.join(LABELS)}"]
    kinds = {item["id"]: item["kind"] for item in task["expectations"]}
    errors: list[str] = []
    for label in LABELS:
        verdicts = answers[label]
        if not isinstance(verdicts, dict):
            errors.append(f"grading: {task_id} {label}: нужен объект вердиктов")
            continue
        for criterion, kind in kinds.items():
            if criterion not in verdicts:
                errors.append(
                    f"grading: {task_id} {label}: нет вердикта по {criterion}"
                )
                continue
            problem = _verdict_problem(kind, verdicts[criterion])
            if problem:
                errors.append(f"grading: {task_id} {label} {criterion}: {problem}")
        errors += [
            f"grading: {task_id} {label}: лишний критерий {criterion}"
            for criterion in verdicts
            if criterion not in kinds
        ]
    return errors


def check_grading(
    set_data: Mapping[str, Any], grading: object, mapping: object = None
) -> list[str]:
    """Оценка полна; с mapping — раскладка каждой задачи та, что видел оценщик."""
    if not isinstance(grading, dict):
        return ["grading: не объект JSON"]
    errors: list[str] = []
    if grading.get("skill") != set_data["skill_name"]:
        errors.append(
            f"grading: skill {grading.get('skill')!r}, в наборе {set_data['skill_name']}"
        )
    if grading.get("grader_model") != GRADER_MODEL:
        errors.append(
            f"grading: grader_model {grading.get('grader_model')!r}, нужен {GRADER_MODEL}"
        )
    tasks = grading.get("tasks")
    if not isinstance(tasks, list):
        return [*errors, "grading: tasks — нужен список"]
    expected = {task["id"]: task for task in set_data["evals"]}
    seen: set[str] = set()
    for index, entry in enumerate(tasks):
        task_id = entry.get("id") if isinstance(entry, dict) else None
        if not isinstance(task_id, str) or not isinstance(entry, dict):
            errors.append(f"grading: запись {index}: нет id")
            continue
        if task_id not in expected:
            errors.append(f"grading: лишняя задача {task_id}")
            continue
        if task_id in seen:
            errors.append(f"grading: повтор оценки задачи {task_id}")
            continue
        seen.add(task_id)
        errors += check_answers(expected[task_id], entry.get("answers"))
        hashes = entry.get("answer_sha256")
        if not (
            isinstance(hashes, dict)
            and sorted(hashes) == list(LABELS)
            and all(isinstance(v, str) and SHA256.fullmatch(v) for v in hashes.values())
        ):
            errors.append(
                f"grading: {task_id}: answer_sha256 — нужен sha256 каждой метки"
            )
        problem = mapping_problem(entry.get("mapping"))
        if problem:
            errors.append(f"grading: {task_id}: mapping — {problem}")
        elif isinstance(mapping, dict) and entry["mapping"] != mapping.get(task_id):
            errors.append(
                f"grading: {task_id}: раскладка оценки не совпадает с mapping.json"
            )
    errors += [f"grading: нет оценки задачи {t}" for t in expected if t not in seen]
    return errors


def answer_name(task_id: str, model: str, variant: str) -> str:
    """Путь ответа от каталога прогона — единственный допустимый answer_path."""
    return f"answers/{task_id}-{model}-{variant}.md"


def run_problem(record: Mapping[str, Any], base_dir: Path) -> str | None:
    """Почему запись прогона не засчитана; None — засчитана.

    Одна проверка для дозапуска, оценщика и сводки: status ok, изоляция
    подтверждена, проблем изоляции и сетевых вызовов нет, ответ — ровно
    answers/<id>-<model>-<variant>.md внутри каталога прогона, не
    символическая ссылка, в UTF-8, не пустой и совпадает с answer_sha256.
    """
    if record.get("status") != "ok":
        return f"status {record.get('status')!r}"
    if record.get("isolation_ok") is not True:
        return "изоляция не подтверждена (isolation_ok)"
    if record.get("isolation_problems") != []:
        return f"isolation_problems не пусты: {record.get('isolation_problems')!r}"
    if record.get("network_calls") != 0:
        return f"network_calls {record.get('network_calls')!r}, нужен 0"
    expected = answer_name(
        str(record.get("id")), str(record.get("model")), str(record.get("variant"))
    )
    if record.get("answer_path") != expected:
        return f"answer_path {record.get('answer_path')!r}, нужен {expected}"
    path = base_dir / expected
    if path.is_symlink():
        return f"{expected}: символическая ссылка"
    if not path.resolve().is_relative_to(base_dir.resolve()):
        return f"{expected}: вне каталога прогона"
    if not path.is_file():
        return f"нет файла ответа {expected}"
    data = path.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return f"{expected}: не UTF-8"
    if not text.strip():
        return f"пустой файл ответа {expected}"
    if record.get("answer_sha256") != hashlib.sha256(data).hexdigest():
        return f"{expected}: answer_sha256 записи не совпадает с файлом"
    return None


def run_records(data: object) -> list[Any]:
    """Записи прогона: runs.json — объект с полем runs."""
    records = data.get("runs") if isinstance(data, dict) else None
    if not isinstance(records, list):
        raise InputError("runs: нужен объект с полем runs — списком записей")
    return records


def load_runs(path: Path) -> dict[str, Any]:
    """runs.json: объект, runs — записи-объекты со строками id, model, variant."""
    data = load_json(path)
    try:
        records = run_records(data)
    except InputError as error:
        raise InputError(f"{path}: {error}") from error
    for index, record in enumerate(records):
        if not isinstance(record, dict) or not all(
            isinstance(record.get(key), str) for key in ("id", "model", "variant")
        ):
            raise InputError(
                f"{path}: запись {index} — нужен объект со строками id, model, variant"
            )
    return data


def check_runs(set_data: Mapping[str, Any], data: object, base_dir: Path) -> list[str]:
    """Ровно одна засчитанная запись на каждое сочетание; base_dir — каталог прогона.

    Запись, которая называет себя успешной (status ok, isolation_ok), но не
    засчитана — пустой или подменённый ответ, проблемы изоляции, — ошибка.
    """
    try:
        records = run_records(data)
    except InputError as error:
        return [str(error)]
    ids = [task["id"] for task in set_data["evals"]]
    good: dict[tuple[str, str, str], list[dict[str, Any]]] = {
        (task_id, model, variant): [] for task_id in ids for model, variant in COMBOS
    }
    errors: list[str] = []
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            errors.append(f"runs: запись {index}: не объект")
            continue
        key = (
            str(record.get("id")),
            str(record.get("model")),
            str(record.get("variant")),
        )
        if key not in good:
            errors.append(
                f"runs: запись {index}: неизвестное сочетание {' '.join(key)}"
            )
            continue
        status = record.get("status")
        if status not in ("ok", "failed"):
            errors.append(f"runs: запись {index}: status {status!r} — ok или failed")
            continue
        problem = run_problem(record, base_dir)
        if problem is None:
            good[key].append(record)
        elif status == "ok" and record.get("isolation_ok") is True:
            errors.append(f"runs: {' '.join(key)}: запись {index}: {problem}")
    for key, found in good.items():
        name = " ".join(key)
        if not found:
            errors.append(
                f"runs: {name}: нет успешного запуска с подтверждённой изоляцией"
            )
            continue
        if len(found) > 1:
            errors.append(
                f"runs: {name}: успешных запусков {len(found)}, нужен ровно один"
            )
            continue
        record = found[0]
        for field in ("skill_commit", "date"):
            if not _text(record.get(field)):
                errors.append(f"runs: {name}: нет поля {field}")
    return errors


def check_graded_answers(
    set_data: Mapping[str, Any],
    mapping: Mapping[str, Any],
    grading: Mapping[str, Any],
    records: Sequence[Mapping[str, Any]],
    base_dir: Path,
) -> list[str]:
    """Под каждой меткой оценён именно засчитанный ответ прогона (по sha256)."""
    accepted = {
        (r["id"], r["model"], r["variant"]): r
        for r in records
        if run_problem(r, base_dir) is None
    }
    graded = {entry["id"]: entry for entry in grading["tasks"]}
    errors: list[str] = []
    for task in set_data["evals"]:
        hashes = graded[task["id"]]["answer_sha256"]
        for label in LABELS:
            config = mapping[task["id"]][label]
            record = accepted.get((task["id"], config["model"], config["variant"]))
            if record is not None and hashes[label] != record["answer_sha256"]:
                errors.append(
                    f"grading: {task['id']} {label}: оценён не тот ответ, что"
                    f" {record['answer_path']} (answer_sha256)"
                )
    return errors


# --- сводка ------------------------------------------------------------------


def _decimal(value: float) -> Decimal:
    # repr даёт кратчайшую запись числа, как оно стоит в JSON: 11.88, а не
    # 11.8799999…; иначе граница допуска зависит от двоичного округления.
    return Decimal(repr(value)) if isinstance(value, float) else Decimal(value)


def number_passed(golden: float, tolerance: float, value: float | None) -> bool:
    """Число засчитано, если |x − golden| ≤ tolerance·|golden|; граница включена."""
    if value is None:
        return False
    gold = _decimal(golden)
    return abs(_decimal(value) - gold) <= _decimal(tolerance) * abs(gold)


Key = tuple[str, str, str]


def _outcomes(
    set_data: Mapping[str, Any],
    mapping: Mapping[str, Any],
    grading: Mapping[str, Any],
) -> tuple[dict[Key, dict[str, bool]], dict[Key, dict[str, float | None]]]:
    graded = {entry["id"]: entry["answers"] for entry in grading["tasks"]}
    passed: dict[Key, dict[str, bool]] = {}
    numbers: dict[Key, dict[str, float | None]] = {}
    for task in set_data["evals"]:
        for label in LABELS:
            config = mapping[task["id"]][label]
            key = (task["id"], config["model"], config["variant"])
            verdicts = graded[task["id"]][label]
            passed[key] = {}
            numbers[key] = {}
            for item in task["expectations"]:
                verdict = verdicts[item["id"]]
                if item["kind"] == "number":
                    golden = item["golden"]
                    value = verdict["value"]
                    numbers[key][item["id"]] = value
                    passed[key][item["id"]] = number_passed(
                        golden["value"], golden["rel_tolerance"], value
                    )
                else:
                    passed[key][item["id"]] = verdict
    return passed, numbers


def _share(passed: int, total: int) -> float | None:
    return round(passed / total, 4) if total else None


def _tally(values: Iterable[bool]) -> dict[str, Any]:
    items = list(values)
    passed = sum(items)
    return {"passed": passed, "total": len(items), "share": _share(passed, len(items))}


def _configuration(
    set_data: Mapping[str, Any],
    passed: Mapping[Key, Mapping[str, bool]],
    model: str,
    variant: str,
) -> dict[str, Any]:
    rows = [
        (task, item, passed[(task["id"], model, variant)][item["id"]])
        for task in set_data["evals"]
        for item in task["expectations"]
    ]
    total = _tally(ok for _, _, ok in rows)
    low, high = eval_stats.wilson_interval(total["passed"], total["total"])
    # Доменный набор — по доменам в порядке domains, трудный — по ловушкам.
    if suite_kind(set_data["suite"]) == "domain":
        group = "by_domain"
        values = [domain["id"] for domain in set_data["domains"]]
        of = _task_domain
    else:
        group, values, of = "by_trap", list(TRAP_TYPES), _task_trap
    return {
        "model": model,
        "variant": variant,
        **total,
        "interval_95": [round(low, 4), round(high, 4)],
        "by_kind": {
            kind: _tally(ok for _, item, ok in rows if item["kind"] == kind)
            for kind in KINDS
        },
        group: {
            value: _tally(ok for task, _, ok in rows if of(task) == value)
            for value in values
        },
    }


def _task_trap(task: Mapping[str, Any]) -> str:
    return str(task["trap"]["type"])


def _task_domain(task: Mapping[str, Any]) -> str:
    return str(task["domain"])


def _task_counts(
    task: Mapping[str, Any], passed: Mapping[Key, Mapping[str, bool]], model: str
) -> tuple[int, int, int]:
    with_skill = sum(passed[(task["id"], model, "with")].values())
    without = sum(passed[(task["id"], model, "without")].values())
    return with_skill, without, len(task["expectations"])


def _per_model(
    set_data: Mapping[str, Any],
    passed: Mapping[Key, Mapping[str, bool]],
    model: str,
) -> dict[str, Any]:
    pairs = [
        (
            passed[(task["id"], model, "with")][item["id"]],
            passed[(task["id"], model, "without")][item["id"]],
        )
        for task in set_data["evals"]
        for item in task["expectations"]
    ]
    only_with = sum(1 for a, b in pairs if a and not b)
    only_without = sum(1 for a, b in pairs if b and not a)
    counts = [_task_counts(task, passed, model) for task in set_data["evals"]]
    with_better = sum(1 for a, b, _ in counts if a > b)
    without_better = sum(1 for a, b, _ in counts if b > a)
    share_with = sum(a for a, _ in pairs) / len(pairs)
    share_without = sum(b for _, b in pairs) / len(pairs)
    return {
        "share_with": round(share_with, 4),
        "share_without": round(share_without, 4),
        "difference_pp": round((share_with - share_without) * 100, 1),
        "mcnemar": {
            "pairs": len(pairs),
            "only_with": only_with,
            "only_without": only_without,
            "p_value": eval_stats.binomial_two_sided(
                min(only_with, only_without), only_with + only_without
            ),
        },
        "sign_test": {
            "tasks": len(counts),
            "with_better": with_better,
            "without_better": without_better,
            "ties": len(counts) - with_better - without_better,
            "p_value": eval_stats.binomial_two_sided(
                min(with_better, without_better), with_better + without_better
            ),
        },
    }


def _models_compared(configurations: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    by_config = {(c["model"], c["variant"]): c for c in configurations}
    first, second = MODELS

    def compare(shares: Mapping[str, float | None]) -> dict[str, Any]:
        a, b = shares[first], shares[second]
        difference = None if a is None or b is None else round((a - b) * 100, 1)
        return {**shares, "difference_pp": difference}

    def exact(model: str, variant: str, kind: str | None = None) -> float | None:
        config = by_config[(model, variant)]
        tally = config["by_kind"][kind] if kind else config
        total = tally["total"]
        return tally["passed"] / total if total else None

    def rounded(value: float | None) -> float | None:
        return None if value is None else round(value, 4)

    by_variant: dict[str, Any] = {}
    by_kind: dict[str, Any] = {}
    for variant in VARIANTS:
        shares = {model: exact(model, variant) for model in MODELS}
        by_variant[variant] = {
            **{model: rounded(share) for model, share in shares.items()},
            "difference_pp": compare(shares)["difference_pp"],
        }
        by_kind[variant] = {}
        for kind in KINDS:
            kind_shares = {model: exact(model, variant, kind) for model in MODELS}
            by_kind[variant][kind] = {
                **{model: rounded(share) for model, share in kind_shares.items()},
                "difference_pp": compare(kind_shares)["difference_pp"],
            }
    return {
        "note": (
            f"Только описательно: доли и разница {first} − {second} в п. п.;"
            " проверки значимости между моделями нет. Оценщик — Opus, он может"
            " оценивать ответы Opus мягче."
        ),
        "by_variant": by_variant,
        "by_kind": by_kind,
    }


def _file_info(path: Path) -> dict[str, str]:
    return {"file": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def summarize(
    set_data: Mapping[str, Any],
    mapping: Mapping[str, Any],
    grading: Mapping[str, Any],
    records: Sequence[Mapping[str, Any]],
    inputs: Mapping[str, Any],
    base_dir: Path,
) -> dict[str, Any]:
    """Сводка по проверенным входам: порядок полей и записей не зависит от входа."""
    passed, numbers = _outcomes(set_data, mapping, grading)
    configurations = [
        _configuration(set_data, passed, model, variant) for model, variant in COMBOS
    ]
    good = [r for r in records if run_problem(r, base_dir) is None]
    dates = sorted(str(r["date"]) for r in good)
    tasks = []
    for task in set_data["evals"]:
        results = {}
        for model, variant in COMBOS:
            key = (task["id"], model, variant)
            results[f"{model}/{variant}"] = {
                **_tally(passed[key].values()),
                "criteria": dict(passed[key]),
                "numbers": dict(numbers[key]),
            }
        tasks.append(
            {
                "id": task["id"],
                "name": task["name"],
                **(
                    {"domain": task["domain"]}
                    if suite_kind(set_data["suite"]) == "domain"
                    else {"trap_type": task["trap"]["type"]}
                ),
                "results": results,
            }
        )
    no_gain: dict[str, list[dict[str, Any]]] = {}
    for model in MODELS:
        no_gain[model] = []
        for task in set_data["evals"]:
            with_skill, without, total = _task_counts(task, passed, model)
            if with_skill <= without:
                no_gain[model].append(
                    {
                        "id": task["id"],
                        "with": with_skill,
                        "without": without,
                        "total": total,
                    }
                )
    failed_everywhere = [
        {
            "id": task["id"],
            "criterion": item["id"],
            "kind": item["kind"],
            "text": item["text"],
        }
        for task in set_data["evals"]
        for item in task["expectations"]
        if not any(
            passed[(task["id"], model, variant)][item["id"]]
            for model, variant in COMBOS
        )
    ]
    return {
        "skill_name": set_data["skill_name"],
        "suite": set_data["suite"],
        "inputs": dict(inputs),
        "grader_model": grading["grader_model"],
        "models": list(MODELS),
        "variants": list(VARIANTS),
        "tasks_count": len(set_data["evals"]),
        "criteria_per_configuration": sum(
            len(task["expectations"]) for task in set_data["evals"]
        ),
        "runs": {
            "records": len(records),
            "failed_records": sum(
                1
                for r in records
                if not (r.get("status") == "ok" and r.get("isolation_ok") is True)
            ),
            "skill_commits": sorted({str(r["skill_commit"]) for r in good}),
            "first_date": dates[0] if dates else None,
            "last_date": dates[-1] if dates else None,
        },
        "number_rule": NUMBER_RULE,
        "by_configuration": configurations,
        "per_model": {model: _per_model(set_data, passed, model) for model in MODELS},
        "models_compared": _models_compared(configurations),
        "no_gain_tasks": no_gain,
        "failed_everywhere": failed_everywhere,
        "tasks": tasks,
    }


# --- команды -----------------------------------------------------------------


def set_fingerprint(
    set_path: Path, set_data: Mapping[str, Any], plugin_dir: Path
) -> str:
    """Отпечаток набора: sha256 по байтам JSON набора и каждого файла из files.

    Ответы, оценки и сводка сопоставимы, только если у них один отпечаток:
    правка приложения без правки JSON меняет условия задачи.
    """
    digest = hashlib.sha256()

    def add(name: str, data: bytes) -> None:
        digest.update(json.dumps([name, len(data)], ensure_ascii=False).encode())
        digest.update(data)

    add("set", set_path.read_bytes())
    for task in set_data["evals"]:
        for path in task.get("files", []):
            source = plugin_dir / posixpath.normpath(path)
            try:
                add(path, source.read_bytes())
            except OSError as error:
                raise InputError(
                    f"{source}: приложение не прочитано: {error}"
                ) from error
    return digest.hexdigest()


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """object_pairs_hook: повтор ключа — ошибка, а не молча последнее значение."""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"повтор ключа {key!r}")
        result[key] = value
    return result


def parse_json(text: str) -> Any:
    """JSON без повторов ключей: {"c1": false, "c1": true} — ошибка разбора."""
    return json.loads(text, object_pairs_hook=_unique_keys)


def load_json(path: Path) -> Any:
    try:
        return parse_json(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise InputError(f"{path}: нет файла") from error
    except (UnicodeDecodeError, ValueError) as error:
        raise InputError(f"{path}: не JSON: {error}") from error


def command_check_set(path: Path, plugin_dir: Path) -> int:
    try:
        data = load_json(path)
    except InputError as error:
        print(error)
        return 1
    errors = check_set(data, plugin_dir)
    for error in errors:
        print(error)
    if errors:
        print(f"ошибок: {len(errors)}")
        return 1
    print(f"набор в порядке: {len(data['evals'])} сценариев")
    return 0


def command_summarize(
    set_path: Path,
    mapping_path: Path,
    grading_path: Path,
    runs_path: Path,
    out: Path,
    plugin_dir: Path | None = None,
) -> int:
    plugin_dir = plugin_dir or set_path.resolve().parent.parent
    try:
        set_data = load_json(set_path)
        mapping = load_json(mapping_path)
        grading = load_json(grading_path)
        runs = load_runs(runs_path)
        for path, data in ((mapping_path, mapping), (grading_path, grading)):
            if not isinstance(data, dict):
                raise InputError(f"{path}: не объект JSON")
    except InputError as error:
        print(error, file=sys.stderr)
        return 2
    errors = check_set(set_data, None)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        print(f"сводка не записана: ошибок {len(errors)}", file=sys.stderr)
        return 1
    try:
        fingerprint = set_fingerprint(set_path, set_data, plugin_dir)
    except InputError as error:
        print(error, file=sys.stderr)
        return 2
    other = [
        str(path)
        for path, data in ((runs_path, runs), (grading_path, grading))
        if data.get("set_fingerprint") != fingerprint
    ]
    if other:
        print(
            f"отпечаток набора не совпадает с {set_path} и приложениями в"
            f" {plugin_dir}: {', '.join(other)} — от другой версии набора",
            file=sys.stderr,
        )
        return 2
    records = run_records(runs)
    base_dir = runs_path.parent
    errors = [
        *check_mapping(set_data, mapping),
        *check_grading(set_data, grading, mapping),
        *check_runs(set_data, runs, base_dir),
    ]
    if not errors:
        errors = check_graded_answers(set_data, mapping, grading, records, base_dir)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        print(f"сводка не записана: ошибок {len(errors)}", file=sys.stderr)
        return 1
    inputs = {
        "set": _file_info(set_path),
        "set_fingerprint": fingerprint,
        "mapping": _file_info(mapping_path),
        "grading": _file_info(grading_path),
        "runs": _file_info(runs_path),
    }
    summary = summarize(set_data, mapping, grading, records, inputs, base_dir)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    for config in summary["by_configuration"]:
        print(
            f"{config['model']} {config['variant']}:"
            f" {config['passed']}/{config['total']} = {config['share'] * 100:.1f}%"
        )
    for model, stats in summary["per_model"].items():
        print(
            f"{model}: со скиллом − без = {stats['difference_pp']:+.1f} п. п.,"
            f" McNemar p = {stats['mcnemar']['p_value']:.3f},"
            f" знаковый тест p = {stats['sign_test']['p_value']:.3f}"
        )
    print(f"сводка: {out}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Трудный набор: проверка и сводка")
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check-set", help="проверить правила набора")
    check.add_argument("set", type=Path, help="benchmark-hard-v1.json")
    check.add_argument("--plugin-dir", type=Path, required=True)
    summary = sub.add_parser("summarize", help="собрать benchmark.json")
    for name in ("--set", "--mapping", "--grading", "--runs", "--out"):
        summary.add_argument(name, type=Path, required=True)
    summary.add_argument(
        "--plugin-dir",
        type=Path,
        default=None,
        help="по умолчанию — два уровня над --set",
    )
    arguments = parser.parse_args(argv)
    if arguments.command == "check-set":
        return command_check_set(arguments.set, arguments.plugin_dir)
    return command_summarize(
        arguments.set,
        arguments.mapping,
        arguments.grading,
        arguments.runs,
        arguments.out,
        arguments.plugin_dir,
    )


if __name__ == "__main__":
    raise SystemExit(main())
