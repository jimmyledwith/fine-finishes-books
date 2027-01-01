"""Write Check, on the server: a check with no bill behind it waits to print
beside Pay Bills' checks and takes its number when it prints, and a voucher
check's stubs list the bills it pays. Every name and amount is made up."""

from decimal import Decimal

from tests.test_check_batch_print import (  # noqa: F401  (fixtures)
    _bank,
    _list,
    _pay,
    printed,
    vendor,
)


def _write(client, seed_accounts, vendor, reference, **more):  # noqa: F811
    r = client.post(
        "/api/expenses",
        json={
            "date": "2026-09-12",
            "vendor_id": vendor["id"],
            "paid_from_account_id": _bank(seed_accounts),
            "amount": 400,
            "reference": reference,
            "memo": "Weekly",
            "lines": [{"account_id": seed_accounts["6000"].id, "amount": 400}],
            **more,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def _print(client, account_id, *checks, code=200):
    r = client.post(
        "/api/checks/print-batch",
        json={"bank_account_id": account_id, "checks": list(checks)},
    )
    assert r.status_code == code, r.text
    return r


def test_a_written_check_waits_and_prints_with_the_bill_checks(
    client, seed_accounts, vendor, printed  # noqa: F811
):
    bank = _bank(seed_accounts)
    paid = _pay(client, seed_accounts, vendor, 100.0)
    _write(client, seed_accounts, vendor, "2050")
    waits = _write(client, seed_accounts, vendor, "To print")
    listing = _list(client, bank)
    assert listing["next_check_number"] == "2051"
    assert [(c["bill_payment_id"], c["transaction_id"]) for c in listing["checks"]] == [
        (paid["id"], None),
        (None, waits["id"]),
    ]
    assert (listing["checks"][1]["amount"], listing["checks"][1]["memo"]) == (
        "400.00",
        "Weekly",
    )
    _print(
        client,
        bank,
        {"bill_payment_id": paid["id"], "check_number": "2051"},
        {"transaction_id": waits["id"], "check_number": "2052"},
    )
    assert [c["check_number"] for c in printed[0]] == ["2051", "2052"]
    assert client.get(f"/api/expenses/{waits['id']}").json()["reference"] == "2052"
    after = _list(client, bank)
    assert after["checks"] == [] and after["next_check_number"] == "2053"
    # printed once, it is not waiting; and a check is one or the other
    _print(client, bank, {"transaction_id": waits["id"], "check_number": "9"}, code=400)
    _print(client, bank, {"check_number": "9"}, code=422)


def test_a_void_or_closed_check_is_not_waiting(
    client, seed_accounts, vendor  # noqa: F811
):
    bank = _bank(seed_accounts)
    gone = _write(client, seed_accounts, vendor, "To print")
    assert client.post(f"/api/expenses/{gone['id']}/void").status_code == 200
    assert _list(client, bank)["checks"] == []
    _write(client, seed_accounts, vendor, "To print")
    assert len(_list(client, bank)["checks"]) == 1
    client.put("/api/settings", json={"closing_date": "2026-09-30"})
    assert _list(client, bank)["checks"] == []


def test_the_stub_lists_the_bill_and_what_was_owed(
    client, seed_accounts, vendor, db_session  # noqa: F811
):
    from app.models.bills import BillPayment
    from app.routes.checks import bill_payment_check_data
    from app.services.pdf_service import render_checks_html

    paid = _pay(client, seed_accounts, vendor, 100.0)
    data = bill_payment_check_data(db_session, db_session.get(BillPayment, paid["id"]))
    bill = data["details"][0]["bill"]
    assert (bill["original"], bill["balance"], bill["discount"]) == (
        Decimal("100"),
        Decimal("100"),
        Decimal("0"),
    )
    html = render_checks_html([data], {"check_position": "top"})
    assert html.count("<th>Reference</th>") == 2  # both stubs
    assert html.count(f"<td>{bill['number']}</td>") == 2
