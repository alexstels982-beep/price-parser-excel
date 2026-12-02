"""Парсер цен интернет-магазина → Excel с отслеживанием изменений.

Примеры:
  python parser.py                                  # весь каталог
  python parser.py --category travel --max-pages 1  # одна категория, быстро
  python parser.py --site sites/другой_магазин.json --out shop.xlsx
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

from excel_report import build_report
from history import History, diff
from scraper import Fetcher, crawl


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Парсер цен → Excel")
    ap.add_argument("--site", default="sites/books_toscrape.json", help="JSON-профиль сайта")
    ap.add_argument("--out", default="prices.xlsx", help="куда сохранить Excel")
    ap.add_argument("--db", default="history.db", help="база истории цен")
    ap.add_argument("--category", default="", help="только категории, содержащие этот текст")
    ap.add_argument("--max-pages", type=int, default=0, help="страниц на категорию (0 — все)")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    profile = json.loads(Path(args.site).read_text(encoding="utf-8"))
    print(f"Сайт: {profile['name']}")
    started = time.monotonic()
    fetcher = Fetcher(delay=profile.get("delay_seconds", 0.3))
    products, categories = crawl(profile, fetcher, category_filter=args.category,
                                 max_pages=args.max_pages)
    if not products:
        print("Товары не найдены — проверьте селекторы в профиле сайта или фильтр категории.")
        return 1

    now = datetime.now()
    history = History(args.db)
    try:
        first_run = history.is_empty()
        changes = diff(history.previous(), products, set(categories))
        history.save(products, changes, now)
        build_report(args.out, products, changes, history.first_prices(),
                     site=profile["name"], currency=profile.get("currency", ""),
                     now=now, first_run=first_run)
    finally:
        history.close()

    print(f"\nГотово за {time.monotonic() - started:.0f} с: {len(products)} товаров, "
          f"{len(categories)} категорий, {fetcher.requests_made} запросов.")
    if first_run:
        print("Первый запуск — цены сохранены, изменения покажу в следующий раз.")
    else:
        print(f"Изменений с прошлого запуска: {len(changes)}.")
    print(f"Отчёт: {Path(args.out).resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
