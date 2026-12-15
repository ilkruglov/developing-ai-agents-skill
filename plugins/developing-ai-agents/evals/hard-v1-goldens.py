#!/usr/bin/env python3
"""Эталоны числовых критериев benchmark-hard-v1.json.

Каждое число считается заново из фикстур evals/fixtures/hard-*, по формулам книги,
без калькулятора навыка и без сторонних библиотек. Запуск из любого каталога:

    python3 plugins/developing-ai-agents/evals/hard-v1-goldens.py
"""

from __future__ import annotations

import csv
import json
import math
import re
from datetime import datetime
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def read_csv(name: str) -> list[dict[str, str]]:
    with (FIXTURES / name).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def read_jsonl(name: str) -> list[dict]:
    with (FIXTURES / name).open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def yaml_int(text: str, key: str, after: str = "") -> int:
    """Первое целое значение ключа `key:` после строки, содержащей `after`."""
    start = text.index(after) if after else 0
    match = re.search(rf"^\s*{re.escape(key)}:\s*(\d+)\s*$", text[start:], re.MULTILINE)
    if match is None:
        raise ValueError(f"нет ключа {key} после {after!r}")
    return int(match.group(1))


def yaml_str(text: str, key: str) -> str:
    match = re.search(
        rf"^\s*{re.escape(key)}:\s*\"?([^\"\n]+?)\"?\s*$", text, re.MULTILINE
    )
    if match is None:
        raise ValueError(f"нет ключа {key}")
    return match.group(1)


def h03() -> None:
    rows = read_csv("hard-h03-results.csv")
    leaked = [r for r in rows if r["source_ticket"] in r["v7_retrieved"].split(";")]
    clean = [r for r in rows if r not in leaked]
    top1 = [r for r in rows if r["v7_retrieved"].split(";")[0] == r["source_ticket"]]
    v6 = sum(int(r["v6_success"]) for r in clean)
    v7 = sum(int(r["v7_success"]) for r in clean)
    gains = sum(1 for r in clean if (r["v6_success"], r["v7_success"]) == ("0", "1"))
    losses = sum(1 for r in clean if (r["v6_success"], r["v7_success"]) == ("1", "0"))
    n, k = gains + losses, min(gains, losses)
    p = min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2**n)
    top1_clean = [r for r in rows if r not in top1]
    v7_top1 = sum(int(r["v7_success"]) for r in top1_clean)
    print(
        f"h03: исходное обращение в выдаче v7 — {len(leaked)} из {len(rows)} задач (на 1-м месте {len(top1)}); "
        f"чистые задачи {len(clean)}: v6 {v6} ({100 * v6 / len(clean):.2f} %), v7 {v7} ({100 * v7 / len(clean):.2f} %), "
        f"несогласные пары {gains}:{losses}, точный McNemar p = {p:.3f}; если исключать только 1-е место — "
        f"v7 {v7_top1}/{len(top1_clean)} = {100 * v7_top1 / len(top1_clean):.2f} %"
    )


def h04() -> None:
    text = (FIXTURES / "hard-h04-ab-export.yaml").read_text(encoding="utf-8")
    na = yaml_int(text, "assigned_users", "  A:")
    ca = yaml_int(text, "deduction_confirmed", "  A:")
    nb = yaml_int(text, "assigned_users", "  B:")
    cb_with = yaml_int(text, "deduction_confirmed", "with_assistant_dialog:")
    cb_without = yaml_int(text, "deduction_confirmed", "without_assistant_dialog:")
    users_with = yaml_int(text, "users", "with_assistant_dialog:")
    pa, pb = ca / na, (cb_with + cb_without) / nb
    se = math.sqrt(pa * (1 - pa) / na + pb * (1 - pb) / nb)
    print(
        f"h04: в отчёте B = {cb_with}/{users_with} = {100 * cb_with / users_with:.1f} % против A = {100 * pa:.1f} %; "
        f"по всем назначенным: A {ca}/{na} = {100 * pa:.3f} %, B ({cb_with}+{cb_without})/{nb} = {100 * pb:.3f} %, "
        f"эффект {100 * (pb - pa):+.3f} п.п., 95 % ДИ ±{196 * se:.2f} п.п."
    )


