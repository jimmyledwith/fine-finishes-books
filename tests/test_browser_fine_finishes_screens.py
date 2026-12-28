"""Fine Finishes Books' own changes to three screens, in a real browser: the
Items list's search, Type filter and sorting, a Job on each line of a bill,
and the bank register's side panel with the filter bar pinned under the list.
Every name and amount is made up. Skipped where playwright or its Chromium is
not installed."""

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.test_browser_grid import _open_at  # noqa: E402
from tests.test_browser_line_controls_r29 import MODAL_SHOWN  # noqa: E402
from tests.test_browser_register_date import (  # noqa: E402
    GONE_FROM_REVIEW,
    _Ledger,
    _ledger_page,
    _statement_line,
)
from tests.test_theme_contrast import (  # noqa: E402,F401  (the fixtures)
    browser_fixture,
    company_fixture,
    settle,
)


def _made(client, path, **body):
    r = client.post(path, json=body)
    assert r.status_code in (200, 201), r.text
    return r.json()


# ---- Items ----

NAMES = "() => [...document.querySelectorAll('#items-table tbody tr td:first-child')].map(td => td.innerText.trim())"


def _items(page):
    return [n.split("\n")[-1].lstrip("▾▸ ") for n in page.evaluate(NAMES)]


def test_items_are_searched_narrowed_and_sorted(browser, company):
    walls = _made(company, "/api/items", name="Zz Walls", item_type="service", rate=30)[
        "id"
    ]
    _made(
        company,
        "/api/items",
        name="Zz Eggshell",
        item_type="service",
        parent_item_id=walls,
        description="Two coats, zebrawood sheen",
        rate=20,
    )
    _made(company, "/api/items", name="Zz Primer", item_type="material", rate=10)
    page, handled = _open_at(browser, company, "#/items", width=1440)
    try:
        page.wait_for_selector("#items-table")
        # by description, any capitals; a nested item is named with its parent
        page.fill("#items-search", "ZEBRAWOOD")
        assert _items(page) == ["Zz Walls › Zz Eggshell"]
        # by type, alone and with the search
        page.fill("#items-search", "zz")
        assert len(_items(page)) == 3
        page.select_option("#items-type-filter", "material")
        assert _items(page) == ["Zz Primer"]
        page.select_option("#items-type-filter", "")
        # by a heading, and the other way on a second click
        page.click("#items-table th:has-text('Rate') .th-sort")
        up = _items(page)
        assert up == ["Zz Primer", "Zz Walls › Zz Eggshell", "Zz Walls"]
        page.click("#items-table th:has-text('Rate') .th-sort")
        assert _items(page) == up[::-1]
    finally:
        page.close()


# ---- a bill's lines ----


def test_each_bill_line_has_its_own_job_and_keeps_it(browser, company):
    customer = _made(company, "/api/customers", name="Sample Client")["id"]
    house = _made(company, "/api/jobs", customer_id=customer, name="100 Sample St")
    room = _made(
        company,
        "/api/jobs",
        customer_id=customer,
        name="Sample Room",
        parent_job_id=house["id"],
    )
    gone = _made(company, "/api/jobs", customer_id=customer, name="Sample Closed")
    vendor = _made(company, "/api/vendors", name="Sample Sub")["id"]
    account = next(
        a["id"]
        for a in company.get("/api/accounts").json()
        if a["account_type"] == "expense"
    )
    bill = _made(
        company,
        "/api/bills",
        vendor_id=vendor,
        bill_number="SAMPLE-1",
        date="2026-03-02",
        lines=[
            {"account_id": account, "quantity": 1, "rate": 10, "job_id": room["id"]},
            {"account_id": account, "quantity": 1, "rate": 20, "job_id": gone["id"]},
            {"account_id": account, "quantity": 1, "rate": 30},
        ],
    )
    r = company.put(f"/api/jobs/{gone['id']}", json={"is_active": False})
    assert r.status_code == 200, r.text

    page, handled = _open_at(browser, company, "#/bills", width=1600, height=900)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        page.evaluate(f"async () => {{ await BillsPage.showForm({bill['id']}); }}")
        page.wait_for_function(MODAL_SHOWN)
        page.wait_for_selector("#bill-lines .cbx--line-job")
        settle(page, handled)
        rows = page.evaluate(
            """() => [...document.querySelectorAll('#bill-lines tr')].map(r => {
                const s = r.querySelector('.line-job');
                return { value: s.value, text: s.selectedOptions[0].textContent,
                         width: r.querySelector('.cbx--line-job').getBoundingClientRect().width,
                         offered: [...s.options].map(o => o.value) }; })"""
        )
        assert [r["value"] for r in rows[:3]] == [str(room["id"]), str(gone["id"]), ""]
        assert rows[0]["text"] == "Sample Client: 100 Sample St › Sample Room"
        assert "Sample Closed" in rows[1]["text"]  # inactive: kept, by its name
        assert rows[2]["text"] == "Same as bill"
        assert str(gone["id"]) not in rows[0]["offered"] + rows[2]["offered"]
        assert min(r["width"] for r in rows) >= 219.5, rows
        # typed into, as every picker: the third line gets the house itself
        box = page.locator("#bill-lines tr").nth(2).locator(".cbx--line-job input")
        box.click()
        box.fill("100 sample")
        page.locator(".cbx-opt", has_text="100 Sample St").first.click()
        page.click("#bill-form button[type='submit']")
        page.wait_for_function(
            "() => document.getElementById('modal-overlay').classList.contains('hidden')"
        )
        assert errors == []
    finally:
        page.close()
    saved = company.get(f"/api/bills/{bill['id']}").json()
    assert [line["job_id"] for line in saved["lines"]] == [
        room["id"],
        gone["id"],
        house["id"],
    ]


