"""История цен в SQLite и сравнение с прошлым запуском."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime

from scraper import Product

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    url        TEXT PRIMARY KEY,
    title      TEXT NOT NULL,
    category   TEXT NOT NULL,
    price      REAL,
    available  TEXT,
    first_seen TEXT NOT NULL,
    last_seen  TEXT NOT NULL,
    active     INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS price_history (
    url   TEXT NOT NULL,
    ts    TEXT NOT NULL,
    price REAL
);
"""

NEW, UP, DOWN, GONE = "Новый товар", "Цена выросла", "Цена снизилась", "Пропал из каталога"


@dataclass
class Change:
    kind: str
    url: str
    title: str
    category: str
    old: float | None
    new: float | None

    @property
    def percent(self) -> float | None:
        if self.old and self.new is not None:
            return (self.new - self.old) / self.old
        return None


def diff(previous: dict[str, Product], current: list[Product],
         crawled_categories: set[str]) -> list[Change]:
    """previous — товары прошлого запуска (url → Product)."""
    changes = []
    seen = set()
    for p in current:
        seen.add(p.url)
        old = previous.get(p.url)
        if old is None:
            changes.append(Change(NEW, p.url, p.title, p.category, None, p.price))
        elif old.price is not None and p.price is not None and abs(old.price - p.price) > 1e-9:
            kind = UP if p.price > old.price else DOWN
            changes.append(Change(kind, p.url, p.title, p.category, old.price, p.price))
    for url, old in previous.items():
        # «пропал» только в тех категориях, которые обошли в этот раз
        if url not in seen and old.category in crawled_categories:
            changes.append(Change(GONE, url, old.title, old.category, old.price, None))
    return changes


class History:
    def __init__(self, path: str):
        self.conn = sqlite3.connect(path)
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    def is_empty(self) -> bool:
        return self.conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0

    def previous(self) -> dict[str, Product]:
        rows = self.conn.execute(
            "SELECT url, title, category, price, available FROM products WHERE active = 1")
        return {r[0]: Product(url=r[0], title=r[1], category=r[2], price=r[3], availability=r[4] or "")
                for r in rows}

    def first_prices(self) -> dict[str, float]:
        """Самая первая зафиксированная цена товара — для колонки «Было»."""
        rows = self.conn.execute(
            "SELECT url, price FROM price_history h WHERE ts = "
            "(SELECT MIN(ts) FROM price_history WHERE url = h.url)")
        return {u: p for u, p in rows if p is not None}

    def save(self, current: list[Product], changes: list[Change], now: datetime) -> None:
        ts = now.isoformat(timespec="seconds")
        changed = {c.url for c in changes if c.kind in (NEW, UP, DOWN)}
        with self.conn:
            for p in current:
                self.conn.execute(
                    "INSERT INTO products (url, title, category, price, available, first_seen, last_seen) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(url) DO UPDATE SET "
                    "title=excluded.title, category=excluded.category, price=excluded.price, "
                    "available=excluded.available, last_seen=excluded.last_seen, active=1",
                    (p.url, p.title, p.category, p.price, p.availability, ts, ts))
                if p.url in changed:
                    self.conn.execute("INSERT INTO price_history VALUES (?, ?, ?)", (p.url, ts, p.price))
            for c in changes:
                if c.kind == GONE:
                    self.conn.execute("UPDATE products SET active = 0 WHERE url = ?", (c.url,))
