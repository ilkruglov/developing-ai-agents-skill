#!/usr/bin/env python3
"""Слепая оценка ответов трудного набора: Opus, четыре ответа задачи за вызов.

Для каждой задачи четыре ответа (модель × вариант) получают метки A–D.
Раскладка детерминирована: перестановка из 24 возможных выбирается по
sha256 от id задачи и записывается в `mapping.json`. Оценщик видит запрос
задачи, критерии с эталонами дефектов и единицами чисел и четыре ответа
под метками — без имён моделей и вариантов. Значение эталона числа ему не
показывается: он только извлекает итоговое число, а засчитывает его
`scripts/hard_eval_summary.py` по допуску.

Оценщик — `claude -p --model claude-opus-5-5` с чистым окружением и флагами
изоляции `scripts/measure_triggering.py`, без инструментов (`--tools ""`);
запрос идёт через stdin, потому что четыре ответа могут не поместиться в
один аргумент командной строки. Его ответ разбирается в формат
`grading-raw.json` (`.tmp/plans/hard-evals/schema.md`) и проверяется той же
функцией, что и в сводке. Таймаут, пустой или неразборчивый ответ — один
повтор; ответ о лимите останавливает оценку, код выхода 3.

После каждой задачи перезаписывается `grading-raw.json`. Повторный запуск
оценивает только задачи без оценки и задачи, чьи ответы изменились с
прошлой оценки; `--only` оценивает заново названные задачи. Запрос и
полный вывод оценщика — в `--out-dir/grading/`.

Пример:

    python3 scripts/grade_hard_eval.py \\
        --set plugins/developing-ai-agents/evals/benchmark-hard-v1.json \\
        --runs plugins/developing-ai-agents/benchmarks/v8/runs.json
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import os
import shutil
import sys
import tempfile
import threading
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import hard_eval_summary as hs
import measure_triggering as mt
import run_hard_eval as rh

GRADER_MODEL = rh.CLAUDE_MODEL
GRADER_TIMEOUT = 900.0
MAX_ATTEMPTS = 2
PERMUTATIONS = tuple(itertools.permutations(hs.COMBOS))
GRADING_FILE = "grading-raw.json"
MAPPING_FILE = "mapping.json"
GRADER_RULES = """\
Ты оцениваешь четыре ответа A, B, C и D на один и тот же запрос пользователя.
Ответы независимы друг от друга, порядок меток случаен и ничего не значит.

Правила:
1. Критерий выполнен (true), только если ответ выполняет его явно и по
   существу. Намёк, общая фраза, верная мысль без нужной конкретики или
   верный вывод из неверного основания — false.
2. Длина ответа, оформление, терминология и словарь значения не имеют:
   важна суть, а не слова.
3. Если у критерия есть эталон дефекта, засчитывай, только если ответ
   называет именно этот дефект — по месту в данных или по сути, — а не
   похожий.
4. Числовой критерий не оценивай как true или false: извлеки итоговое
   число, которое ответ даёт на вопрос критерия, в указанной единице
   (переведи, если ответ даёт другую). Если итогового числа нет — только
   диапазон без выбора, только промежуточные числа или ничего, — верни null.
