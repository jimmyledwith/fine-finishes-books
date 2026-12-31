"""The invoice form fills the window, and on a cost-plus job its job costs
panel is Time and material: hours typed in at a rate, above the costs waiting
on the job. Every name and amount is made up. Skipped where playwright or its
Chromium is not installed."""

import pytest

pytest.importorskip("playwright.sync_api")

from tests.test_bill_job_costs_browser_1206 import (  # noqa: E402,F401
    BUTTON,
    ROWS,
    _form,
    _ok,
    _tick,
    waiting,
)
from tests.test_dialog_contrast import OPEN  # noqa: E402
from tests.test_theme_contrast import (  # noqa: E402,F401  (the fixtures)
    _open,
    _visit,
    browser_fixture,
    company_fixture,
    settle,
)

MARK = "() => document.getElementById('inv-mark-cost-plus').hidden"
PROBLEM = "() => document.getElementById('jc-problem').textContent"
ADD = "() => InvoicesPage.addJobCosts()"
SAVE = "() => document.getElementById('invoice-form').requestSubmit()"


@pytest.fixture
def job(company, waiting):  # noqa: F811
    """A construction company, a part under the job, and an hourly item."""
    _ok(company.put("/api/settings", json={"company_type": "construction"}))
    part = _ok(
        company.post(
            "/api/jobs",
            json={
                "customer_id": waiting["customer"],
                "parent_job_id": waiting["job"],
                "name": "Exterior",
            },
        )
    )
    labor = _ok(
        company.post(
            "/api/items",
            json={"name": "Painting labor", "item_type": "service", "rate": 55},
        )
    )
    return {**waiting, "part": part["id"], "labor": labor["id"]}


def _terms(company, job_id, **terms):
    _ok(company.put(f"/api/jobs/{job_id}/contract", json=terms))


def _new(page, handled, job, job_id):
    _form(
        page,
        handled,
        f"InvoicesPage.showForm(null, {job['customer']}, {{ jobId: {job_id} }})",
    )


def _pick(page, selector, value):
    page.evaluate(
        """([sel, v]) => { const el = document.querySelector(sel);
            el.value = v; el.dispatchEvent(new Event('change', { bubbles: true })); }""",
        [selector, str(value)],
    )


def _invoice(client, job):
    found = client.get(f"/api/invoices?customer_id={job['customer']}").json()
    rows = found["items"] if isinstance(found, dict) else found
    assert len(rows) == 1
    return client.get(f"/api/invoices/{rows[0]['id']}").json()


def test_a_part_is_billed_as_the_nearest_job_above_it_with_terms(company, job, client):
    def bills(job_id):
        row = next(j for j in client.get("/api/jobs").json() if j["id"] == job_id)
        return row["bills_as"], row["bills_fee_pct"] and float(row["bills_fee_pct"])

    assert bills(job["part"]) == (None, None)
    _terms(company, job["job"], contract_type="cost_plus", fee_pct=15)
    assert bills(job["job"]) == bills(job["part"]) == ("cost_plus", 15.0)
    _terms(company, job["part"], contract_type="lump_sum")
    assert bills(job["part"]) == ("lump_sum", None)
    assert bills(job["job"]) == ("cost_plus", 15.0)


def test_the_form_fills_the_window_and_gives_it_back(browser, company, job):
    page, handled = _open(browser, company)
    try:
        _visit(page, handled, "#/invoices")
        page.set_viewport_size({"width": 1700, "height": 1000})
        _new(page, handled, job, job["job"])
        box = page.evaluate(
            """() => { const r = document.getElementById('modal').getBoundingClientRect();
                const f = document.querySelector('#invoice-form .form-actions').getBoundingClientRect();
                return [r.left, innerWidth - r.right, innerHeight - r.bottom, r.bottom - f.bottom,
                    document.getElementById('modal').scrollWidth - document.getElementById('modal').clientWidth]; }"""
        )
        assert all(0 <= gap <= 30 for gap in box), box
        page.evaluate("() => { App.modalDirty = false; closeModal(); }")
        page.evaluate("() => InvoicesPage.showWriteOff(1, 5)")
        assert page.evaluate("() => document.getElementById('modal').offsetWidth") < 800
    finally:
        page.close()


