"""Отчёт в Excel: товары, изменения цен, сводка по категориям."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from statistics import mean

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from history import DOWN, GONE, NEW, UP, Change
from scraper import Product

HEADER_FILL = PatternFill("solid", fgColor="1F3A5F")
HEADER_FONT = Font(bold=True, color="FFFFFF")
FILLS = {
    UP: PatternFill("solid", fgColor="F8D7DA"),
    DOWN: PatternFill("solid", fgColor="D4EDDA"),
    NEW: PatternFill("solid", fgColor="FFF3CD"),
    GONE: PatternFill("solid", fgColor="E2E3E5"),
}
LINK_FONT = Font(color="0563C1", underline="single")


def _table(ws, headers: list[str], widths: list[int]) -> None:
    ws.append(headers)
    for i, w in enumerate(widths, 1):
        cell = ws.cell(row=1, column=i)
        cell.fill, cell.font = HEADER_FILL, HEADER_FONT
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.row_dimensions[1].height = 30
    ws.freeze_panes = "A2"


def _finish(ws) -> None:
    if ws.max_row > 1:
        ws.auto_filter.ref = ws.dimensions


def _link(cell, url: str) -> None:
    cell.value, cell.hyperlink, cell.font = "открыть", url, LINK_FONT


def build_report(path: str, products: list[Product], changes: list[Change],
                 first_prices: dict[str, float], *, site: str, currency: str,
                 now: datetime, first_run: bool) -> None:
    wb = Workbook()
    money = f'#,##0.00 "{currency}"'
    by_url = {c.url: c for c in changes}

    # --- Товары ---
    ws = wb.active
    ws.title = "Товары"
    _table(ws, ["Категория", "Название", f"Цена, {currency}", "Было", "Изменение",
                "Наличие", "Рейтинг", "Ссылка"], [22, 55, 13, 13, 12, 16, 10, 10])
    for p in sorted(products, key=lambda x: (x.category, x.title)):
        was = first_prices.get(p.url)
        delta = (p.price - was) / was if was and p.price is not None and was != p.price else None
        ws.append([p.category, p.title, p.price, was if delta is not None else None, delta,
                   p.availability, "★" * p.rating if p.rating else ""])
        r = ws.max_row
        ws.cell(r, 3).number_format = ws.cell(r, 4).number_format = money
        ws.cell(r, 5).number_format = '+0.0%;-0.0%'
        _link(ws.cell(r, 8), p.url)
        change = by_url.get(p.url)
        if change and not first_run:
            for col in range(1, 8):
                ws.cell(r, col).fill = FILLS[change.kind]
    _finish(ws)

    # --- Изменения ---
    ws = wb.create_sheet("Изменения")
    _table(ws, ["Что случилось", "Категория", "Название", "Было", "Стало", "Изменение", "Ссылка"],
           [20, 22, 55, 13, 13, 12, 10])
    shown = [] if first_run else changes
    order = {DOWN: 0, UP: 1, NEW: 2, GONE: 3}
    for c in sorted(shown, key=lambda c: (order[c.kind], c.percent or 0)):
        ws.append([c.kind, c.category, c.title, c.old, c.new, c.percent])
        r = ws.max_row
        ws.cell(r, 4).number_format = ws.cell(r, 5).number_format = money
        ws.cell(r, 6).number_format = '+0.0%;-0.0%'
        _link(ws.cell(r, 7), c.url)
        for col in range(1, 7):
            ws.cell(r, col).fill = FILLS[c.kind]
    if first_run:
        ws.append(["Первый запуск: цены сохранены. Изменения появятся при следующем запуске."])
    elif not changes:
        ws.append(["С прошлого запуска изменений нет."])
    _finish(ws)

    # --- Сводка ---
    ws = wb.create_sheet("Сводка", 0)
    ws.column_dimensions["A"].width = 30
    for col in "BCDE":
        ws.column_dimensions[col].width = 16
    ws["A1"] = "Мониторинг цен"
    ws["A1"].font = Font(bold=True, size=16)
    counts = defaultdict(int)
    for c in shown:
        counts[c.kind] += 1
    info = [("Сайт", site), ("Дата", now.strftime("%d.%m.%Y %H:%M")),
            ("Товаров", len(products)),
            ("Подешевели", counts[DOWN]), ("Подорожали", counts[UP]),
            ("Новые", counts[NEW]), ("Пропали", counts[GONE])]
    for i, (k, v) in enumerate(info, start=3):
        ws.cell(i, 1, k).font = Font(bold=True)
        ws.cell(i, 2, v)

    top = len(info) + 4
    headers = ["Категория", "Товаров", "Мин. цена", "Средняя", "Макс. цена"]
    for i, h in enumerate(headers, 1):
        cell = ws.cell(top, i, h)
        cell.fill, cell.font = HEADER_FILL, HEADER_FONT
    groups = defaultdict(list)
    for p in products:
        if p.price is not None:
            groups[p.category].append(p.price)
    for r, (cat, prices) in enumerate(sorted(groups.items(), key=lambda kv: -len(kv[1])), start=top + 1):
        ws.cell(r, 1, cat)
        ws.cell(r, 2, len(prices))
        for col, value in ((3, min(prices)), (4, mean(prices)), (5, max(prices))):
            ws.cell(r, col, round(value, 2)).number_format = money

    wb.save(path)