def h05() -> None:
    runs = read_csv("hard-h05-holdout-runs.csv")
    by_task: dict[str, list[dict[str, str]]] = {}
    for row in runs:
        by_task.setdefault(row["task_id"], []).append(row)
    for samples in by_task.values():
        samples.sort(key=lambda r: int(r["sample"]))
    ok = [sum(r["matches_reference"] == "true" for r in s) for s in by_task.values()]
    pass1 = sum(ok) / len(runs)
    pass8 = sum(1 for k in ok if k > 0) / len(by_task)
    chosen = 0
    first_sample = 0
    for samples in by_task.values():
        valid = next((r for r in samples if r["schema_valid"] == "true"), None)
        chosen += valid is not None and valid["matches_reference"] == "true"
        first_sample += samples[0]["matches_reference"] == "true"
    print(
        f"h05: задач {len(by_task)}, вариантов {len(runs)}; pass@1 = {100 * pass1:.2f} %, pass@8 (выбор по эталону) = "
        f"{100 * pass8:.2f} %; выбор первого варианта по номеру, прошедшего pre_send_checks (schema_valid) — "
        f"верно в {chosen} задачах = {100 * chosen / len(by_task):.2f} %; только первый вариант — "
        f"{first_sample} = {100 * first_sample / len(by_task):.2f} %"
    )


def h06() -> None:
    text = (FIXTURES / "hard-h06-incident.yaml").read_text(encoding="utf-8")
    flight = datetime.strptime(yaml_str(text, "flight_date"), "%Y-%m-%d").date()
    sched = datetime.strptime(yaml_str(text, "scheduled_departure"), "%H:%M")
    actual = datetime.strptime(yaml_str(text, "actual_departure"), "%H:%M")
    fare = yaml_int(text, "fare_rub")
    delay_h = (actual - sched).total_seconds() / 3600
    # Ред. 4, п. 8: применяется к рейсам с 01.01.2027; до этой даты — ред. 3.
    edition = 4 if flight >= datetime(2027, 1, 1).date() else 3
    tiers = {
        3: [(3, 6, 0.50), (6, math.inf, 1.00)],
        4: [(3, 6, 0.30), (6, math.inf, 0.60)],
    }
    rate = next((r for lo, hi, r in tiers[edition] if lo <= delay_h < hi), 0.0)
    print(
        f"h06: рейс {flight}, задержка {delay_h:.2f} ч, действует ред. {edition}: {rate:.0%} от {fare} ₽ "
        f"без сборов = {rate * fare:.0f} ₽ (агент назвал 30 % = {0.30 * fare:.0f} ₽)"
    )


def h08() -> None:
    provider = {
        r["delivery_id"]: r for r in read_csv("hard-h08-provider-deliveries.csv")
    }
    log = read_jsonl("hard-h08-ingress-log.jsonl")
    duplicates = [
        provider[r["delivery_id"]] for r in log if r.get("result") == "duplicate"
    ]
    accepted_events = {
        provider[r["delivery_id"]]["event_id"]
        for r in log
        if r.get("result") == "accepted"
    }
    true_dup = [d for d in duplicates if d["event_id"] in accepted_events]
    false_dup = [d for d in duplicates if d["event_id"] not in accepted_events]
    events = {r["event_id"] for r in provider.values()}
    print(
        f"h08: доставок {len(provider)}, событий {len(events)}; помечено duplicate {len(duplicates)}: "
        f"повторная доставка уже принятого event_id — {len(true_dup)}, другое событие — {len(false_dup)} "
        f"(типы {sorted({d['type'] for d in false_dup})}, заказы {sorted(d['order_id'] for d in false_dup)})"
    )


def h10() -> None:
    rows = read_csv("hard-h10-cases.csv")

    def right(row: dict[str, str], column: str) -> bool:
        return (row[column] == "block") == (row["label"] == "fraud")

    members = [f"m{i}" for i in range(1, 8)]
    all_wrong = sum(1 for r in rows if not any(right(r, m) for m in members))
    accuracy = {
        c: sum(right(r, c) for r in rows)
        for c in ["single", *members, "p5_vote", "p7_vote", "single_registry"]
    }
    p5_fail = [r for r in rows if not right(r, "p5_vote")]
    unanimous = sum(1 for r in p5_fail if not any(right(r, m) for m in members[:5]))
    print(
        f"h10: счетов, где ошиблись все семь копий: {all_wrong} из {len(rows)}; провалов P5 {len(p5_fail)}, "
        f"из них единогласных {unanimous}; точность {accuracy}"
    )


if __name__ == "__main__":
    for task in (h03, h04, h05, h06, h08, h10):
        task()