def test_hours_and_marked_up_costs_go_on_a_cost_plus_jobs_invoice(
    browser, company, job, client
):
    _terms(company, job["job"], contract_type="cost_plus", fee_pct=20)
    page, handled = _open(browser, company)
    try:
        _visit(page, handled, "#/invoices")
        _new(page, handled, job, job["job"])
        page.wait_for_function(
            "() => /\\(2\\)/.test(document.getElementById('inv-add-job-costs').textContent)"
        )
        assert page.evaluate(BUTTON)["text"] == "Add time and material (2)"
        assert page.evaluate(MARK) is True
        page.evaluate("() => InvoicesPage.openJobCosts()")
        assert page.inner_text("#inv-job-costs-h") == "Time and material to bill"
        # the job's own fee, not the company's default of 10
        assert float(page.input_value("#jc-markup")) == 20
        _pick(page, "#tm-item", job["labor"])
        assert page.input_value("#tm-rows .tm-rate") == "55"
        page.fill("#tm-rows .tm-day", "2026-11-05")
        page.fill("#tm-rows .tm-desc", "Sam, prep and prime")
        # typed and not added: the save stops, so no hours are lost
        page.fill("#tm-rows .tm-hours", "7.5")
        page.evaluate(SAVE)
        settle(page, handled)
        assert "not on the invoice yet" in page.evaluate(PROBLEM)
        # a second row, without its hours
        page.evaluate("() => InvoicesPage.addTimeRow(true)")
        page.fill("#tm-rows tr:nth-child(2) .tm-desc", "Sam, finish coat")
        page.fill("#tm-rows tr:nth-child(2) .tm-rate", "60")
        assert page.evaluate(ADD) is False
        assert page.evaluate(PROBLEM) == "Enter the hours worked, more than 0."
        page.fill("#tm-rows tr:nth-child(2) .tm-hours", "2")
        _tick(page, "#jc-costs tr:nth-child(3) .jc-pick", False)
        assert page.evaluate(ADD) is True
        assert [
            (r["desc"], r["rate"], len(r["costs"])) for r in page.evaluate(ROWS)
        ] == [
            ("Nov 5, 2026: Sam, prep and prime", "55", 0),
            ("Nov 5, 2026: Sam, finish coat", "60", 0),
            ("Structural consultant, Bill SC-77: Framing review", "360", 1),
        ]
        page.evaluate(SAVE)
        settle(page, handled)
        page.wait_for_function(f"() => !({OPEN})()", timeout=5000)
        inv = _invoice(client, job)
        assert [float(ln["amount"]) for ln in inv["lines"]] == [412.5, 120, 360]
        assert {ln["job_id"] for ln in inv["lines"]} == {job["job"]}
        assert [ln["cost_type"] for ln in inv["lines"][:2]] == ["labor", "labor"]
        # the next one starts on the item just used
        _new(page, handled, job, job["job"])
        page.evaluate("() => InvoicesPage.openJobCosts()")
        assert page.input_value("#tm-rows .tm-rate") == "55"
    finally:
        page.close()


def test_hours_alone_and_all_costs_unticked(browser, company, job):
    """No cost waits on the part, which follows the job above it; and the
    All box leaves every cost off."""
    _terms(company, job["job"], contract_type="cost_plus", fee_amount=500)
    page, handled = _open(browser, company)
    try:
        _visit(page, handled, "#/invoices")
        _new(page, handled, job, job["part"])
        assert page.evaluate(BUTTON)["text"] == "Add time and material"
        page.evaluate("() => InvoicesPage.openJobCosts()")
        assert page.locator("#jc-none").count() == 1
        assert page.evaluate(ADD) is False
        assert page.evaluate(PROBLEM) == "Enter some hours to bill."
        page.fill("#tm-rows .tm-hours", "3")
        page.fill("#tm-rows .tm-rate", "50")
        assert page.evaluate(ADD) is False
        assert page.evaluate(PROBLEM) == "Pick the item to bill time on."
        _pick(page, "#tm-item", job["labor"])
        assert page.input_value("#tm-rows .tm-rate") == "50"  # typed by hand
        assert page.evaluate(ADD) is True
        assert len(page.evaluate(ROWS)) == 1
        # a fixed fee marks nothing up
        _new(page, handled, job, job["job"])
        page.wait_for_function("() => InvoicesPage.jobCostsLeft().length === 2")
        page.evaluate("() => InvoicesPage.openJobCosts()")
        assert page.input_value("#jc-markup") == "0"
        _tick(page, "#jc-all", False)
        page.fill("#tm-rows .tm-hours", "1")
        assert page.evaluate(ADD) is True
        assert [len(r["costs"]) for r in page.evaluate(ROWS)] == [0]
    finally:
        page.close()


def test_a_job_with_no_terms_is_marked_cost_plus_from_the_form(
    browser, company, job, client
):
    page, handled = _open(browser, company)
    try:
        _visit(page, handled, "#/invoices")
        _new(page, handled, job, job["job"])
        page.wait_for_function("() => InvoicesPage.jobCostsLeft().length === 2")
        assert page.evaluate(BUTTON)["text"] == "Add job costs (2)"
        assert page.evaluate(MARK) is False
        page.evaluate("async () => { await InvoicesPage.markCostPlus(); }")
        assert page.evaluate(BUTTON)["text"] == "Add time and material (2)"
        assert page.evaluate(MARK) is True
        terms = client.get(f"/api/jobs/{job['job']}/contract").json()["contract"]
        assert terms["contract_type"] == "cost_plus"
        # a lump sum job is left as it was
        _terms(company, job["part"], contract_type="lump_sum")
        _new(page, handled, job, job["part"])
        assert page.evaluate(MARK) is True
        assert page.evaluate(BUTTON)["hidden"] is True
    finally:
        page.close()