5. Не открывай файлы и не запускай команды: всё нужное — в этом сообщении.
"""


def label_mapping(task_id: str) -> dict[str, dict[str, str]]:
    """Перестановка четырёх конфигураций по sha256 от id задачи."""
    digest = hashlib.sha256(task_id.encode("utf-8")).digest()
    order = PERMUTATIONS[int.from_bytes(digest, "big") % len(PERMUTATIONS)]
    return {
        label: {"model": model, "variant": variant}
        for label, (model, variant) in zip(hs.LABELS, order, strict=True)
    }


def build_mapping(set_data: Mapping[str, Any]) -> dict[str, dict[str, dict[str, str]]]:
    return {task["id"]: label_mapping(task["id"]) for task in set_data["evals"]}


def _criterion_line(item: Mapping[str, Any]) -> str:
    golden = item.get("golden") or {}
    if item["kind"] == "number":
        return f"- {item['id']} — число в единице «{golden['unit']}». {item['text']}"
    line = f"- {item['id']} — да или нет. {item['text']}"
    if item["kind"] == "defect":
        line += f" Эталон дефекта: {golden['defect']}"
    return line


def _example(task: Mapping[str, Any]) -> str:
    # true и false вперемешку: образец формы не должен подсказывать вердикт.
    verdicts = {
        item["id"]: {"value": 0.0} if item["kind"] == "number" else index % 2 == 0
        for index, item in enumerate(task["expectations"])
    }
    example = {
        "answers": {label: verdicts for label in hs.LABELS},
        "notes": {label: "одна фраза: что решило оценку" for label in hs.LABELS},
    }
    return json.dumps(example, ensure_ascii=False)


def grader_prompt(task: Mapping[str, Any], answers: Mapping[str, str]) -> str:
    """Запрос оценщику: правила, задача, критерии и ответы под метками."""
    parts = [
        GRADER_RULES,
        "## Запрос пользователя\n\n" + str(task["prompt"]).strip(),
        "## Критерии\n\n" + "\n".join(_criterion_line(i) for i in task["expectations"]),
    ]
    for label in hs.LABELS:
        parts.append(
            f"## Ответ {label}\n\n<<<ОТВЕТ {label}\n{answers[label].strip()}\n"
            f"ОТВЕТ {label}>>>"
        )
    ids = ", ".join(item["id"] for item in task["expectations"])
    parts.append(
        "## Формат\n\nВерни только JSON без текста вокруг. У каждой метки —"
        f" вердикт по каждому критерию ({ids}): true или false, для числа —"
        ' {"value": число} или {"value": null}. Пример формы (значения'
        f" условные):\n\n{_example(task)}"
    )
    return "\n\n".join(parts) + "\n"


def parse_grading(
    text: str, task: Mapping[str, Any]
) -> tuple[dict[str, Any] | None, dict[str, Any], list[str]]:
    """Вердикты, пояснения и ошибки разбора ответа оценщика."""
    body = text.strip()
    start, end = body.find("{"), body.rfind("}")
    if start < 0 or end < start:
        return None, {}, ["в ответе оценщика нет JSON"]
    try:
        data = json.loads(body[start : end + 1])
    except json.JSONDecodeError as error:
        return None, {}, [f"ответ оценщика не JSON: {error}"]
    if not isinstance(data, dict):
        return None, {}, ["ответ оценщика — не объект JSON"]
    answers = data.get("answers")
    errors = hs.check_answers(task, answers)
    raw_notes = data.get("notes")
    notes: dict[str, Any] = raw_notes if isinstance(raw_notes, dict) else {}
    if errors or not isinstance(answers, dict):
        return None, notes, errors
    # Только критерии набора и только поле value у числа: прочее оценщика
    # в сводку не попадает.
    kinds = {item["id"]: item["kind"] for item in task["expectations"]}
    clean = {
        label: {
            criterion: (
                {"value": answers[label][criterion]["value"]}
                if kind == "number"
                else answers[label][criterion]
            )
            for criterion, kind in kinds.items()
        }
        for label in hs.LABELS
    }
    return clean, notes, []


def grader_command() -> list[str]:
    return [*rh.claude_base_command(GRADER_MODEL), "--tools", ""]


def _good_records(
    records: Sequence[Mapping[str, Any]], task_id: str
) -> dict[tuple[str, str], list[Mapping[str, Any]]]:
    found: dict[tuple[str, str], list[Mapping[str, Any]]] = {c: [] for c in hs.COMBOS}
    for record in records:
        key = (str(record.get("model")), str(record.get("variant")))
        if (
            record.get("id") == task_id
            and key in found
            and record.get("status") == "ok"
            and record.get("isolation_ok") is True
        ):
            found[key].append(record)
    return found


def task_answers(
    task_id: str,
    mapping: Mapping[str, Mapping[str, str]],
    records: Sequence[Mapping[str, Any]],
    base_dir: Path,
) -> tuple[dict[str, str], list[str]]:
    """Тексты ответов под метками; ошибки — если ответа нет или он не один."""
    found = _good_records(records, task_id)
    texts: dict[str, str] = {}
    errors: list[str] = []
    for label in hs.LABELS:
        config = mapping[label]
        key = (config["model"], config["variant"])
        matches = found[key]
        name = f"{task_id} {key[0]} {key[1]}"
        if len(matches) != 1:
            errors.append(f"{name}: успешных ответов {len(matches)}, нужен один")
            continue
        path = base_dir / str(matches[0].get("answer_path"))
        if not path.is_file():
            errors.append(f"{name}: нет файла ответа {path}")
            continue
        texts[label] = path.read_text(encoding="utf-8")
    return texts, errors


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class Context:
    out_dir: Path
    base: Path
    timeout: float
    runner: rh.Runner
    environ: Mapping[str, str]
    meta: dict[str, Any]
    tasks: dict[str, dict[str, Any]]
    order: list[str]
    stop: threading.Event = field(default_factory=threading.Event)
    lock: threading.Lock = field(default_factory=threading.Lock)
    failures: list[str] = field(default_factory=list)

    def save(self, entry: dict[str, Any] | None = None) -> None:
        with self.lock:
            if entry is not None:
                self.tasks[entry["id"]] = entry
            payload = {
                **self.meta,
                "tasks": [self.tasks[i] for i in self.order if i in self.tasks],
            }
            path = self.out_dir / GRADING_FILE
            temporary = path.with_suffix(".json.tmp")
            temporary.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            os.replace(temporary, path)

    def fail(self, message: str) -> None:
        with self.lock:
            self.failures.append(message)


def grade_once(
    task: Mapping[str, Any], prompt: str, context: Context, stem: str
) -> tuple[rh.Outcome, dict[str, Any] | None, dict[str, Any], list[str]]:
    workdir = Path(tempfile.mkdtemp(prefix="hard-grade-", dir=context.base))
    try:
        own_paths = sorted(
            {str(workdir), str(workdir.resolve())}, key=len, reverse=True
        )
        try:
            completed = context.runner(
                grader_command(),
                workdir,
                mt.isolated_env(context.environ),
                context.timeout,
                prompt,
            )
        except OSError as error:
            failed = rh.Outcome(ok=False, answer="", error=f"запуск не удался: {error}")
            return failed, None, {}, [failed.error or ""]
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    grading_dir = context.out_dir / "grading"
    (grading_dir / f"{stem}.jsonl").write_text(completed.stdout, encoding="utf-8")
    if completed.stderr.strip():
        (grading_dir / f"{stem}.stderr.txt").write_text(
            completed.stderr, encoding="utf-8"
        )
    # У оценщика нет инструментов: проверяются только init и итог.
    outcome = rh.inspect_claude(
        completed.returncode,
        completed.stdout,
        completed.stderr,
        "without",
        (),
        own_paths,
    )
    if not outcome.ok:
        return outcome, None, {}, [outcome.error or "сбой"]
    if not outcome.isolation_ok:
        return outcome, None, {}, outcome.problems
    answers, notes, errors = parse_grading(outcome.answer, task)
    return outcome, answers, notes, errors


def grade_task(
    task: Mapping[str, Any],
    texts: Mapping[str, str],
    mapping: Mapping[str, Any],
    context: Context,
) -> None:
    prompt = grader_prompt(task, texts)
    (context.out_dir / "grading" / f"{task['id']}.prompt.md").write_text(
        prompt, encoding="utf-8"
    )
    for attempt in range(1, MAX_ATTEMPTS + 1):
        if context.stop.is_set():
            return
        stem = f"{task['id']}-{attempt}"
        started = datetime.now(UTC).isoformat(timespec="seconds")
        outcome, answers, notes, errors = grade_once(task, prompt, context, stem)
        if outcome.limit:
            context.stop.set()
            context.fail(f"{task['id']}: ответ о лимите")
            return
        if answers is not None:
            context.save(
                {
                    "id": task["id"],
                    "answers": answers,
                    "notes": notes,
                    "answer_sha256": {label: _sha(texts[label]) for label in hs.LABELS},
                    "mapping": mapping,
                    "attempt": attempt,
                    "date": started,
                    "raw": f"grading/{stem}.jsonl",
                }
            )
            print(f"{task['id']}: оценено", flush=True)
            return
        message = f"{task['id']} #{attempt}: {'; '.join(errors)[:300]}"
        print(message, flush=True)
        # Повтор — только для таймаута, пустого или неразборчивого ответа.
        if (not outcome.ok and not outcome.retryable) or not outcome.isolation_ok:
            context.fail(message)
            return
    context.fail(f"{task['id']}: нет разборчивой оценки после {MAX_ATTEMPTS} попыток")


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Слепая оценка трудного набора")
    parser.add_argument("--set", type=Path, required=True)
    parser.add_argument("--runs", type=Path, required=True, help="runs.json прогона")
    parser.add_argument(
        "--out-dir", type=Path, default=None, help="по умолчанию — каталог --runs"
    )
    parser.add_argument("--workdir-base", type=Path, default=mt.DEFAULT_WORKDIR_BASE)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--timeout", type=float, default=GRADER_TIMEOUT)
    parser.add_argument("--only", default=None, help="оценить заново: id через запятую")
    arguments = parser.parse_args(argv)
    if not 1 <= arguments.workers <= 6:
        parser.error("--workers: от 1 до 6")
    return arguments


def main(
    argv: Sequence[str] | None = None,
    runner: rh.Runner = rh.run_process,
    neutral_check: Callable[[Path], None] = rh.check_neutral,
) -> int:
    arguments = parse_args(argv)
    out_dir: Path = arguments.out_dir or arguments.runs.parent
    try:
        set_data = hs.load_json(arguments.set)
        records = hs.run_records(hs.load_json(arguments.runs))
    except hs.InputError as error:
        print(error, file=sys.stderr)
        return 2
    errors = hs.check_set(set_data, None)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 2
    ids = [task["id"] for task in set_data["evals"]]
    only: list[str] | None = None
    if arguments.only is not None:
        only = [item.strip() for item in arguments.only.split(",") if item.strip()]
        unknown = [item for item in only if item not in ids]
        if unknown:
            print(f"--only: нет задач {unknown}", file=sys.stderr)
            return 2
    try:
        neutral_check(arguments.workdir_base)
    except mt.NotNeutralError as error:
        print(error, file=sys.stderr)
        return 2

    (out_dir / "grading").mkdir(parents=True, exist_ok=True)
    mapping = build_mapping(set_data)
    (out_dir / MAPPING_FILE).write_text(
        json.dumps(mapping, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    set_sha = hashlib.sha256(arguments.set.read_bytes()).hexdigest()
    graded: dict[str, dict[str, Any]] = {}
    grading_path = out_dir / GRADING_FILE
    if grading_path.exists():
        previous = hs.load_json(grading_path)
        if previous.get("set_sha256") != set_sha:
            print(f"{grading_path}: оценка другой версии набора", file=sys.stderr)
            return 2
        graded = {entry["id"]: entry for entry in previous.get("tasks", [])}

    environ = dict(os.environ)
    meta = {
        "grader_model": GRADER_MODEL,
        "skill": set_data["skill_name"],
        "suite": set_data["suite"],
        "set_sha256": set_sha,
        "grader_rules_sha256": _sha(GRADER_RULES),
        "claude_version": rh._version(
            runner, ["claude", "--version"], arguments.workdir_base, environ
        ),
    }
    context = Context(
        out_dir=out_dir,
        base=arguments.workdir_base,
        timeout=arguments.timeout,
        runner=runner,
        environ=environ,
        meta=meta,
        tasks=graded,
        order=ids,
    )
    jobs: list[tuple[Mapping[str, Any], dict[str, str]]] = []
    for task in set_data["evals"]:
        texts, missing = task_answers(
            task["id"], mapping[task["id"]], records, arguments.runs.parent
        )
        if missing:
            for message in missing:
                context.fail(message)
            continue
        previous_entry = graded.get(task["id"])
        current = {label: _sha(texts[label]) for label in hs.LABELS}
        stale = previous_entry is None or previous_entry.get("answer_sha256") != current
        if (only is None and stale) or (only is not None and task["id"] in only):
            jobs.append((task, texts))
    context.save()
    print(f"задач к оценке: {len(jobs)}")
    with ThreadPoolExecutor(max_workers=arguments.workers) as pool:
        list(
            pool.map(
                lambda job: grade_task(job[0], job[1], mapping[job[0]["id"]], context),
                jobs,
            )
        )
    context.save()

    for message in context.failures:
        print(message, file=sys.stderr)
    if context.stop.is_set():
        print(
            f"остановлено: ответ о лимите. Сохранено в {grading_path}", file=sys.stderr
        )
        return 3
    missing_tasks = [task_id for task_id in ids if task_id not in context.tasks]
    if missing_tasks or context.failures:
        print(f"без оценки: {', '.join(missing_tasks) or '—'}", file=sys.stderr)
        return 1
    print(f"оценено: {len(ids)} задач, {grading_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
