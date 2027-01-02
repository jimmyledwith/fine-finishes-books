"""An item's estimating rate and unit, apart from its billing rate. Every
name and amount is made up."""

import sqlite3
from contextlib import closing
from decimal import Decimal

import pytest
from alembic import command

from tests.test_migration_fine_finishes_2_33_6 import _cfg

BEFORE = "f6d1a9c3b724"
HEAD = "a9d3e7c15f48"


def _ok(r):
    assert r.status_code in (200, 201), r.text
    return r.json()


def _item(client, name="Sample walls", **more):
    return _ok(
        client.post(
            "/api/items",
            json={"name": name, "item_type": "service", "rate": 45, **more},
        )
    )


def test_it_starts_unset_and_is_set_kept_and_cleared(client, seed_accounts):
    item = _item(client)
    url = f"/api/items/{item['id']}"
    assert (item["estimating_rate"], item["estimating_unit"]) == (None, None)
    got = _ok(
        client.put(url, json={"estimating_rate": "2.3456", "estimating_unit": "sf"})
    )
    assert (Decimal(got["estimating_rate"]), got["estimating_unit"]) == (
        Decimal("2.3456"),
        "SF",
    )
    # left out of a change, both stay, and so does the billing rate
    got = _ok(client.put(url, json={"description": "Two coats"}))
    assert Decimal(got["estimating_rate"]) == Decimal("2.3456")
    assert Decimal(got["rate"]) == 45
    # 0 is a rate; null is none
    got = _ok(client.put(url, json={"estimating_rate": 0}))
    assert Decimal(got["estimating_rate"]) == 0
    got = _ok(client.put(url, json={"estimating_rate": None, "estimating_unit": None}))
    assert (got["estimating_rate"], got["estimating_unit"]) == (None, None)
    assert _ok(client.get(url)) == got


@pytest.mark.parametrize("unit", ["SF", "LF", "EA", "HR", "flat"])
def test_each_unit_is_taken(client, seed_accounts, unit):
    assert _item(client, estimating_unit=unit)["estimating_unit"] == unit


@pytest.mark.parametrize(
    "bad", [{"estimating_unit": "gallon"}, {"estimating_rate": -1}]
)
def test_a_bad_unit_or_rate_is_refused(client, seed_accounts, bad):
    item = _item(client)
    assert client.put(f"/api/items/{item['id']}", json=bad).status_code == 422
    body = {"name": "Other", "item_type": "service", **bad}
    assert client.post("/api/items", json=body).status_code == 422


def test_a_line_sent_without_a_rate_takes_the_items(client, seed_accounts):
    customer = _ok(client.post("/api/customers", json={"name": "Sample owner"}))
    priced = _item(client, estimating_rate=3, estimating_unit="SF", cost=20)
    plain = _item(client, "Plain")
    free = _item(client, "Free", estimating_rate=0)
    est = _ok(
        client.post(
            "/api/estimates",
            json={
                "customer_id": customer["id"],
                "date": "2026-12-01",
                "lines": [
                    {"item_id": priced["id"], "quantity": 100},
                    {"item_id": plain["id"]},
                    {"item_id": free["id"]},
                    {"item_id": priced["id"], "rate": 0},
                    {"item_id": priced["id"], "rate": 7, "unit": "EA"},
                ],
            },
        )
    )
    assert [Decimal(ln["rate"]) for ln in est["lines"]] == [3, 45, 0, 0, 7]
    assert [ln["unit"] for ln in est["lines"]] == ["SF", None, None, "SF", "EA"]
    # the item's rates change: the estimate saved keeps its own, and the
    # invoice it becomes has the rates quoted
    _ok(
        client.put(
            f"/api/items/{priced['id']}", json={"estimating_rate": 9, "rate": 50}
        )
    )
    again = _ok(client.get(f"/api/estimates/{est['id']}"))
    assert [ln["rate"] for ln in again["lines"]] == [ln["rate"] for ln in est["lines"]]
    made = _ok(client.post(f"/api/estimates/{est['id']}/convert"))
    made = _ok(client.get(f"/api/invoices/{made.get('invoice_id') or made['id']}"))
    assert [Decimal(ln["rate"]) for ln in made["lines"]] == [3, 45, 0, 0, 7]


def test_the_list_goes_out_and_comes_back_with_both(client, seed_accounts):
    _item(client, estimating_rate="1.25", estimating_unit="LF")
    _item(client, "Plain")
    text = client.get("/api/csv/export/items").text
    assert "1.25,LF" in text
    head, *rows = text.splitlines()
    sheet = "\n".join([head, *(r.replace("Sample walls", "New walls") for r in rows)])
    r = client.post(
        "/api/csv/import/items", files={"file": ("i.csv", sheet, "text/csv")}
    )
    _ok(r)
    new = next(i for i in _ok(client.get("/api/items")) if i["name"] == "New walls")
    assert (Decimal(new["estimating_rate"]), new["estimating_unit"]) == (
        Decimal("1.25"),
        "LF",
    )


def test_a_file_from_before_opens_with_every_item_as_it_was(tmp_path):
    db = tmp_path / "books.db"
    cfg = _cfg(db)
    command.upgrade(cfg, BEFORE)
    with closing(sqlite3.connect(db)) as conn:
        conn.execute(
            "INSERT INTO items (name, item_type, rate, cost, allows_negative_price,"
            " track_inventory, quantity_on_hand, reorder_point, avg_cost)"
            " VALUES ('Sample walls', 'SERVICE', 45, 20, 0, 0, 0, 0, 0)"
        )
        conn.commit()
        before = conn.execute("SELECT * FROM items").fetchall()
    command.upgrade(cfg, "head")
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchall() == [
            (HEAD,)
        ]
        assert [r[: len(before[0])] for r in conn.execute("SELECT * FROM items")] == (
            before
        )
        assert conn.execute(
            "SELECT estimating_rate, estimating_unit FROM items"
        ).fetchall() == [(None, None)]
    command.downgrade(cfg, BEFORE)
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT * FROM items").fetchall() == before
