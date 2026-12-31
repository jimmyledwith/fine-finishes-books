"""Everyday billing, on the server: a number typed on a new invoice or
estimate, the address a document goes to, and what the invoice form says
about a job's costs."""

import pytest


def _ok(r, code=(200, 201)):
    assert r.status_code in code, r.text
    return r.json()


@pytest.fixture
def owner(client):
    return _ok(
        client.post(
            "/api/customers",
            json={
                "name": "Sample owner",
                "bill_address1": "1 Sample St",
                "bill_address2": "Suite 2",
                "bill_city": "Sampleton",
                "bill_state": "TX",
                "bill_zip": "00000",
            },
        )
    )


def _doc(client, kind, owner, **more):
    line = {"description": "Work", "quantity": 1, "rate": 100}
    return client.post(
        f"/api/{kind}",
        json={
            "customer_id": owner["id"],
            "date": "2026-11-04",
            "lines": [line],
            **more,
        },
    )


@pytest.mark.parametrize(
    "kind,name", [("invoices", "invoice_number"), ("estimates", "estimate_number")]
)
def test_a_number_is_offered_taken_and_never_used_twice(
    client, seed_accounts, owner, kind, name
):
    def following():
        return _ok(client.get(f"/api/{kind}/next-number"))["number"]

    first = following()
    assert following() == first  # looking takes nothing
    assert _ok(_doc(client, kind, owner))[name] == first
    prefix = first.rstrip("0123456789")
    assert _ok(_doc(client, kind, owner, **{name: f" {prefix}1449 "}))[name] == (
        f"{prefix}1449"
    )
    assert following() == f"{prefix}1450"
    # an earlier one is fine, and does not take the series back
    _ok(_doc(client, kind, owner, **{name: f"{prefix}900"}))
    assert following() == f"{prefix}1450"
    again = _doc(client, kind, owner, **{name: f"{prefix}1449"})
    assert again.status_code == 409
    assert "already in the books" in again.text
    # blank is automatic
    assert _ok(_doc(client, kind, owner, **{name: "  "}))[name] == f"{prefix}1450"


def test_an_invoice_goes_to_the_address_on_the_form(client, seed_accounts, owner):
    plain = _ok(_doc(client, "invoices", owner))
    assert plain["bill_address1"] == "1 Sample St"
    # sent empty is still the customer's, unless the parts are the whole of it
    kept = _ok(_doc(client, "invoices", owner, bill_address2=""))
    assert kept["bill_address2"] == "Suite 2"
    whole = _ok(
        _doc(
            client,
            "invoices",
            owner,
            bill_to_as_sent=True,
            bill_address1="9 Other Rd",
            bill_address2="",
            bill_city="Elsewhere",
        )
    )
    assert whole["bill_address1"] == "9 Other Rd"
    assert not whole["bill_address2"]
    assert whole["bill_state"] is None
    assert (
        _ok(client.get(f"/api/customers/{owner['id']}"))["bill_address1"]
        == "1 Sample St"
    )


def test_an_estimate_goes_to_the_address_on_the_form(client, seed_accounts, owner):
    est = _ok(
        _doc(client, "estimates", owner, bill_address1="9 Other Rd", bill_address2="")
    )
    page = client.get(f"/api/estimates/{est['id']}/print-preview").text
    assert "9 Other Rd" in page and "Suite 2" not in page and "Sampleton" in page
    _ok(client.put(f"/api/estimates/{est['id']}", json={"bill_address1": "7 New Ln"}))
    page = client.get(f"/api/estimates/{est['id']}/print-preview").text
    assert "7 New Ln" in page and "9 Other Rd" not in page


def test_the_form_is_told_about_priced_jobs_and_unmarked_costs(
    client, seed_accounts, owner
):
    def job(name, parent=None):
        body = {"customer_id": owner["id"], "name": name}
        if parent:
            body["parent_job_id"] = parent
        return _ok(client.post("/api/jobs", json=body))["id"]

    top = job("House")
    part = job("Kitchen", top)
    other = job("Fence")
    vendor = _ok(client.post("/api/vendors", json={"name": "Sample sub"}))["id"]
    line = {"account_id": seed_accounts["6000"].id, "quantity": 1, "rate": 50}
    _ok(
        client.post(
            "/api/bills",
            json={
                "vendor_id": vendor,
                "date": "2026-11-04",
                "bill_number": "S-1",
                "lines": [
                    {**line, "job_id": part, "is_billable": True},
                    {**line, "job_id": part},
                    {**line, "job_id": other},
                ],
            },
        )
    )

    def notes(job_id):
        return _ok(
            client.get(
                "/api/reports/unbilled-job-costs/form-notes",
                params={"customer_id": owner["id"], "job_id": job_id},
            )
        )

    assert notes(part) == {"priced": {}, "billed": 0, "not_billable": 1}
    # an estimate on the job above prices the part under it
    est = _ok(_doc(client, "estimates", owner, job_id=top))
    assert notes(part)["priced"] == {str(part): "estimate"}
    assert notes(other)["priced"] == {}
    # lost, it prices nothing; a contract price does; cost-plus does not
    _ok(client.put(f"/api/estimates/{est['id']}", json={"status": "rejected"}))
    assert notes(part)["priced"] == {}
    for kind, said in (("lump_sum", {str(part): "contract"}), ("cost_plus", {})):
        _ok(client.put(f"/api/jobs/{top}/contract", json={"contract_type": kind}))
        assert notes(part)["priced"] == said
