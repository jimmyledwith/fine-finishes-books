"""Items under items: Interior, and under it Walls and Trim, up to five
levels, as QuickBooks Desktop's subitems."""

from datetime import date
from decimal import Decimal

import pytest

from app.models.items import Item
from app.services.csv_export import export_items as export_items_csv
from app.services.csv_import import import_items as import_items_csv
from app.services.iif_export import export_items
from app.services.iif_import import import_all

TODAY = date.today().isoformat()


def _item(client, name, parent=None, status=201, **more):
    r = client.post(
        "/api/items",
        json={
            "name": name,
            "item_type": "service",
            "parent_item_id": parent,
            **more,
        },
    )
    assert r.status_code == status, r.text
    return r.json()


def _tree(client):
    inside = _item(client, "Interior")["id"]
    walls = _item(client, "Walls", inside)["id"]
    trim = _item(client, "Trim", inside)["id"]
    return inside, walls, trim


def _invoice(client, lines, customer=None, job_id=None):
    if customer is None:
        customer = client.post("/api/customers", json={"name": "Test Client"}).json()[
            "id"
        ]
    r = client.post(
        "/api/invoices",
        json={
            "customer_id": customer,
            "job_id": job_id,
            "date": TODAY,
            "lines": [
                {"item_id": i, "description": "Work", "quantity": 1, "rate": amount}
                for i, amount in lines
            ],
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def _report(client, kind="sales", **params):
    r = client.get(
        f"/api/reports/{kind}-by-item",
        params={"start_date": TODAY, "end_date": TODAY, **params},
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_the_list_comes_nested(client):
    _tree(client)
    # sorts between "Interior" and "Interior › Trim" as plain text
    _item(client, "Interior 2")
    got = [
        (i["name"], i["depth"], i["path_name"]) for i in client.get("/api/items").json()
    ]
    assert got == [
        ("Interior", 1, "Interior"),
        ("Trim", 2, "Interior › Trim"),
        ("Walls", 2, "Interior › Walls"),
        ("Interior 2", 1, "Interior 2"),
    ]


def test_a_name_is_used_once_under_the_same_item(client):
    inside, walls, _trim = _tree(client)
    outside = _item(client, "Exterior")["id"]
    other = _item(client, "Trim", outside)["id"]  # another Trim, elsewhere
    _item(client, "Walls")  # and one at the top
    _item(client, " walls ", inside, status=409)
    r = client.put(f"/api/items/{other}", json={"parent_item_id": inside})
    assert r.status_code == 409
    assert "Interior › Trim" in r.json()["detail"]
    assert client.put(f"/api/items/{walls}", json={"rate": 5}).json()["depth"] == 2


def test_no_loops_no_more_than_five_levels_one_type(client):
    ids = []
    for n in range(5):
        ids.append(_item(client, f"L{n}", ids[-1] if ids else None)["id"])
    _item(client, "L5", ids[-1], status=400)
    _item(client, "X", 999999, status=404)
    for under in (ids[0], ids[2]):
        r = client.put(f"/api/items/{ids[0]}", json={"parent_item_id": under})
        assert r.status_code == 400
    top = _item(client, "Top")["id"]
    r = client.put(f"/api/items/{ids[0]}", json={"parent_item_id": top})
    assert r.status_code == 400  # six levels
    _item(client, "Paint", top, status=400, item_type="material")
    r = client.put(f"/api/items/{ids[0]}", json={"item_type": "labor"})
    assert r.status_code == 400  # it has items under it
    # back to the top level
    r = client.put(f"/api/items/{ids[1]}", json={"parent_item_id": None})
    assert (r.json()["depth"], r.json()["path_name"]) == (1, "L1")


def test_inactive_goes_down_and_active_goes_up(client):
    inside, walls, trim = _tree(client)
    client.put(f"/api/items/{inside}", json={"is_active": False})
    assert client.get("/api/items?active_only=true").json() == []
    client.put(f"/api/items/{walls}", json={"is_active": True})
    active = [i["id"] for i in client.get("/api/items?active_only=true").json()]
    assert active == [inside, walls]
    assert client.delete(f"/api/items/{inside}").status_code == 200
    assert client.get("/api/items?active_only=true").json() == []


def test_sales_by_item_totals_each_group(client, seed_accounts):
    inside, walls, trim = _tree(client)
    alone = _item(client, "Delivery")["id"]
    _invoice(client, [(walls, 100), (trim, 40), (inside, 10), (alone, 7), (None, 3)])
    data = _report(client)
    got = [
        (r["item_name"], r["depth"], r["is_total"], r["amount"]) for r in data["tree"]
    ]
    assert got == [
        ("Delivery", 1, False, 7.0),
        ("Interior", 1, False, 10.0),
        ("Trim", 2, False, 40.0),
        ("Walls", 2, False, 100.0),
        ("Total Interior", 1, True, 150.0),
        (data["items"][-1]["item_name"], 1, False, 3.0),
    ]
    # the plain rows, and the total, are as they were
    assert data["total_amount"] == 160.0
    assert sum(r["amount"] for r in data["items"]) == 160.0
    csv = client.get(
        "/api/reports/sales-by-item/csv",
        params={"start_date": TODAY, "end_date": TODAY},
    ).text
    assert "Total Interior" in csv and "\u00a0\u00a0\u00a0\u00a0Walls" in csv


def test_the_printed_reports_indent_and_total(client, seed_accounts):
    from app.services.ledger_exports import (
        purchases_by_item_sections,
        sales_by_item_sections,
    )

    _inside, walls, _trim = _tree(client)
    _invoice(client, [(walls, 100)])
    rows = sales_by_item_sections(_report(client))[0]["rows"]
    assert [r["cells"][0].strip("\u00a0") for r in rows] == [
        "Interior",
        "Walls",
        "Total Interior",
        "TOTAL",
    ]
    assert rows[1]["cells"][0].startswith("\u00a0")
    assert rows[2]["style"] == "subtotal"
    assert purchases_by_item_sections(_report(client, "purchases"))


def test_a_group_with_nothing_of_its_own_still_heads_it(client, seed_accounts):
    _inside, walls, _trim = _tree(client)
    _invoice(client, [(walls, 100)])
    got = [(r["item_name"], r["amount"]) for r in _report(client)["tree"]]
    assert got == [("Interior", 0.0), ("Walls", 100.0), ("Total Interior", 100.0)]


def test_the_report_is_as_before_without_groups(client, seed_accounts):
    _invoice(client, [(_item(client, "Delivery")["id"], 7)])
    assert _report(client)["tree"] == []


def test_purchases_by_item_totals_each_group(client, seed_accounts):
    cogs = seed_accounts["5000"].id
    _inside, walls, trim = _tree(client)
    vendor = client.post("/api/vendors", json={"name": "Paint Supplier"}).json()["id"]
    r = client.post(
        "/api/bills",
        json={
            "vendor_id": vendor,
            "bill_number": "1",
            "date": TODAY,
            "lines": [
                {
                    "item_id": i,
                    "description": "x",
                    "quantity": 1,
                    "rate": a,
                    "account_id": cogs,
                }
                for i, a in ((walls, 30), (trim, 12))
            ],
        },
    )
    assert r.status_code == 201, r.text
    got = [(r["item_name"], r["amount"]) for r in _report(client, "purchases")["tree"]]
    assert got[-1] == ("Total Interior", 42.0)


def test_a_job_counts_the_jobs_under_it(client, seed_accounts):
    walls = _item(client, "Walls")["id"]
    customer = client.post("/api/customers", json={"name": "Test Client"}).json()["id"]

    def job(name, parent=None):
        return client.post(
            "/api/jobs",
            json={"customer_id": customer, "name": name, "parent_job_id": parent},
        ).json()["id"]

    house = job("100 Sample St")
    area = job("Interior", house)
    job("200 Example Ave")
    _invoice(client, [(walls, 100)], customer, area)
    _invoice(client, [(walls, 5)], customer, house)
    assert _report(client, job_id=house)["total_amount"] == 105.0
    assert _report(client, job_id=area)["total_amount"] == 100.0
    pl = client.get(
        "/api/reports/profit-loss-detail",
        params={"start_date": TODAY, "end_date": TODAY, "job_id": house},
    ).json()
    assert pl["total_income"] == 105.0


@pytest.mark.parametrize("parent_first", [True, False])
def test_quickbooks_items_come_in_and_go_out_nested(client, db_session, parent_first):
    rows = [
        "INVITEM\tInterior\tSERV\tInside work\t0",
        "INVITEM\tInterior:Walls\tSERV\tWalls\t2.5",
        "INVITEM\tInterior:Trim\tSERV\tTrim\t3",
    ]
    if not parent_first:
        rows.reverse()
    head = "!INVITEM\tNAME\tINVITEMTYPE\tDESC\tPRICE\n"
    out = import_all(db_session, head + "\n".join(rows) + "\n")
    assert out["items"] == 3, out
    items = {i.qb_path: i for i in db_session.query(Item).all()}
    assert set(items) == {"Interior", "Interior:Walls", "Interior:Trim"}
    assert items["Interior"].description == "Inside work"
    assert items["Interior:Walls"].rate == Decimal("2.5")
    # again: nothing new
    assert import_all(db_session, head + "\n".join(rows) + "\n")["items"] == 0
    names = [
        line.split("\t")[1]
        for line in export_items(db_session).splitlines()
        if line.startswith("INVITEM\t")
    ]
    assert names == ["Interior", "Interior:Trim", "Interior:Walls"]


def test_the_spreadsheet_round_trip(client, db_session):
    _tree(client)
    text = export_items_csv(db_session)
    assert "Interior:Walls" in text
    for item in sorted(db_session.query(Item).all(), key=lambda i: -i.depth):
        db_session.delete(item)
        db_session.flush()
    db_session.commit()
    import_items_csv(db_session, text)
    paths = {i.qb_path for i in db_session.query(Item).all()}
    assert paths == {"Interior", "Interior:Walls", "Interior:Trim"}
