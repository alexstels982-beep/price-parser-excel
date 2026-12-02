import json
from datetime import datetime
from pathlib import Path

import pytest
from openpyxl import load_workbook

from excel_report import build_report
from history import DOWN, GONE, NEW, UP, History, diff
from scraper import Product, next_page_url, parse_listing, parse_price

PROFILE = json.loads(Path("sites/books_toscrape.json").read_text(encoding="utf-8"))

LISTING = """
<html><body>
<article class="product_pod">
  <p class="star-rating Four"></p>
  <h3><a href="../../../sharp-objects_997/index.html" title="Sharp Objects">Sharp Obj...</a></h3>
  <div class="product_price"><p class="price_color">£47.82</p>
  <p class="instock availability"><i></i> In stock </p></div>
</article>
<article class="product_pod">
  <p class="star-rating One"></p>
  <h3><a href="../../../in-her-wake_980/index.html" title="In Her Wake">In Her...</a></h3>
  <div class="product_price"><p class="price_color">£12.84</p>
  <p class="instock availability">In stock</p></div>
</article>
<article class="product_pod"><h3>битая карточка без ссылки</h3></article>
<ul class="pager"><li class="next"><a href="page-2.html">next</a></li></ul>
</body></html>
"""
PAGE = "https://books.toscrape.com/catalogue/category/books/mystery_3/index.html"


@pytest.mark.parametrize("text,value", [
    ("£47.82", 47.82), ("1 299,90 ₽", 1299.9), ("$1,299.00", 1299.0),
    ("1.299,50 €", 1299.5), ("12 990 ₽", 12990.0), ("Цена: 5 000", 5000.0),
    ("1,299", 1299.0), ("нет в наличии", None), (None, None),
])
def test_parse_price(text, value):
    assert parse_price(text) == value


def test_parse_listing():
    items = parse_listing(LISTING, PAGE, "Mystery", PROFILE)
    assert len(items) == 2  # битая карточка пропущена
    first = items[0]
    assert first.title == "Sharp Objects"
    assert first.url == "https://books.toscrape.com/catalogue/sharp-objects_997/index.html"
    assert first.price == 47.82 and first.rating == 4 and first.availability == "In stock"
    assert items[1].rating == 1
    assert next_page_url(LISTING, PAGE, PROFILE).endswith("/mystery_3/page-2.html")


def p(url, price, cat="A"):
    return Product(url=url, title=url.upper(), category=cat, price=price)


def test_diff():
    prev = {"a": p("a", 10), "b": p("b", 20), "c": p("c", 30), "z": p("z", 5, cat="Other")}
    cur = [p("a", 10), p("b", 25), p("c", 27), p("d", 1)]
    kinds = {c.url: c.kind for c in diff(prev, cur, {"A"})}
    assert kinds == {"b": UP, "c": DOWN, "d": NEW}  # z из необойдённой категории — не «пропал»
    gone = diff({"x": p("x", 1)}, [], {"A"})
    assert gone[0].kind == GONE and gone[0].percent is None
    assert diff(prev, cur, {"A"})[0].percent == pytest.approx(0.25)


def test_history_and_report(tmp_path):
    db = History(str(tmp_path / "h.db"))
    t1, t2 = datetime(2026, 12, 1, 10), datetime(2026, 12, 2, 10)
    run1 = [p("a", 10), p("b", 20)]
    assert db.is_empty()
    db.save(run1, diff(db.previous(), run1, {"A"}), t1)
    run2 = [p("a", 8), p("c", 3)]
    changes = diff(db.previous(), run2, {"A"})
    assert sorted(c.kind for c in changes) == sorted([DOWN, NEW, GONE])
    db.save(run2, changes, t2)
    assert set(db.previous()) == {"a", "c"}
    assert db.first_prices()["a"] == 10

    out = tmp_path / "r.xlsx"
    build_report(str(out), run2, changes, db.first_prices(), site="Тест", currency="£",
                 now=t2, first_run=False)
    wb = load_workbook(out)
    assert wb.sheetnames == ["Сводка", "Товары", "Изменения"]
    rows = {r[1]: r for r in wb["Товары"].iter_rows(min_row=2, values_only=True)}
    assert rows["A"][2] == 8 and rows["A"][3] == 10 and rows["A"][4] == pytest.approx(-0.2)
    assert wb["Изменения"].max_row == 4  # заголовок + 3 изменения
    db.close()
