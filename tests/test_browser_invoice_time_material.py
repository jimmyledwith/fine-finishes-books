"""The invoice form fills the window, and on a cost-plus job its job costs
panel is Time and material: hours typed in at a rate, above the costs waiting
on the job. Every name and amount is made up. Skipped where playwright or its
Chromium is not installed."""

import os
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


def _plain(page):
    """Lines as they come: no titles, nothing combined."""
    for name in ("titles", "merge", "round"):
        _tick(page, f"#tidy-{name}", False)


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
        assert page.evaluate(BUTTON)["text"] == "Billable costs (2)"
        assert page.evaluate(MARK) is True
        page.evaluate("() => InvoicesPage.openJobCosts()")
        _plain(page)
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
        _tick(page, "#jc-costs tr:nth-child(4) .jc-pick", False)
        assert page.evaluate(ADD) is True
        assert [
            (r["desc"], r["rate"], len(r["costs"])) for r in page.evaluate(ROWS)
        ] == [
            ("Nov 5, 2026: Sam, prep and prime", "55", 0),
            ("Nov 5, 2026: Sam, finish coat", "60", 0),
            ("Framing review", "360", 1),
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
        _plain(page)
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
        assert page.evaluate(BUTTON)["text"] == "Billable costs (0)"
        page.evaluate("() => InvoicesPage.openJobCosts()")
        _plain(page)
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
        _plain(page)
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
        assert page.evaluate(BUTTON)["text"] == "Billable costs (2)"
        assert page.evaluate(MARK) is False
        page.evaluate("async () => { await InvoicesPage.markCostPlus(); }")
        assert page.evaluate(BUTTON)["text"] == "Billable costs (2)"
        assert page.evaluate(MARK) is True
        terms = client.get(f"/api/jobs/{job['job']}/contract").json()["contract"]
        assert terms["contract_type"] == "cost_plus"
        # a lump sum job is left as it was
        _terms(company, job["part"], contract_type="lump_sum")
        _new(page, handled, job, job["part"])
        assert page.evaluate(MARK) is True
        assert page.evaluate(BUTTON)["text"] == "Billable costs (0)"
    finally:
        page.close()


def test_a_cost_is_billed_on_the_item_its_memo_names(
    browser, company, job, client, seed_accounts
):
    """A sub's bill entered on an account names its item in the memo only:
    no item is asked for, and the line reads what was done."""

    def item(name, parent=None, **more):
        body = {"name": name, "item_type": "service", "rate": 0, **more}
        if parent:
            body["parent_item_id"] = parent
        return _ok(company.post("/api/items", json=body))["id"]

    top = item("10 Coating")
    outside = item("11 Outside", top)
    clean = item("Clean", outside)
    vendor = _ok(company.post("/api/vendors", json={"name": "Sample sub"}))
    memos = [
        "Lakeside owner:Lakeside \u2014 10 Coating:11 Outside:Clean - Wash the walls",
        "Lakeside owner:Lakeside \u2014 10 Coating:11 Outside:Cleanup - Haul off",
        "Sample primer",
    ]
    _ok(
        company.post(
            "/api/bills",
            json={
                "vendor_id": vendor["id"],
                "date": "2026-11-04",
                "bill_number": "SUB-1",
                "lines": [
                    {
                        "description": memo,
                        "account_id": seed_accounts["6000"].id,
                        "quantity": 1,
                        "rate": 100,
                        "job_id": job["part"],
                        "is_billable": True,
                    }
                    for memo in memos
                ],
            },
        )
    )
    _terms(company, job["job"], contract_type="cost_plus")
    page, handled = _open(browser, company)
    try:
        _visit(page, handled, "#/invoices")
        _new(page, handled, job, job["part"])
        page.wait_for_function("() => InvoicesPage.jobCostsLeft().length === 3")
        page.evaluate("() => InvoicesPage.openJobCosts()")
        _plain(page)
        _pick(page, "#jc-item", "")
        page.fill("#jc-markup", "0")
        # "Cleanup" is no item, and is not taken for Clean
        assert page.locator("#jc-costs .jc-on").all_inner_texts() == [
            "10 Coating › 11 Outside › Clean",
            "Item picked above",
            "Item picked above",
        ]
        assert page.evaluate(ADD) is False
        assert "SUB-1 line 2 has none of its own" in page.evaluate(PROBLEM)
        # the message goes once an item is picked
        _pick(page, "#jc-item", top)
        assert page.evaluate(PROBLEM) == ""
        _pick(page, "#jc-item", "")
        _tick(page, "#jc-costs tr:nth-child(4) .jc-pick", False)
        _tick(page, "#jc-costs tr:nth-child(5) .jc-pick", False)
        assert page.evaluate(ADD) is True
        assert [r["desc"] for r in page.evaluate(ROWS)] == ["Wash the walls"]
        page.evaluate(SAVE)
        settle(page, handled)
        page.wait_for_function(f"() => !({OPEN})()", timeout=5000)
        assert [ln["item_id"] for ln in _invoice(client, job)["lines"]] == [clean]
    finally:
        page.close()


def test_sub_labor_is_billed_at_the_rate_charged_not_the_rate_paid(
    browser, company, job, client, seed_accounts
):
    """The hours come from the sub's bill, the rate is the company's own:
    typed once, changed on a line, and offered again next time. The cost is
    billed in full either way, and material keeps its markup."""
    vendor = _ok(company.post("/api/vendors", json={"name": "Sample sub"}))
    line = {
        "account_id": seed_accounts["6000"].id,
        "job_id": job["part"],
        "is_billable": True,
    }
    _ok(
        company.post(
            "/api/bills",
            json={
                "vendor_id": vendor["id"],
                "date": "2026-11-04",
                "bill_number": "SUB-2",
                "lines": [
                    {**line, "quantity": 18, "rate": 20, "cost_type": "labor"},
                    {**line, "quantity": 1, "rate": 180, "cost_type": "labor"},
                    {**line, "quantity": 2, "rate": 50, "cost_type": "material"},
                ],
            },
        )
    )
    _terms(company, job["job"], contract_type="cost_plus", fee_pct=10)
    page, handled = _open(browser, company)
    try:
        _visit(page, handled, "#/invoices")
        _new(page, handled, job, job["part"])
        page.wait_for_function("() => InvoicesPage.jobCostsLeft().length === 3")
        page.evaluate("() => InvoicesPage.openJobCosts()")
        _plain(page)
        _pick(page, "#jc-item", job["labor"])
        assert page.locator("#jc-costs .jc-hourly").count() == 2  # not material
        charge = "#jc-costs .jc-charge"
        # no rate yet: at cost with the markup, and said
        assert "2 labor lines have no rate" in page.inner_text("#jc-unpriced")
        assert page.locator(charge).all_inner_texts() == [
            "$396.00",
            "$198.00",
            "$110.00",
        ]
        page.fill("#tm-bill-rate", "45")
        assert page.locator(charge).all_inner_texts() == ["$810.00", "$0.00", "$110.00"]
        assert page.locator("#jc-unpriced").is_hidden()
        # a lump sum has no hours to go by: asked for, never guessed
        assert page.evaluate(ADD) is False
        assert "Enter the hours for Bill SUB-2 line 2" in page.evaluate(PROBLEM)
        page.fill("#jc-costs tr:nth-child(4) .jc-hours", "4")
        page.fill("#jc-costs tr:nth-child(4) .jc-rate", "50")
        # the rate changed again: a line's own rate stays
        page.fill("#tm-bill-rate", "48")
        assert page.locator(charge).all_inner_texts() == [
            "$864.00",
            "$200.00",
            "$110.00",
        ]
        assert "$1,174.00" in page.inner_text("#jc-total")
        assert page.evaluate(ADD) is True
        page.evaluate(SAVE)
        settle(page, handled)
        page.wait_for_function(f"() => !({OPEN})()", timeout=5000)
        inv = _invoice(client, job)
        assert [
            (float(ln["quantity"]), float(ln["rate"]), float(ln["amount"]))
            for ln in inv["lines"]
        ] == [(18, 48, 864), (4, 50, 200), (2, 55, 110)]
        assert (
            client.get(f"/api/jobs/{job['part']}/unbilled-costs").json()["count"] == 0
        )
        _new(page, handled, job, job["part"])
        page.evaluate("() => InvoicesPage.openJobCosts()")
        _plain(page)
        assert page.input_value("#tm-bill-rate") == "48"
    finally:
        page.close()


def test_the_lines_go_on_under_titles_combined_and_in_whole_dollars(
    browser, company, job, client, seed_accounts
):
    """Labor and Material titles; the same work, and the same thing bought
    twice, on one line with nothing lost from the hours or the money; a
    vague description pointed at; and the titles print as words alone."""
    vendor = _ok(company.post("/api/vendors", json={"name": "Sample sub"}))
    line = {
        "account_id": seed_accounts["6000"].id,
        "job_id": job["part"],
        "is_billable": True,
    }
    wash = "Lakeside owner:Lakeside \u2014 Painting labor - Wash the walls"
    labor = {**line, "cost_type": "labor", "description": wash}
    stuff = {**line, "cost_type": "material", "description": "Sample cleaner"}
    _ok(
        company.post(
            "/api/bills",
            json={
                "vendor_id": vendor["id"],
                "date": "2026-11-04",
                "bill_number": "SUB-3",
                "lines": [
                    {**stuff, "quantity": 1, "rate": 40.09},
                    {**labor, "quantity": 18, "rate": 20},
                    {**labor, "quantity": 26.3, "rate": 17.5},
                    {**stuff, "quantity": 2, "rate": 40.095},
                    {**stuff, "quantity": 1, "rate": 6.46, "description": "Sundries"},
                ],
            },
        )
    )
    _terms(company, job["job"], contract_type="cost_plus")
    page, handled = _open(browser, company)
    try:
        _visit(page, handled, "#/invoices")
        _new(page, handled, job, job["part"])
        page.wait_for_function("() => InvoicesPage.jobCostsLeft().length === 5")
        page.evaluate("() => InvoicesPage.openJobCosts()")
        page.fill("#jc-markup", "0")
        page.fill("#tm-bill-rate", "50")
        _pick(page, "#jc-item", job["labor"])
        assert page.locator("#jc-costs .jc-vague").count() == 1
        page.fill("#jc-costs tr:nth-child(8) .jc-text", "Sample brush set")
        _tick(page, "#tidy-round", True)
        assert page.evaluate(ADD) is True
        assert [r["desc"] for r in page.evaluate(ROWS)] == [
            "LABOR",
            "Wash the walls",
            "MATERIAL",
            "Sample cleaner",
            "Sample brush set",
        ]
        page.evaluate(SAVE)
        settle(page, handled)
        page.wait_for_function(f"() => !({OPEN})()", timeout=5000)
        inv = _invoice(client, job)
        assert [
            (float(ln["quantity"]), float(ln["amount"]), len(ln["billed_costs"]))
            for ln in inv["lines"]
        ] == [(1, 0, 0), (44.3, 2215, 2), (1, 0, 0), (3, 120, 2), (1, 6, 1)]
        # rounding what is charged leaves no pennies of the cost waiting
        assert (
            client.get(f"/api/jobs/{job['part']}/unbilled-costs").json()["count"] == 0
        )
    finally:
        page.close()


def test_labor_added_later_goes_above_the_material_title(browser, company, job):
    _terms(company, job["job"], contract_type="cost_plus")
    page, handled = _open(browser, company)
    try:
        _visit(page, handled, "#/invoices")
        _new(page, handled, job, job["job"])
        page.wait_for_function("() => InvoicesPage.jobCostsLeft().length === 2")
        page.evaluate("() => InvoicesPage.openJobCosts()")
        assert page.evaluate(ADD) is True
        page.evaluate("() => InvoicesPage.openJobCosts()")
        _pick(page, "#tm-item", job["labor"])
        page.fill("#tm-rows .tm-day", "")
        page.fill("#tm-rows .tm-desc", "Touch up")
        page.fill("#tm-rows .tm-hours", "2")
        page.fill("#tm-rows .tm-rate", "50")
        assert page.evaluate(ADD) is True
        assert [r["desc"] for r in page.evaluate(ROWS)] == [
            "LABOR",
            "Touch up",
            "MATERIAL",
            "Framing review",
            "Site visit",
        ]
    finally:
        page.close()


def test_ones_are_filled_in_and_a_line_takes_its_items_price_and_tag(
    browser, company, job, client, seed_accounts
):
    """A quantity of 1 shows, an hour's work and a purchase alike; labor
    with no rate typed starts at its item's price, which a rate typed at the
    top replaces; and a "(QB item: ...)" note names the item and stays off
    the invoice with the order number."""
    paint = _ok(
        company.post(
            "/api/items",
            json={"name": "SAMPLE PAINTS", "item_type": "product", "rate": 0},
        )
    )
    vendor = _ok(company.post("/api/vendors", json={"name": "Sample sub"}))
    line = {
        "account_id": seed_accounts["6000"].id,
        "job_id": job["part"],
        "is_billable": True,
        "quantity": 1,
    }
    _ok(
        company.post(
            "/api/bills",
            json={
                "vendor_id": vendor["id"],
                "date": "2026-11-04",
                "bill_number": "SUB-4",
                "lines": [
                    {
                        **line,
                        "rate": 17.5,
                        "cost_type": "labor",
                        "item_id": job["labor"],
                        "description": "Moving",
                    },
                    {
                        **line,
                        "rate": 53.05,
                        "cost_type": "material",
                        "description": "Sample topcoat (order 1-22-3) "
                        "(QB item: SAMPLE PAINTS)",
                    },
                ],
            },
        )
    )
    _terms(company, job["job"], contract_type="cost_plus")
    page, handled = _open(browser, company)
    try:
        _visit(page, handled, "#/invoices")
        _new(page, handled, job, job["part"])
        page.wait_for_function("() => InvoicesPage.jobCostsLeft().length === 2")
        page.evaluate("() => InvoicesPage.openJobCosts()")
        page.fill("#jc-markup", "0")
        hours = "() => $$('#jc-costs .jc-hours').map(b => b.value)"
        rates = "() => $$('#jc-costs .jc-rate').map(b => b.value)"
        assert page.evaluate(hours) == ["1", "1"]
        assert page.evaluate(rates) == ["55", ""]
        page.fill("#tm-bill-rate", "50")
        assert page.evaluate(rates) == ["50", ""]
        page.fill("#tm-bill-rate", "")
        assert page.evaluate(rates) == ["55", ""]
        assert page.evaluate(ADD) is True
        page.evaluate(SAVE)
        settle(page, handled)
        page.wait_for_function(f"() => !({OPEN})()", timeout=5000)
        lines = _invoice(client, job)["lines"]
        assert [
            (ln["description"], ln["item_id"], float(ln["amount"])) for ln in lines
        ] == [
            ("LABOR", None, 0),
            ("Moving", job["labor"], 55),
            ("MATERIAL", None, 0),
            ("Sample topcoat", paint["id"], 53.05),
        ]
    finally:
        page.close()


def test_costs_are_grouped_as_labor_and_material_with_a_markup_from_settings(
    browser, company, job, client, seed_accounts
):
    """Costs entered in a mixed order list under Labor then Material, each
    with its own tick and subtotal, and the default markup in Settings starts
    the material markup of a cost-plus job with no fee of its own."""
    _ok(company.put("/api/settings", json={"job_cost_markup_pct": "20"}))
    vendor = _ok(company.post("/api/vendors", json={"name": "Sample sub"}))
    line = {
        "account_id": seed_accounts["6000"].id,
        "job_id": job["part"],
        "is_billable": True,
        "quantity": 1,
        "item_id": job["labor"],
    }
    _ok(
        company.post(
            "/api/bills",
            json={
                "vendor_id": vendor["id"],
                "date": "2026-11-05",
                "bill_number": "SUB-5",
                "lines": [
                    {**line, "rate": r, "cost_type": kind, "description": words}
                    for r, kind, words in (
                        (10, "material", "Tape"),
                        (20, "labor", "Sanding"),
                        (30, "material", "Primer"),
                        (25, "labor", "Priming"),
                    )
                ],
            },
        )
    )
    _terms(company, job["job"], contract_type="cost_plus")
    page, handled = _open(browser, company)
    try:
        _visit(page, handled, "#/invoices")
        _new(page, handled, job, job["part"])
        page.wait_for_function("() => InvoicesPage.jobCostsLeft().length === 4")
        page.evaluate("() => InvoicesPage.openJobCosts()")
        order = "() => $$('#jc-costs .jc-group th, #jc-costs .jc-text').map(e => e.value || e.textContent)"
        assert page.evaluate(order) == [
            "Labor",
            "Sanding",
            "Priming",
            "Material",
            "Tape",
            "Primer",
        ]
        totals = "() => $$('#jc-costs .jc-group-total').map(e => e.textContent)"
        assert page.input_value("#jc-markup") == "20"
        # two hours at the item's 55; 40.00 of material and a fifth
        assert page.evaluate(totals) == ["$110.00", "$48.00"]
        heads = page.locator("#jc-costs .jc-group-pick")
        _tick(page, "#jc-costs [data-group-head^=labor] .jc-group-pick", False)
        assert page.evaluate(totals) == ["$0.00", "$48.00"]
        assert "$48.00" in page.inner_text("#jc-total")
        _tick(page, "#jc-costs tr:last-child .jc-pick", False)
        assert not heads.nth(1).is_checked()
        assert page.evaluate(totals) == ["$0.00", "$12.00"]
        if os.environ.get("TM_SHOT"):
            page.locator("#inv-job-costs").screenshot(path=os.environ["TM_SHOT"])
    finally:
        page.close()


PANEL = "() => !document.getElementById('inv-job-costs').hidden"
TICKS = "() => $$('#jc-costs .jc-pick').map(b => b.checked)"


def test_the_costs_open_by_themselves_on_a_job_and_say_why_when_none_wait(
    browser, company, job, client, seed_accounts
):
    """Choosing a job with costs waiting opens the list, with the keyboard
    left where it was; the setting turns that off. The button is there with
    none waiting and says what is not marked Billable; costs ticked and not
    added stop the save."""
    page, handled = _open(browser, company)
    try:
        _visit(page, handled, "#/invoices")
        _form(page, handled, "InvoicesPage.showForm()")
        assert page.evaluate(BUTTON)["hidden"] is True
        _pick(page, "#inv-customer-select", job["customer"])
        page.wait_for_function("() => InvoicesPage.jobCostsLeft().length === 2")
        assert page.evaluate(BUTTON)["text"] == "Billable costs (2)"
        assert page.evaluate(PANEL) is False  # a customer alone opens nothing
        _pick(page, '#invoice-form [name="job_id"]', job["job"])
        page.wait_for_function(PANEL)
        assert page.evaluate(TICKS) == [True, True]
        assert page.evaluate("() => document.activeElement.id") != "inv-job-costs-h"
        page.evaluate(SAVE)
        settle(page, handled)
        assert "not on the invoice yet" in page.evaluate(PROBLEM)
        # the part has none, and one cost entered without Billable
        vendor = _ok(company.post("/api/vendors", json={"name": "Sample sub"}))
        _ok(
            company.post(
                "/api/bills",
                json={
                    "vendor_id": vendor["id"],
                    "date": "2026-11-04",
                    "bill_number": "SUB-6",
                    "job_id": job["part"],
                    "lines": [
                        {
                            "account_id": seed_accounts["6000"].id,
                            "quantity": 1,
                            "rate": 40,
                        }
                    ],
                },
            )
        )
        _pick(page, '#invoice-form [name="job_id"]', job["part"])
        page.wait_for_function(
            "() => document.getElementById('inv-add-job-costs').textContent.includes('(0)')"
        )
        assert page.evaluate(PANEL) is False
        page.evaluate("() => InvoicesPage.jobCostButton()")
        assert "1 cost on this job is not marked Billable" in page.inner_text(
            "#jc-none"
        )
        assert page.locator("#jc-add").count() == 0
        _ok(company.put("/api/settings", json={"job_cost_auto_open": "false"}))
        _new(page, handled, job, job["job"])
        page.wait_for_function("() => InvoicesPage.jobCostsLeft().length === 2")
        settle(page, handled)
        assert page.evaluate(PANEL) is False
    finally:
        page.close()


def test_costs_of_a_job_with_an_estimate_start_unticked(browser, company, job):
    _ok(
        company.post(
            "/api/estimates",
            json={
                "customer_id": job["customer"],
                "job_id": job["job"],
                "date": "2026-11-01",
                "lines": [{"description": "The job", "quantity": 1, "rate": 900}],
            },
        )
    )
    page, handled = _open(browser, company)
    try:
        _visit(page, handled, "#/invoices")
        _new(page, handled, job, job["job"])
        page.wait_for_function(PANEL)
        assert page.evaluate(TICKS) == [False, False]
        assert "This job has an estimate" in page.inner_text("#jc-costs .jc-priced")
        # marked cost-plus, they are billed as they come
        page.evaluate("() => InvoicesPage.markCostPlus()")
        page.wait_for_function("() => $$('#jc-costs .jc-hours').length === 2")
        settle(page, handled)
        assert page.evaluate(TICKS) == [True, True]
        assert page.locator(".jc-priced").count() == 0
        if os.environ.get("TM_SHOT"):
            page.evaluate("() => document.getElementById('splash')?.remove()")
            page.screenshot(path=os.environ["TM_SHOT"], full_page=True)
    finally:
        page.close()


def test_the_number_and_the_address_are_typed_on_the_form(
    browser, company, job, client
):
    _ok(
        company.put(
            f"/api/customers/{job['customer']}",
            json={"bill_address1": "1 Sample St", "bill_address2": "Suite 2"},
        )
    )
    page, handled = _open(browser, company)
    try:
        for kind, call, form, customer in (
            ("invoices", "InvoicesPage", "#invoice-form", "#inv-customer-select"),
            ("estimates", "EstimatesPage", "#est-form", "#est-customer-select"),
        ):
            _visit(page, handled, f"#/{kind}")
            field = kind[:-1] + "_number"
            first = client.get(f"/api/{kind}/next-number").json()["number"]
            typed = first.rstrip("0123456789") + "1449"
            for number, street, two in (
                (None, "1 Sample St", "Suite 2"),
                (typed, "9 Other Rd", None),
            ):
                _form(page, handled, f"{call}.showForm()")
                _pick(page, customer, job["customer"])
                settle(page, handled)
                assert page.input_value(f'{form} [name="bill_address1"]') == (
                    "1 Sample St"
                )
                if number:
                    page.fill(f'{form} [name="{field}"]', number)
                    page.fill(f'{form} [name="bill_address1"]', street)
                    page.fill(f'{form} [name="bill_address2"]', "")
                else:
                    assert page.input_value(f'{form} [name="{field}"]') == first
                page.fill(f"{form} .line-desc", "Work")
                page.fill(f"{form} .line-rate", "100")
                page.evaluate("(f) => document.querySelector(f).requestSubmit()", form)
                settle(page, handled)
                page.wait_for_function(f"() => !({OPEN})()", timeout=5000)
                rows = client.get(f"/api/{kind}").json()
                rows = rows["items"] if isinstance(rows, dict) else rows
                doc = next(r for r in rows if r[field] == (number or first))
                doc = client.get(f"/api/{kind}/{doc['id']}").json()
                assert doc["bill_address1"] == street
                assert (doc["bill_address2"] or None) == two
    finally:
        page.close()


BILLABLE = "() => $$('.line-billable').map(b => b.checked)"


def test_billable_follows_the_job_on_new_lines_only(
    browser, company, job, client, seed_accounts
):
    page, handled = _open(browser, company)
    try:
        for route, call, form in (
            ("#/bills", "BillsPage", "#bill-form"),
            ("#/expenses", "ExpensesPage", "#expense-form"),
        ):
            _visit(page, handled, route)
            _form(page, handled, f"{call}.showForm()")
            page.evaluate(f"() => {call}.addLine()")
            rows = page.evaluate(BILLABLE)
            assert not any(rows)
            _pick(page, f"{form} tr .line-job", job["job"])
            assert page.evaluate(BILLABLE) == [True] + rows[1:]
            _pick(page, f'{form} [name="job_id"]', job["part"])
            assert all(page.evaluate(BILLABLE))
            # by hand it stays, and a line added after follows the header
            _tick(page, f"{form} .line-billable", False)
            _pick(page, f"{form} tr .line-job", job["part"])
            page.evaluate(f"() => {call}.addLine()")
            assert page.evaluate(BILLABLE) == [False] + [True] * len(rows)
        # a saved line keeps what it was saved with
        vendor = _ok(company.post("/api/vendors", json={"name": "Sample sub"}))
        bill = _ok(
            company.post(
                "/api/bills",
                json={
                    "vendor_id": vendor["id"],
                    "date": "2026-11-04",
                    "bill_number": "SUB-7",
                    "job_id": job["part"],
                    "lines": [
                        {
                            "account_id": seed_accounts["6000"].id,
                            "quantity": 1,
                            "rate": 40,
                        }
                    ],
                },
            )
        )
        _visit(page, handled, "#/bills")
        _form(page, handled, f"BillsPage.showForm({bill['id']})")
        _pick(page, '#bill-form [name="job_id"]', job["job"])
        assert page.evaluate(BILLABLE)[0] is False
    finally:
        page.close()


def test_card_charge_and_make_invoice(browser, company, job, client):
    card = _ok(
        company.post(
            "/api/accounts",
            json={
                "name": "Sample Card",
                "account_number": "2150",
                "account_type": "liability",
                "bank_kind": "credit_card",
            },
        )
    )
    page, handled = _open(browser, company)
    try:
        _visit(page, handled, "#/")
        _form(page, handled, "ExpensesPage.showForm(null, { card: true })")
        assert page.inner_text("#modal-title") == "Card Charge"
        paid = page.evaluate(
            "() => [...document.querySelector('#expense-form').paid_from_account_id.options].map(o => o.text)"
        )
        assert any("Sample Card" in p for p in paid)
        assert not any("hecking" in p for p in paid)
        assert card["id"]
        # the report's button opens that job's invoice on its list
        _visit(page, handled, "#/reports")
        page.evaluate("async () => { await ReportsPage.unbilledJobCosts(); }")
        page.wait_for_selector('button[aria-label^="Make invoice for"]')
        page.evaluate(
            """() => document.querySelector('button[aria-label^="Make invoice for"]').click()"""
        )
        page.wait_for_function(
            "() => document.getElementById('inv-job-costs')?.hidden === false"
        )
        assert page.evaluate(TICKS) == [True, True]
        assert page.evaluate(
            "() => document.getElementById('invoice-form').job_id.value"
        ) == str(job["job"])
    finally:
        page.close()


def test_a_check_is_written_on_a_form_like_a_check(
    browser, company, job, client, seed_accounts
):
    vendor = _ok(
        company.post(
            "/api/vendors",
            json={
                "name": "Sample payee",
                "address1": "1 Sample St",
                "city": "Sampleton",
                "state": "TX",
                "zip": "00000",
            },
        )
    )
    _ok(
        company.post(
            "/api/bills",
            json={
                "vendor_id": vendor["id"],
                "date": "2026-11-04",
                "bill_number": "S-9",
                "lines": [
                    {"account_id": seed_accounts["6000"].id, "quantity": 1, "rate": 75}
                ],
            },
        )
    )
    page, handled = _open(browser, company)
    try:
        page.evaluate(
            "() => { window.__opened = []; window.open = (u) => { window.__opened.push(u); return null; }; }"
        )
        for number, later in (("2050", False), ("2051", True)):
            _visit(page, handled, "#/expenses")
            _form(page, handled, "ExpensesPage.showForm(null, { check: true })")
            assert page.inner_text("#modal-title") == "Write Check"
            settle(page, handled)
            if later:
                # the series goes on from the one before
                page.wait_for_function(
                    "() => document.getElementById('check-number').value === '2051'"
                )
            page.fill("#check-number", number)
            # room for a long name, as on the check
            assert page.locator(".check-face-payee .cbx").bounding_box()["width"] > 300
            _pick(page, "#expense-vendor", vendor["id"])
            page.wait_for_function(
                "() => !document.getElementById('check-open-bills').hidden"
            )
            assert "1 open bill ($75.00)" in page.inner_text("#check-open-bills")
            assert "Sampleton, TX 00000" in page.inner_text("#check-address")
            page.fill('#expense-form [name="amount"]', "1990.5")
            assert page.inner_text("#check-words") == (
                "One Thousand Nine Hundred Ninety and 50/100"
            )
            page.fill('#expense-form [name="memo"]', "Sample memo")
            _pick(page, "#expense-lines .line-account", seed_accounts["6000"].id)
            _pick(page, "#expense-lines .line-job", job["part"])
            assert page.evaluate(BILLABLE) == [True]
            if os.environ.get("CHECK_SHOT") and not later:
                page.evaluate("() => document.getElementById('splash')?.remove()")
                page.screenshot(path=os.environ["CHECK_SHOT"])
            if later:
                _tick(page, "#check-print-later", True)
                assert page.evaluate(
                    "() => document.getElementById('check-save-print').hidden"
                )
                page.evaluate(
                    "() => document.getElementById('expense-form').requestSubmit()"
                )
            else:
                page.evaluate(
                    "() => document.getElementById('expense-form').requestSubmit(document.getElementById('check-save-print'))"
                )
            settle(page, handled)
            page.wait_for_function(f"() => !({OPEN})()", timeout=5000)
        rows = [
            r
            for r in client.get("/api/expenses").json()
            if r["payee"] == "Sample payee"
        ]
        assert [r["reference"] for r in rows] == ["To print", "2050"]
        assert all(r["memo"] == "Sample memo" for r in rows)
        first = rows[1]["id"]
        assert page.evaluate("() => window.__opened") == [
            f"/api/checks/print?transaction_id={first}"
        ]
        # it is on Print Checks with the number it will take
        page.evaluate("async () => { await BillsPage.showPrintChecks(); }")
        row = f'.batch-check-row[data-txn="{rows[0]["id"]}"]'
        _tick(page, f"{row} .batch-check", True)
        assert page.input_value(f"{row} .batch-number") == "2051"
        page.evaluate("async () => { await BillsPage.printSelectedChecks(); }")
        settle(page, handled)
        printed = client.get(f"/api/expenses/{rows[0]['id']}").json()
        assert printed["reference"] == "2051"
        # the settings for QuickBooks' paper, in one press
        _visit(page, handled, "#/settings")
        page.evaluate("() => SettingsPage.useVoucherChecks()")
        assert page.evaluate(
            """() => ['check_stock', 'check_position'].map(n => document.querySelector(`[name="${n}"]`).value)"""
        ) == ["preprinted", "top"]
    finally:
        page.close()


def test_an_estimate_line_takes_the_estimating_rate_and_never_the_cost(
    browser, company, job, client
):
    def item(name, **more):
        body = {"name": name, "item_type": "service", "rate": 45, "cost": 20, **more}
        return _ok(company.post("/api/items", json=body))["id"]

    priced = item("Sample walls", estimating_rate=2.5, estimating_unit="SF")
    plain = item("Sample trim")
    free = item("Sample touch up", estimating_rate=0)
    page, handled = _open(browser, company)
    line = """() => { const r = document.querySelector('#est-lines tr');
        const v = (c) => r.querySelector(c).value;
        return [v('.line-rate'), v('.line-unit-cost'), v('.line-unit')]; }"""
    try:
        _visit(page, handled, "#/estimates")
        _form(page, handled, "EstimatesPage.showForm()")
        _pick(page, "#est-customer-select", job["customer"])
        for picked, shown in (
            (plain, ["45", "", ""]),
            (free, ["0", "", ""]),
            (priced, ["2.5", "", "SF"]),
        ):
            _pick(page, "#est-lines .line-item", picked)
            assert page.evaluate(line) == shown
        assert (
            page.get_attribute("#est-lines .line-unit-cost", "placeholder") == "cost 20"
        )
        page.fill("#est-lines .line-qty", "100")
        # a cost typed in still prices the line, and clearing it frees the rate
        page.fill("#est-lines .line-unit-cost", "30")
        assert page.evaluate(line)[0] == "30"
        page.fill("#est-lines .line-unit-cost", "")
        page.fill("#est-lines .line-rate", "2.5")
        page.evaluate("() => document.getElementById('est-form').requestSubmit()")
        settle(page, handled)
        page.wait_for_function(f"() => !({OPEN})()", timeout=5000)
        est = next(
            e
            for e in client.get("/api/estimates").json()
            if e["customer_id"] == job["customer"]
        )
        assert float(est["total"]) == 250
        # an invoice line on the same item is at the billing rate
        _visit(page, handled, "#/invoices")
        _form(page, handled, "InvoicesPage.showForm()")
        _pick(page, "#inv-lines .line-item", priced)
        assert float(page.input_value("#inv-lines .line-rate")) == 45
        page.evaluate("() => closeModal()")
        # the item's own form: blank clears it, 0 stays
        _visit(page, handled, "#/items")
        _form(page, handled, f"ItemsPage.showForm({priced})")
        if os.environ.get("ITEM_SHOT"):
            page.evaluate("() => document.getElementById('splash')?.remove()")
            page.screenshot(path=os.environ["ITEM_SHOT"])
        assert page.input_value('#item-form [name="estimating_rate"]') == "2.5"
        for typed, kept in (("0", 0), ("", None)):
            page.fill('#item-form [name="estimating_rate"]', typed)
            page.evaluate("() => document.getElementById('item-form').requestSubmit()")
            settle(page, handled)
            page.wait_for_function(f"() => !({OPEN})()", timeout=5000)
            got = client.get(f"/api/items/{priced}").json()["estimating_rate"]
            assert (got if got is None else float(got)) == kept
            _form(page, handled, f"ItemsPage.showForm({priced})")
    finally:
        page.close()


def test_a_rows_boxes_line_up_with_a_tag_under_one_of_them(
    browser, company, job, client
):
    """A billed cost's tag hangs under its description; the boxes, the amount
    and the buttons of the row stay on one line. The boxes after Bill To fill
    in beside it, and Job is under Customer."""
    page, handled = _open(browser, company)
    middles = """(sel) => [...document.querySelector(sel).cells]
        .map(c => [...c.querySelectorAll('input, select, button')].find(e => e.offsetWidth > 0))
        .filter(Boolean).map(e => { const r = e.getBoundingClientRect();
            return (r.top + r.bottom) / 2; })"""
    try:
        page.set_viewport_size({"width": 1700, "height": 1250})
        _visit(page, handled, "#/invoices")
        _new(page, handled, job, job["job"])
        page.wait_for_function(PANEL)
        page.evaluate(ADD)
        settle(page, handled)
        row = "#inv-lines tr:has(.line-job-cost)"
        assert page.locator(row).count()
        for sel in (row, "#inv-lines tr"):
            at = page.evaluate(middles, sel)
            assert max(at) - min(at) <= 4, (sel, at)
        tops = page.evaluate(
            """() => { const t = (e) => Math.round(e.closest('.form-group').getBoundingClientRect().top);
            const f = document.getElementById('invoice-form');
            return [t(f.bill_address1), t(f.tax_rate), t(f.customer_id), t(f.job_id), f.bill_address1.closest('.form-group').getBoundingClientRect().bottom]; }"""
        )
        assert tops[0] < tops[1] < tops[4] and tops[2] < tops[3] < tops[0]
        if os.environ.get("ROW_SHOT"):
            page.evaluate("() => document.getElementById('splash')?.remove()")
            page.screenshot(path=os.environ["ROW_SHOT"])
            for kind, name in (("Estimates", "est"), ("Bills", "bill")):
                _visit(page, handled, f"#/{kind.lower()}")
                _form(page, handled, f"{kind}Page.showForm()")
                page.evaluate("() => document.getElementById('splash')?.remove()")
                page.screenshot(path=f"/tmp/row_{name}.png")
    finally:
        page.close()


def test_the_invoice_template_is_chosen_beside_its_sample(
    browser, company, job, client
):
    made = _ok(
        company.post(
            "/api/invoices",
            json={
                "customer_id": job["customer"],
                "date": "2026-07-01",
                "lines": [{"description": "Clean up", "quantity": 7, "rate": 45}],
            },
        )
    )
    page, handled = _open(browser, company)

    def heads():
        sample = page.frame_locator("#doc-template-sample")
        return sample.locator("table.line-items > thead th").all_text_contents()

    def until(wanted):
        for _ in range(50):
            settle(page, handled)
            if heads() == wanted:
                return
            page.wait_for_timeout(100)
        assert heads() == wanted

    try:
        _visit(page, handled, "#/settings")
        # the sample is not asked for until its section is looked at
        assert page.locator("#doc-col-rate").count() == 0
        page.evaluate("""() => { SettingsPage.openGroup('sales');
                document.getElementById('settings-doc-template').scrollIntoView(); }""")
        page.wait_for_function(
            "() => SettingsPage._docTemplate.asked > 0", timeout=5000
        )
        until(["Description", "Qty", "Rate", "Amount"])
        assert page.evaluate("() => SettingsPage.isDirty()") is False
        page.evaluate("() => SettingsPage.useDocTemplate('quickbooks')")
        until(["Description", "Quantity", "Amount"])
        assert page.evaluate("() => SettingsPage.isDirty()") is True
        assert not page.is_checked("#invoice-show-amount-due")
        # a column ticked on comes in before Amount, and moves by its arrows
        _tick(page, "#doc-col-item", True)
        until(["Description", "Quantity", "Item", "Amount"])
        for _ in range(2):
            page.evaluate("() => SettingsPage.moveDocColumn('item', -1)")
            settle(page, handled)
        until(["Item", "Description", "Quantity", "Amount"])
        # a heading is typed, and the box keeps the place being typed in
        page.evaluate(
            """() => { const el = document.getElementById('doc-col-title-quantity');
                el.value = 'How many'; el.dispatchEvent(new Event('input', {bubbles: true})); }"""
        )
        until(["Item", "Description", "How many", "Amount"])
        _tick(page, "#doc-col-item", False)
        until(["Description", "How many", "Amount"])
        # the estimate has its own, untouched
        page.evaluate("() => SettingsPage.showDocTemplate('estimate')")
        until(["Description", "Qty", "Rate", "Amount"])
        page.evaluate("() => document.getElementById('settings-form').requestSubmit()")
        settle(page, handled)
        saved = client.get("/api/settings").json()
        assert '"title":"How many"' in saved["invoice_template"]
        assert saved["estimate_template"] == ""
        assert saved["invoice_show_amount_due"] == "false"
        # the invoice offers a copy with the rate on it
        _visit(page, handled, "#/invoices")
        page.evaluate(f"async () => {{ await InvoicesPage.view({made['id']}); }}")
        button = page.locator("button", has_text="Save PDF with Rate")
        assert "with_rate=true" in button.get_attribute("onclick")
    finally:
        page.close()


def test_a_job_is_added_from_the_estimate_and_the_invoice(
    browser, company, job, client
):
    page, handled = _open(browser, company)
    JOB = '#modal select[name="job_id"]'

    def jobs(name):
        return [j for j in client.get("/api/jobs").json() if j["name"] == name]

    def choose(typed):
        """Type in the job box and take "+ New Job", the list's last row."""
        box = page.locator("#modal .form-group:has(select[name=job_id]) .cbx-input")
        box.focus()
        box.fill(typed)
        assert "New Job" in page.locator(".cbx-popup li").last.text_content()
        page.keyboard.press("ArrowUp")
        page.keyboard.press("Enter")
        settle(page, handled)

    def estimates():
        found = client.get("/api/estimates").json()
        return found["items"] if isinstance(found, dict) else found

    before = {e["id"] for e in estimates()}
    try:
        _visit(page, handled, "#/estimates")
        _form(page, handled, "EstimatesPage.showForm()")
        # no customer yet: it says so, and the box has no job
        choose("Sample porch")
        assert page.locator(".job-quick-add").is_hidden()
        assert page.input_value(JOB) == ""

        _pick(page, "#est-customer-select", job["customer"])
        choose("Sample porch")
        assert page.locator(".job-quick-add").is_visible()
        # the name typed is carried over, and nothing takes "__new__" for a job
        assert page.input_value(".jqa-name") == "Sample porch"
        assert page.input_value(JOB) == ""
        # the estimate is not saved without the job that was typed
        page.evaluate("() => document.getElementById('est-form').requestSubmit()")
        settle(page, handled)
        assert {e["id"] for e in estimates()} == before
        page.select_option(".jqa-under", str(job["job"]))
        page.fill(".jqa-address", "100 Sample Street")
        page.press(".jqa-address", "Enter")
        settle(page, handled)
        (made,) = jobs("Sample porch")
        assert made["customer_id"] == job["customer"]
        assert made["parent_job_id"] == job["job"]
        assert made["site_address"] == "100 Sample Street"
        assert made["status"] == "pending"
        assert page.input_value(JOB) == str(made["id"])
        assert page.locator(".job-quick-add").is_hidden()

        # the same name again is refused, and the box stays open with it
        choose("Sample porch 2")
        page.fill(".jqa-name", "Sample porch")
        page.select_option(".jqa-under", str(job["job"]))
        page.press(".jqa-name", "Enter")
        settle(page, handled)
        assert page.input_value(".jqa-name") == "Sample porch"
        assert len(jobs("Sample porch")) == 1
        # cancelled, the estimate keeps the job it had
        page.press(".jqa-name", "Escape")
        assert page.input_value(JOB) == str(made["id"])

        # a new customer and the customer's first job, in one go
        _pick(page, "#est-customer-select", "__new__")
        page.fill("#est-new-cust-name", "Sample newcomer")
        choose("Sample deck")
        page.press(".jqa-name", "Enter")
        settle(page, handled)
        (deck,) = jobs("Sample deck")
        assert deck["customer_name"] == "Sample newcomer"
        assert page.input_value("#est-customer-select") == str(deck["customer_id"])
        page.fill("#est-lines tr .line-desc", "Prep and paint")
        page.fill("#est-lines tr .line-rate", "50")
        page.evaluate("() => document.getElementById('est-form').requestSubmit()")
        settle(page, handled)
        (est,) = [e for e in estimates() if e["id"] not in before]
        assert est["job_id"] == deck["id"]

        # an invoice's job is under way
        _visit(page, handled, "#/invoices")
        _form(page, handled, f"InvoicesPage.showForm(null, {job['customer']})")
        choose("Sample fence")
        page.press(".jqa-name", "Enter")
        settle(page, handled)
        (fence,) = jobs("Sample fence")
        assert fence["status"] == "in_progress"
        assert page.input_value(JOB) == str(fence["id"])
    finally:
        page.close()


def test_the_job_is_right_under_the_customer(browser, company, job, client):
    page, handled = _open(browser, company)
    # (the start-up notice keeps Tab to itself)
    page.evaluate("() => document.getElementById('splash')?.remove()")
    try:
        for hash_, call, customer in (
            ("#/estimates", "EstimatesPage.showForm()", "#est-customer-select"),
            ("#/invoices", "InvoicesPage.showForm()", "#inv-customer-select"),
            ("#/sales-receipts", "SalesReceiptsPage.showForm()", "#sr-customer-select"),
        ):
            _visit(page, handled, hash_)
            _form(page, handled, call)
            first, second = page.evaluate(
                """(customer) => [customer, '#modal select[name="job_id"]'].map(s => {
                    const r = document.querySelector(s).closest('.form-group').getBoundingClientRect();
                    return [Math.round(r.left), Math.round(r.top), Math.round(r.bottom)]; })""",
                customer,
            )
            assert second[0] == first[0], hash_
            assert 0 <= second[1] - first[2] <= 20, (hash_, first, second)
            # and the next box Tab goes to
            page.locator(f"#modal .form-group:has({customer}) .cbx-input").focus()
            page.keyboard.press("Tab")
            assert page.evaluate(
                "() => !!document.activeElement.closest('.form-group')"
                ".querySelector('select[name=job_id]')"
            ), hash_
    finally:
        page.close()


def test_the_lines_are_a_sheet_that_fills_the_window(browser, company, job, client):
    """Blank rows under the lines that are not lines: a click or Tab starts
    one, one left untouched goes, and none is saved."""
    page, handled = _open(browser, company)
    page.evaluate("() => document.getElementById('splash')?.remove()")

    def count():
        return page.evaluate(
            "() => [document.querySelectorAll('#est-lines > tr').length,"
            " document.querySelectorAll('.line-sheet-blank > tr').length]"
        )

    def fills():
        return page.evaluate(
            """() => { const m = document.getElementById('modal').getBoundingClientRect();
            return [innerWidth - m.width, innerHeight - m.bottom]; }"""
        )

    try:
        page.set_viewport_size({"width": 1700, "height": 1000})
        _visit(page, handled, "#/estimates")
        _form(page, handled, "EstimatesPage.showForm()")
        side, foot = fills()
        assert 0 <= side <= 20 and 0 <= foot <= 20
        real, blank = count()
        assert real == 1 and real + blank >= 10
        _pick(page, "#est-customer-select", job["customer"])

        # a click on any blank row goes to the next line, in that column
        cell = ".line-sheet-blank > tr:nth-child(4) > td:nth-child(2)"
        page.click(cell)
        page.keyboard.type("Prep and paint")
        assert count() == [real, blank]
        page.fill("#est-lines .line-rate", "50")
        page.click(cell)
        settle(page, handled)
        assert count() == [2, blank - 1]
        assert page.evaluate("() => document.activeElement.className").startswith(
            "line-desc"
        )
        # left untouched, it goes
        page.focus("#est-form textarea[name=notes]")
        page.wait_for_function(
            "() => document.querySelectorAll('#est-lines > tr').length === 1"
        )
        assert count() == [1, blank]
        # Tab from the line's last box starts the next one at Item
        page.focus("#est-lines .line-taxable")
        page.keyboard.press("Tab")
        page.wait_for_function(
            "() => document.activeElement.closest('#est-lines > tr:nth-child(2) > td:first-child')"
        )
        # saved with the caret in it, the estimate has the one line
        before = {e["id"] for e in client.get("/api/estimates").json()}
        page.evaluate("() => document.getElementById('est-form').requestSubmit()")
        settle(page, handled)
        (est,) = [
            e for e in client.get("/api/estimates").json() if e["id"] not in before
        ]
        lines = client.get(f"/api/estimates/{est['id']}").json()["lines"]
        assert [x["description"] for x in lines] == ["Prep and paint"]

        # a taller window has more rows
        _visit(page, handled, "#/invoices")
        _form(page, handled, "InvoicesPage.showForm()")
        rows = "() => document.querySelectorAll('.line-sheet-blank > tr').length"
        short = page.evaluate(rows)
        page.set_viewport_size({"width": 1700, "height": 1400})
        page.wait_for_function(f"(n) => ({rows})() > n + 8", arg=short, timeout=5000)
        assert (
            page.evaluate(
                "() => { const b = document.getElementById('modal'); return b.scrollHeight - b.clientHeight; }"
            )
            <= 1
        )
    finally:
        page.close()