def test_a_memorized_bill_has_no_job_column(browser, company):
    page, handled = _open_at(browser, company, "#/memorized", width=1440)
    try:
        page.evaluate("async () => { await BillsPage.loadLineJobs(null); }")
        page.evaluate("async () => { await MemorizedPage.showBillForm(); }")
        page.wait_for_function(MODAL_SHOWN)
        page.wait_for_selector("#bill-lines tr")
        counts = page.evaluate(
            """() => { const t = document.querySelector('#bill-lines').closest('table');
                return [t.tHead.rows[0].cells.length, t.querySelector('#bill-lines tr').cells.length,
                        t.querySelectorAll('.line-job').length]; }"""
        )
        # one more cell than headings: the line's own buttons
        assert counts[2] == 0 and counts[1] - counts[0] in (0, 1), counts
    finally:
        page.close()


# ---- the bank register ----

PLACES = """() => {
    const at = sel => { const r = document.querySelector(sel).getBoundingClientRect();
        return { left: r.left, right: r.right, top: r.top, bottom: r.bottom }; };
    return { box: at('#content'), main: at('.reg-main'), side: at('#reg-side'),
             bar: at('#reg-filters'), scrolled: document.getElementById('content').scrollTop };
}"""


def test_the_side_panel_and_the_pinned_filter_bar(browser):
    page = _ledger_page(browser, _Ledger(), "#/banking/1")
    try:
        for top in (0, 900):
            page.evaluate(
                "(t) => { document.getElementById('content').scrollTop = t; }", top
            )
            p = page.evaluate(PLACES)
            assert p["scrolled"] == top
            assert p["side"]["left"] >= p["main"]["right"], p
            assert p["box"]["top"] <= p["side"]["top"] < p["box"]["top"] + 40, p
            assert p["box"]["bottom"] - 40 < p["bar"]["bottom"] <= p["box"]["bottom"], p
        # folded away, and still so when the register is opened again
        page.click("#reg-side-toggle")
        assert not page.is_visible("#reg-side >> text=+ Entry")
        page.reload()
        page.wait_for_selector("#reg-side-toggle")
        assert page.get_attribute("#reg-side-toggle", "aria-expanded") == "false"
        page.click("#reg-side-toggle")
        assert page.is_visible("#reg-side >> text=+ Entry")
        # a narrow window: the panel above the list
        page.set_viewport_size({"width": 900, "height": 800})
        p = page.evaluate(PLACES)
        assert p["side"]["bottom"] <= p["main"]["top"], p
    finally:
        page.close()


def test_a_line_added_from_to_review_leaves_the_page_drawn(browser):
    """One line's Add redraws the page around the To review list; the list is
    inside the register's column now, and the whole page went blank."""
    ledger = _Ledger()
    ledger.review = [
        _statement_line(70, "2026-09-01"),
        _statement_line(71, "2026-09-02"),
    ]
    page = _ledger_page(browser, ledger, "#/banking/1", feed=True)
    try:
        page.wait_for_selector("text=Statement line 70")
        page.locator('button[onclick^="BankingPage.addLine(70,"]').click()
        page.wait_for_function(GONE_FROM_REVIEW, arg=70)
        page.wait_for_function(
            "() => document.getElementById('reg-review-count')?.textContent === '1'"
        )
        assert page.evaluate(
            "() => ['reg-layout', 'reg-review', 'reg-side', 'reg-filters', 'reg-quick-entry']"
            ".map(id => document.querySelectorAll('#' + id).length)"
        ) == [1, 1, 1, 1, 1]
        assert page.is_visible("text=Statement line 71")
    finally:
        page.close()
