"""Fine Finishes Books' front page and short menu (js/home.js), in a real
browser. They are off in the source and switched on by fine_finishes/brand.py,
so the page is served here with the switch brand.py adds. Every name and
amount is made up. Skipped where playwright or its Chromium is not installed."""

from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.splash import NO_SPLASH  # noqa: E402
from tests.test_browser_grid import _first_page, _open_at  # noqa: E402
from tests.test_browser_line_controls_r29 import MODAL_SHOWN  # noqa: E402
from tests.test_theme_contrast import (  # noqa: E402,F401  (the fixtures)
    ORIGIN,
    SERVED,
    _served_by,
    browser_fixture,
    company_fixture,
    new_page,
    settle,
)

ROOT = Path(__file__).resolve().parents[1]
OFF, ON = '<html lang="en">', '<html lang="en" data-entry-home>'
SHOWN = "() => [...document.querySelectorAll('#sidebar .nav-link')].filter(a => a.offsetParent).map(a => a.dataset.page)"


@pytest.fixture(name="home")
def home_fixture(browser, company):
    pages = []

    def go(page_hash="#/", width=1280, height=900):
        handled = []
        page = new_page(
            browser, viewport={"width": width, "height": height}, bypass_csp=True
        )
        pages.append(page)
        page.errors = []
        page.on("pageerror", lambda e: page.errors.append(str(e)))
        page.route("**/*", _served_by(company, handled, SERVED))
        html = company.get("/").text
        assert OFF in html
        page.route(
            f"{ORIGIN}/",
            lambda r: r.fulfill(
                body=html.replace(OFF, ON), headers={"content-type": "text/html"}
            ),
        )
        page.goto(f"{ORIGIN}/{page_hash}")
        page.wait_for_function("window.App && document.readyState === 'complete'")
        page.evaluate(NO_SPLASH)
        _first_page(page)
        settle(page, handled)
        page.handled = handled
        return page

    yield go
    for page in pages:
        page.close()


def test_the_build_switches_it_on_and_the_source_leaves_it_off(browser, company):
    assert ON in (ROOT / "fine_finishes/brand.py").read_text(encoding="utf-8")
    page, _ = _open_at(browser, company, "#/")
    try:
        assert page.locator(".home").count() == 0
        assert page.locator("[data-widget]").count() > 0
        assert page.locator("#menu-more").count() == 0
    finally:
        page.close()


@pytest.mark.parametrize(
    "step,title",
    [
        ("estimate", "Estimate"),
        ("invoice", "Invoice"),
        ("payment", "Payment"),
        ("bill", "Bill"),
        ("paybill", "Pay"),
        ("expense", "Expense"),
        ("charge", "Charge"),
    ],
)
def test_each_button_opens_its_form(home, step, title):
    page = home()
    page.click(f'[data-step="{step}"] .home-step__go')
    page.wait_for_function(MODAL_SHOWN)
    assert title in page.inner_text("#modal-title")
    assert page.locator("#modal-body form, #modal-body .empty-state").count() >= 1
    assert page.errors == []


def test_every_link_goes_to_a_page(home):
    page = home()
    hrefs = page.evaluate(
        "() => [...document.querySelectorAll('.home a, .page-header a')].map(a => a.getAttribute('href'))"
    )
    assert "#/deposits" in hrefs and "#/snapshot" in hrefs
    for href in sorted(set(hrefs)):
        assert page.evaluate("(h) => !!App.matchRoute(h.slice(1)).route", href), href


def test_new_ones_start_from_the_front_page(home):
    page = home()
    for name in ("job", "customer", "vendor", "item"):
        page.click(f'.home-item__add[aria-label="New {name}"]')
        page.wait_for_function(MODAL_SHOWN)
        page.evaluate("() => { App.modalDirty = false; closeModal(); }")
    assert page.errors == []


def test_the_old_front_page_is_the_snapshot(home):
    page = home("#/snapshot")
    assert page.locator("[data-widget]").count() > 0
    assert "Snapshot" in page.inner_text("#page-content h2")


def test_the_menu_is_short_and_opens_in_full(home):
    page = home()
    short = page.evaluate(SHOWN)
    assert short[0] == "dashboard" and len(short) == 15
    assert {"invoices", "payments", "deposits", "bills", "settings"} <= set(short)
    assert not {"hr-union", "payroll", "fixed-assets", "snapshot"} & set(short)
    page.click("#menu-more")
    full = page.evaluate(SHOWN)
    assert {"hr-union", "payroll", "fixed-assets", "snapshot"} <= set(full)
    assert page.evaluate("localStorage.getItem(HomePage.MENU_KEY)") == "1"
    page.click("#menu-more")
    assert page.evaluate(SHOWN) == short


def _receive(page, customer_id, amount):
    page.evaluate("(id) => PaymentsPage.showForm(null, id)", customer_id)
    page.wait_for_function(MODAL_SHOWN)
    settle(page, page.handled)
    page.fill("#modal-body [name=amount]", str(amount))
    page.locator("#modal-body [name=amount]").blur()
    page.check("#keep-credit")
    page.click("#modal-body button:has-text('Save Payment')")
    page.wait_for_selector(".toast:has-text('Payment recorded')")
    settle(page, page.handled)


def test_a_payment_leads_to_the_deposit(home, company):
    """The offer is made exactly when the payment is on the Make Deposits
    list. The company's books hold an older deposit that names no payments,
    which takes a small payment off that list."""
    page = home()
    customer = company.post("/api/customers", json={"name": "Zz Deposit Test"}).json()
    offered = []
    for amount in (25, 90000):
        before = {
            p["transaction_id"] for p in company.get("/api/deposits/pending").json()
        }
        _receive(page, customer["id"], amount)
        now = company.get("/api/deposits/pending").json()
        added = {p["transaction_id"] for p in now} - before
        button = page.locator(".toast button:has-text('Make deposit')")
        assert button.count() == (1 if added else 0)
        assert f"{len(now)} waiting" in page.inner_text('[data-step="deposit"]')
        offered.append(bool(added))
    assert offered[-1]
    button.click()
    page.wait_for_function("() => location.hash === '#/deposits'")
    # straight to the bank: nothing to offer
    assert not page.evaluate(
        "HomePage.offerDeposit({ id: 1, deposit_to_account_id: 3 })"
    )
    assert page.errors == []


@pytest.mark.parametrize("width", [360, 768, 1024, 1366, 1920])
def test_nothing_runs_off_the_page(home, width):
    page = home(width=width)
    assert (
        page.evaluate(
            "() => [...document.querySelectorAll('.home *')].filter(e => e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).display !== 'inline').length"
        )
        == 0
    )
    box = page.evaluate(
        "() => { const c = document.querySelector('#page-content'); return c.scrollWidth - c.clientWidth; }"
    )
    assert box <= 0
