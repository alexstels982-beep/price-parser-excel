"""Обход каталога и разбор карточек товаров по CSS-селекторам из профиля сайта.

Селектор вида "h3 a@title" означает: найти элемент "h3 a" и взять атрибут title.
Без "@" берётся текст элемента. Новый сайт подключается новым JSON-профилем, без правки кода.
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from typing import Callable, Iterator
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup, Tag

log = logging.getLogger("parser")

URL_FIELDS = {"url", "image"}


@dataclass
class Product:
    url: str
    title: str
    category: str
    price: float | None
    availability: str = ""
    rating: int | None = None


def parse_price(text: str | None) -> float | None:
    """'£47.82' → 47.82, '1 299,90 ₽' → 1299.9, '$1,299.00' → 1299.0"""
    if not text:
        return None
    m = re.search(r"\d[\d\s.,  ]*", text)
    if not m:
        return None
    num = re.sub(r"[\s  ]", "", m.group()).rstrip(".,")
    if "," in num and "." in num:
        dec = "," if num.rfind(",") > num.rfind(".") else "."
        num = num.replace("." if dec == "," else ",", "").replace(dec, ".")
    elif "," in num:
        head, _, tail = num.rpartition(",")
        num = num.replace(",", "") if len(tail) == 3 else head.replace(",", "") + "." + tail
    elif num.count(".") > 1:
        num = num.replace(".", "")
    try:
        return float(num)
    except ValueError:
        return None


def extract(node: Tag, spec: str) -> str | None:
    selector, _, attr = spec.partition("@")
    el = node.select_one(selector) if selector else node
    if el is None:
        return None
    if attr:
        value = el.get(attr)
        if isinstance(value, list):  # class возвращается списком
            value = " ".join(value)
        return value.strip() if value else None
    return el.get_text(" ", strip=True) or None


def extract_all(soup: BeautifulSoup, spec: str) -> list[str]:
    selector, _, attr = spec.partition("@")
    out = []
    for el in soup.select(selector):
        value = el.get(attr) if attr else el.get_text(" ", strip=True)
        if value:
            out.append(value.strip())
    return out


def map_value(value: str | None, mapping: dict | None):
    if value is None or not mapping:
        return value
    for word in reversed(value.split()):
        if word in mapping:
            return mapping[word]
    return None


def parse_listing(html: str | bytes, page_url: str, category: str, profile: dict) -> list[Product]:
    soup = BeautifulSoup(html, "lxml")
    maps = profile.get("value_maps", {})
    products = []
    for card in soup.select(profile["item"]):
        raw = {name: extract(card, spec) for name, spec in profile["fields"].items()}
        for name in URL_FIELDS & raw.keys():
            if raw[name]:
                raw[name] = urljoin(page_url, raw[name])
        if not raw.get("url") or not raw.get("title"):
            continue
        rating = map_value(raw.get("rating"), maps.get("rating"))
        products.append(Product(
            url=raw["url"], title=raw["title"], category=category,
            price=parse_price(raw.get("price")),
            availability=raw.get("availability") or "",
            rating=rating if isinstance(rating, int) else None,
        ))
    return products


def next_page_url(html: str | bytes, page_url: str, profile: dict) -> str | None:
    spec = profile.get("next_page")
    if not spec:
        return None
    href = extract(BeautifulSoup(html, "lxml"), spec)
    return urljoin(page_url, href) if href else None


class Fetcher:
    """HTTP с повторами, таймаутом и паузой между запросами — бережно к сайту."""

    def __init__(self, delay: float = 0.3, retries: int = 3, timeout: int = 20):
        self.session = requests.Session()
        self.session.headers["User-Agent"] = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
        self.delay, self.retries, self.timeout = delay, retries, timeout
        self.requests_made = 0

    def get(self, url: str) -> bytes:
        for attempt in range(1, self.retries + 1):
            try:
                if self.requests_made:
                    time.sleep(self.delay)
                self.requests_made += 1
                r = self.session.get(url, timeout=self.timeout)
                if r.status_code in (429, 500, 502, 503, 504):
                    raise requests.HTTPError(f"HTTP {r.status_code}")
                r.raise_for_status()
                return r.content
            except requests.RequestException as e:
                if attempt == self.retries:
                    raise
                log.warning("%s: %s, повтор %d", url, e, attempt)
                time.sleep(2 * attempt)
        raise RuntimeError("unreachable")


def crawl(profile: dict, fetcher: Fetcher, *, category_filter: str = "",
          max_pages: int = 0, progress: Callable[[str], None] = print
          ) -> tuple[list[Product], list[str]]:
    """Возвращает (товары, названия обойдённых категорий)."""
    start = profile["start_url"]
    home = fetcher.get(start)
    if profile.get("category_links"):
        soup = BeautifulSoup(home, "lxml")
        entries = [urljoin(start, h) for h in extract_all(soup, profile["category_links"])]
    else:
        entries = [start]

    products: dict[str, Product] = {}
    categories: list[str] = []
    for entry in entries:
        for name, items in _crawl_category(entry, profile, fetcher, category_filter, max_pages):
            categories.append(name)
            for p in items:
                products.setdefault(p.url, p)
            progress(f"  {name}: {len(items)} товаров")
    return list(products.values()), categories


def _crawl_category(url: str, profile: dict, fetcher: Fetcher, category_filter: str,
                    max_pages: int) -> Iterator[tuple[str, list[Product]]]:
    html = fetcher.get(url)
    name = ""
    if profile.get("category_name"):
        name = extract(BeautifulSoup(html, "lxml"), profile["category_name"]) or ""
    if category_filter and category_filter.lower() not in name.lower():
        return
    items: list[Product] = []
    pages = 0
    page_url: str | None = url
    while page_url:
        items.extend(parse_listing(html, page_url, name, profile))
        pages += 1
        if max_pages and pages >= max_pages:
            break
        page_url = next_page_url(html, page_url, profile)
        if page_url:
            html = fetcher.get(page_url)
    yield name, items
