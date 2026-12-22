"""Jobs under jobs: Customer:Address:Area:Part, up to five levels."""

from datetime import date

from app.models.contacts import Customer
from app.models.jobs import Job
from app.services.iif_export import export_customers
from app.services.iif_import import import_all


def _job(client, customer_id, name, parent=None):
    r = client.post(
        "/api/jobs",
        json={"customer_id": customer_id, "name": name, "parent_job_id": parent},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _customer(client, name="Test Client"):
    r = client.post("/api/customers", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _tree(client):
    cid = _customer(client)
    addr = _job(client, cid, "100 Sample St")
    ext = _job(client, cid, "Exterior", addr["id"])
    door = _job(client, cid, "Front Door", ext["id"])
    inside = _job(client, cid, "Interior", addr["id"])
    return cid, addr, ext, door, inside


def _invoice(client, cid, job_id, amount):
    r = client.post(
        "/api/invoices",
        json={
            "customer_id": cid,
            "job_id": job_id,
            "date": date.today().isoformat(),
            "lines": [{"description": "Work", "quantity": 1, "rate": amount}],
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_the_list_comes_nested_by_plain_names(client, seed_accounts):
    cid, addr, *_ = _tree(client)
    # sorts between "100 Sample St" and its sub-jobs as plain text
    _job(client, cid, "100 Sample St 2")
    got = [(j["name"], j["depth"]) for j in client.get("/api/jobs").json()]
    assert got == [
        ("100 Sample St", 1),
        ("Exterior", 2),
        ("Front Door", 3),
        ("Interior", 2),
        ("100 Sample St 2", 1),
    ]


def test_names_are_unique_under_one_parent_only(client, seed_accounts):
    cid, addr, ext, *_ = _tree(client)
    other = _job(client, cid, "200 Example Ave")
    _job(client, cid, "Exterior", other["id"])
    r = client.post(
        "/api/jobs",
        json={"customer_id": cid, "name": "exterior", "parent_job_id": addr["id"]},
    )
    assert r.status_code == 409
    assert "100 Sample St" in r.text


def test_loops_other_customers_and_a_sixth_level_are_refused(client, seed_accounts):
    cid, addr, ext, door, _ = _tree(client)
    for under in (addr["id"], door["id"]):
        r = client.put(f"/api/jobs/{addr['id']}", json={"parent_job_id": under})
        assert r.status_code == 400
    stranger = _customer(client, "Someone Else")
    r = client.post(
        "/api/jobs",
        json={"customer_id": stranger, "name": "X", "parent_job_id": ext["id"]},
    )
    assert r.status_code == 400
    four = _job(client, cid, "Four", door["id"])
    five = _job(client, cid, "Five", four["id"])
    r = client.post(
        "/api/jobs",
        json={"customer_id": cid, "name": "Six", "parent_job_id": five["id"]},
    )
    assert r.status_code == 400
    # moving a branch counts what comes with it
    top = _job(client, cid, "Another")
    r = client.put(f"/api/jobs/{addr['id']}", json={"parent_job_id": top["id"]})
    assert r.status_code == 400


def test_a_parent_is_not_deleted_or_moved_away_from_its_jobs(client, seed_accounts):
    cid, addr, ext, door, inside = _tree(client)
    r = client.delete(f"/api/jobs/{addr['id']}")
    assert r.status_code == 409 and "under it" in r.text
    other = _customer(client, "Someone Else")
    r = client.put(f"/api/jobs/{addr['id']}", json={"customer_id": other})
    assert r.status_code == 400
    assert client.delete(f"/api/jobs/{door['id']}").status_code == 200


def test_inactive_goes_down_and_active_goes_up(client, seed_accounts):
    cid, addr, ext, door, inside = _tree(client)
    client.put(f"/api/jobs/{addr['id']}", json={"is_active": False})
    assert client.get("/api/jobs").json() == []
    client.put(f"/api/jobs/{door['id']}", json={"is_active": True})
    active = [j["name"] for j in client.get("/api/jobs").json()]
    assert active == ["100 Sample St", "Exterior", "Front Door"]


def test_figures_roll_up_and_the_report_still_ties(client, seed_accounts):
    cid, addr, ext, door, inside = _tree(client)
    _invoice(client, cid, addr["id"], 100)
    _invoice(client, cid, door["id"], 40)
    _invoice(client, cid, inside["id"], 7)

    def income(job):
        got = client.get(f"/api/jobs/{job['id']}").json()["summary"]["income"]
        tree = client.get(f"/api/jobs/{job['id']}/cost-tree").json()
        assert tree["totals"]["act_revenue"] == got
        return got

    assert income(addr) == 147
    assert income(ext) == 40
    assert income(inside) == 7
    lines = client.get(f"/api/jobs/{addr['id']}/transactions").json()
    assert sorted((x["amount"], x["sub_job"] or "") for x in lines) == [
        (7, "Interior"),
        (40, "Exterior › Front Door"),
        (100, ""),
    ]
    rep = client.get("/api/reports/job-profitability").json()
    assert rep["total_income"] == 147
    assert [(r["job_name"], r["depth"], r["income"]) for r in rep["tree"]] == [
        ("100 Sample St", 1, 100),
        ("Exterior", 2, 0),
        ("Front Door", 3, 40),
        ("Total Exterior", 2, 40),
        ("Interior", 2, 7),
        ("Total 100 Sample St", 1, 147),
    ]
    by_job = client.get(f"/api/reports/profit-loss-by-job?job_ids={ext['id']}").json()
    assert sum(c["income"] for c in by_job["jobs"]) == 40


def test_quickbooks_names_come_in_nested_and_go_back_out(
    client, db_session, seed_accounts
):
    names = [
        "Test Client",
        "Test Client:100 Sample St:Exterior:Front Door",
        "Test Client:200 Example Ave:Exterior",
        "Test Client:100 Sample St:Interior",
    ]
    iif = "!CUST\tNAME\n" + "".join(f"CUST\t{n}\n" for n in names)
    result = import_all(db_session, iif)
    db_session.commit()
    paths = sorted(j.qb_path for j in db_session.query(Job))
    assert paths == sorted(
        [
            "200 Example Ave",
            "200 Example Ave:Exterior",
            "100 Sample St",
            "100 Sample St:Exterior",
            "100 Sample St:Exterior:Front Door",
            "100 Sample St:Interior",
        ]
    )
    assert db_session.query(Customer).count() == 1
    assert "level" not in str(result).lower()
    out = export_customers(db_session)
    for path in paths:
        assert f"Test Client:{path}" in out
    # again: nothing doubles
    import_all(db_session, out)
    assert db_session.query(Job).count() == 6


def test_the_printed_invoice_names_the_area(client, db_session, seed_accounts):
    from app.models.invoices import Invoice
    from app.services.pdf_service import render_invoice_html

    cid, addr, ext, door, inside = _tree(client)
    nested = db_session.get(Invoice, _invoice(client, cid, door["id"], 40)["id"])
    plain = db_session.get(Invoice, _invoice(client, cid, addr["id"], 40)["id"])
    path = "Job: 100 Sample St › Exterior › Front Door"
    assert path in render_invoice_html(nested, {})
    assert "Job: 100" not in render_invoice_html(plain, {})


def test_costs_waiting_on_a_sub_job_show_on_the_job_above(client, seed_accounts):
    cid, addr, ext, door, inside = _tree(client)
    vendor = client.post("/api/vendors", json={"name": "Paint Supplier"}).json()["id"]
    account = next(
        a["id"]
        for a in client.get("/api/accounts").json()
        if a["account_type"] == "cogs"
    )
    line = {
        "description": "Paint",
        "quantity": 1,
        "rate": 120,
        "account_id": account,
        "job_id": door["id"],
        "is_billable": True,
    }
    r = client.post(
        "/api/bills",
        json={
            "vendor_id": vendor,
            "bill_number": "B1",
            "date": date.today().isoformat(),
            "lines": [line],
        },
    )
    assert r.status_code == 201, r.text

    def waiting(job):
        report = client.get(
            f"/api/reports/unbilled-job-costs?customer_id={cid}&job_id={job['id']}"
        ).json()
        got = client.get(f"/api/jobs/{job['id']}/unbilled-costs").json()["count"]
        assert (report["total_unbilled"] > 0) == (got > 0)
        return got

    assert [waiting(j) for j in (addr, ext, door, inside)] == [1, 1, 1, 0]


def test_a_billing_schedule_on_an_area_rolls_up(client, seed_accounts):
    cid, addr, ext, door, inside = _tree(client)
    r = client.post(
        "/api/billing-schedules",
        json={
            "job_id": inside["id"],
            "total_amount": 1000,
            "milestones": [
                {
                    "description": "30% to start",
                    "percent": 30,
                    "due_date": date.today().isoformat(),
                }
            ],
        },
    )
    assert r.status_code == 201, r.text
    sid, mid = r.json()["id"], r.json()["milestones"][0]["id"]
    r = client.post(f"/api/billing-schedules/{sid}/milestones/{mid}/invoice", json={})
    assert r.status_code == 201, r.text
    got = client.get(f"/api/jobs/{addr['id']}").json()["summary"]["income"]
    assert got == 300
