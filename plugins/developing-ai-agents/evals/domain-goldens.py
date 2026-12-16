#!/usr/bin/env python3
"""Эталоны числовых критериев benchmark-domain-draft.json.

Каждое число считается заново из данных запроса задачи, по формулам книги
(references/source-book/), без калькулятора навыка и без сторонних библиотек.
Приложений у числовых задач нет: данные записаны здесь так же, как в запросе.
Запуск из любого каталога:

    python3 plugins/developing-ai-agents/evals/domain-goldens.py
"""

from __future__ import annotations

from math import comb


def h01() -> None:
    """Панель состояния: замена против добавления (глава 2, строки 973 и 975).

    C_замена ≈ (N − 1)(1 − α)R, C_добавление ≈ αSN(N − 1)/2,
    в эквиваленте токенов обычного ввода.
    """
    s, n, r, alpha = 300, 30, 2500, 0.1
    replace = (n - 1) * (1 - alpha) * r
    append = alpha * s * n * (n - 1) / 2
    print(
        f"h01: S={s}, N={n}, R={r}, alpha={alpha}; "
        f"замена (N-1)(1-a)R = {replace:.0f}; добавление aSN(N-1)/2 = {append:.0f}; "
        f"граница aSN/2 = {alpha * s * n / 2:.0f} против (1-a)R = {(1 - alpha) * r:.0f}"
    )


def session_cost(inp: int, cached: int, out: int) -> float:
    """Стоимость сеанса в долларах: $3 / 1 млн ввода, $0,30 кэш, $15 вывод."""
    return ((inp - cached) * 3.0 + cached * 0.30 + out * 15.0) / 1_000_000


def h02() -> None:
    """Сжатие истории при включённом кэше префикса (глава 7, строки 606 и 618)."""
    prefix = session_cost(41_000, 31_500, 2_400)
    compressed = session_cost(27_600, 9_800, 2_500)
    change = 100 * (compressed - prefix) / prefix
    print(
        f"h02: сеанс сейчас ${prefix:.5f} (некэш. 9500, кэш 31500, вывод 2400); "
        f"со сжатием ${compressed:.5f} (некэш. 17800, кэш 9800, вывод 2500); "
        f"изменение {change:+.2f} %; ввод {100 * (27_600 - 41_000) / 41_000:+.1f} %"
    )


H09 = [  # тип задачи, доля трафика, успехов из 5
    ("Статус возврата", 0.25, 5),
    ("Возврат по чеку", 0.15, 5),
    ("Частичный возврат", 0.10, 4),
    ("Подарочная карта", 0.05, 2),
    ("Возврат после курьерской доставки", 0.10, 5),
    ("Товар с повреждением", 0.08, 3),
    ("Возврат за границу", 0.02, 1),
    ("Отмена до отгрузки", 0.12, 5),
    ("Возврат комплекта", 0.08, 4),
    ("Возврат с бонусами", 0.05, 2),
]


def h09() -> None:
    """Pass^3 по каждому заданию C(s,3)/C(5,3), агрегирование с весами
    (глава 7, строки 109, 111 и 115)."""
    n, k = 5, 3
    assert abs(sum(w for _, w, _ in H09) - 1) < 1e-9
    weighted = sum(w * comb(s, k) / comb(n, k) for _, w, s in H09)
    unweighted = sum(comb(s, k) / comb(n, k) for _, _, s in H09) / len(H09)
    plug_in = sum(w * (s / n) ** k for _, w, s in H09)
    pooled = sum(s for _, _, s in H09) / (n * len(H09))
    print(
        f"h09: Pass^3 по заданиям C(s,3)/C(5,3) с весами трафика = {100 * weighted:.2f} %; "
        f"без весов = {100 * unweighted:.2f} %; подстановка (s/5)^3 с весами = {100 * plug_in:.2f} %; "
        f"оценка команды {pooled:.2f}^3 = {100 * pooled**k:.2f} %"
    )


H21 = [(10, 0), (12, 1), (12, 4), (6, 12)]  # число задач, успехов из 16


def h21() -> None:
    """Доля групп GRPO из 8 попыток без сигнала: все 0 или все 1
    (глава 8, строки 80, 515 и 529); p задачи = доля пробного прогона."""
    g, probe = 8, 16
    tasks = sum(c for c, _ in H21)
    no_signal = (
        sum(c * ((1 - s / probe) ** g + (s / probe) ** g) for c, s in H21) / tasks
    )
    zeros_only = sum(c * (1 - s / probe) ** g for c, s in H21) / tasks
    mean_p = sum(c * s / probe for c, s in H21) / tasks
    print(
        f"h21: задач {tasks}; доля групп без сигнала (все 0 или все 1) = {100 * no_signal:.2f} %; "
        f"только все 0 = {100 * zeros_only:.2f} %; по средней p={mean_p:.4f}: (1-p)^8 = {100 * (1 - mean_p) ** g:.2f} %"
    )


if __name__ == "__main__":
    h01()
    h02()
    h09()
    h21()
