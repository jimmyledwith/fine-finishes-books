"""What an invoice and an estimate print (Settings, Invoice Template). Every
name and amount is made up."""

import json
import re
from html import unescape

import pytest

from app.models.estimates import Estimate
from app.models.invoices import Invoice
from app.services import doc_template
from app.services.pdf_service import _render, render_invoice_html
from app.services.settings_service import get_all_settings

URL = "/api/settings/document-template"


def _ok(r):
    assert r.status_code in (200, 201), r.text
    return r.json()


def _save(client, **settings):
    return _ok(client.put("/api/settings", json=settings))


def _preset(client, kind="invoice", name="quickbooks"):
    return _ok(client.get(URL, params={"kind": kind, "preset": name}))


def _heads(html):
    return re.findall(r"<th[^>]*>([^<]*)</th>", html.split('class="line-items')[1])


def _rows(html):
    """Each line row's cells, as text."""
    table = html.split('class="line-items')[1].split('class="doc-end"')[0]
    return [
        [unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in cells]
        for cells in (
            re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
            for row in re.findall(r"<tr[^>]*>(.*?)</tr>", table, re.S)
        )
        if cells
    ]


@pytest.fixture
def invoice(client, seed_accounts):
    customer = _ok(client.post("/api/customers", json={"name": "Sample owner"}))
    job = _ok(
        client.post(
            "/api/jobs", json={"name": "Sample house", "customer_id": customer["id"]}
        )
    )
    item = _ok(
        client.post(
            "/api/items",
            json={"name": "Sample cleaning", "item_type": "service", "rate": 45},
        )
    )
    return _ok(
        client.post(
            "/api/invoices",
            json={
                "customer_id": customer["id"],
                "job_id": job["id"],
                "date": "2026-07-01",
                "terms": "Net 30",
                "po_number": "PO-9",
                "lines": [
                    {"description": "LABOR", "quantity": 1, "rate": 0},
                    {
                        "item_id": item["id"],
                        "description": "Clean up",
                        "quantity": 7,
                        "rate": 45.0112,
                    },
                ],
            },
        )
    )


def _print(client, invoice, **params):
    r = client.get(f"/api/invoices/{invoice['id']}/print-preview", params=params)
    assert r.status_code == 200
    return r.text


def test_with_nothing_set_the_invoice_is_the_standard_one(client, invoice):
    html = _print(client, invoice)
    assert _heads(html) == ["Description", "Qty", "Rate", "Amount"]
    assert _rows(html) == [
        ["LABOR", "", "", ""],
        ["Clean up", "7", "$45.0112", "$315.08"],
    ]
    for words in (">INVOICE", "Due Date:", "Subtotal"):
        assert words in html
    # the job is printed only where it was: an area under a larger job
    assert "Sample house" not in html
    assert "Balance Due" not in html


def test_the_quickbooks_layout_leaves_the_rate_off(client, invoice):
    _save(client, invoice_template=_preset(client)["template"])
    html = _print(client, invoice)
    assert _heads(html) == ["Description", "Quantity", "Amount"]
    assert _rows(html) == [["LABOR", "", ""], ["Clean up", "7", "$315.08"]]
    assert "45.0112" not in html
    for words in ("Project:", "Sample house", "P.O. No.:", "PO-9", "Terms:"):
        assert words in html
    for words in ("Due Date", "Subtotal", "Due Jul"):
        assert words not in html
    # nothing paid yet still shows, as QuickBooks' does
    assert re.search(r"Payments/Credits</td><td class=\"r\">\$0.00", html)
    assert re.search(r"Balance Due</td><td class=\"r grand\">\$315.08", html)
    # the invoice itself keeps its rate
    line = _ok(client.get(f"/api/invoices/{invoice['id']}"))["lines"][1]
    assert float(line["rate"]) == 45.0112


def test_one_copy_can_print_the_rate(client, invoice, monkeypatch):
    _save(client, invoice_template=_preset(client)["template"])
    html = _print(client, invoice, with_rate="true")
    assert _heads(html) == ["Description", "Quantity", "Rate", "Amount"]
    assert "$45.0112" in html
    # the PDF is the same page
    monkeypatch.setattr(
        "app.services.pdf_service.render_pdf", lambda page: page.encode("utf-8")
    )
    url = f"/api/invoices/{invoice['id']}/pdf"
    assert "$45.0112" in client.get(url, params={"with_rate": "true"}).text
    assert "45.0112" not in client.get(url).text
    # and the next one does not
    assert "45.0112" not in _print(client, invoice)


def test_columns_print_in_the_order_given_with_amount_last(client, invoice):
    chosen = {
        "title": "BILL",
        "columns": [
            {"key": "quantity", "title": "How many"},
            {"key": "amount", "title": "Price"},
            {"key": "item"},
            {"key": "description", "title": "Work <done>"},
        ],
    }
    _save(client, invoice_template=json.dumps(chosen))
    html = _print(client, invoice)
    assert _heads(html) == ["How many", "Item", "Work &lt;done&gt;", "Price"]
    assert _rows(html)[1] == ["7", "Sample cleaning", "Clean up", "$315.08"]
    assert ">BILL" in html


def test_a_job_prints_once_and_an_area_by_its_whole_name(client, invoice, db_session):
    area = _ok(
        client.post(
            "/api/jobs",
            json={
                "name": "Porch",
                "customer_id": invoice["customer_id"],
                "parent_job_id": invoice["job_id"],
            },
        )
    )
    row = db_session.get(Invoice, invoice["id"])
    row.job_id = area["id"]
    db_session.commit()
    for template in ("", _preset(client)["template"]):
        _save(client, invoice_template=template)
        assert _print(client, invoice).count("Sample house \u203a Porch") == 1
    _save(client, invoice_template='{"lines":{"area":{"print":false}}}')
    assert "Porch" not in _print(client, invoice)


def test_a_payment_and_tax_still_add_up(client, invoice, db_session):
    _save(client, invoice_template=_preset(client)["template"])
    row = db_session.get(Invoice, invoice["id"])
    settings = dict(get_all_settings(db_session))
    row.amount_paid, row.balance_due = 100, row.total - 100
    html = render_invoice_html(row, settings)
    assert re.search(r"Payments/Credits</td><td class=\"r\">\$100.00", html)
    assert re.search(r"Balance Due</td><td class=\"r grand\">\$215.08", html)
    # a tax row needs the subtotal it is on
    row.tax_amount = 5
    assert "Subtotal" in render_invoice_html(row, settings)
    row.status = "void"
    row.amount_paid = 0
    assert "Balance Due" not in render_invoice_html(row, settings)


def test_a_receipt_keeps_its_own_title_and_paid_row(client, invoice, db_session):
    _save(client, invoice_template=_preset(client)["template"])
    row = db_session.get(Invoice, invoice["id"])
    row.is_sales_receipt = True
    html = render_invoice_html(row, dict(get_all_settings(db_session)))
    assert "SALES RECEIPT" in html and "INVOICE<" not in html
    assert "Balance Due" not in html


@pytest.mark.parametrize("company_type", ["business", "construction"])
@pytest.mark.parametrize("style", ["commercial_bid", "line_markup"])
def test_an_estimate_has_its_own_template(client, seed_accounts, company_type, style):
    customer = _ok(client.post("/api/customers", json={"name": "Sample owner"}))
    _save(client, company_type=company_type, estimate_style=style)
    est = _ok(
        client.post(
            "/api/estimates",
            json={
                "customer_id": customer["id"],
                "date": "2026-07-01",
                "lines": [
                    {"description": "Walls", "quantity": 7, "rate": 2.5, "unit": "SF"},
                    {"description": "Trim", "quantity": 3, "rate": 2},
                ],
            },
        )
    )
    url = f"/api/estimates/{est['id']}/print-preview"
    _save(client, invoice_template=_preset(client)["template"])
    before = client.get(url).text
    assert "Subtotal" in before

    _save(client, estimate_template=_preset(client, "estimate")["template"])
    html = client.get(url).text
    assert _heads(html)[:3] == ["Description", "Quantity", "Amount"]
    assert "2.50" not in html
    assert "Subtotal" not in html
    assert "Bid total" not in html and "$23.50" in html
    # every row is as wide as the headings
    assert {len(r) for r in _rows(html)} <= {3, 2}

    chosen = [{"key": k} for k in ("item", "unit", "description", "rate", "amount")]
    _save(client, estimate_template=json.dumps({"columns": chosen}))
    html = client.get(url).text
    assert _heads(html)[:3] == ["Item", "Unit", "Description"]
    assert "SF" in html


@pytest.mark.parametrize("kind", ["invoice", "estimate"])
def test_a_long_last_line_keeps_its_columns(kind, client, invoice, db_session):
    """Its last part is a row of its own, under the same columns."""
    words = "Trim " * 200
    made = _ok(
        client.post(
            f"/api/{kind}s",
            json={
                "customer_id": invoice["customer_id"],
                "date": "2026-07-01",
                "lines": [{"description": words, "quantity": 3, "rate": 2}],
            },
        )
    )
    model = {"invoice": Invoice, "estimate": Estimate}[kind]
    name = {"invoice": "inv", "estimate": "est"}[kind]
    html = _render(
        f"{kind}_pdf.html",
        {f"{kind}_template": doc_template.preset(kind, "quickbooks")},
        last_line_cut="whole",
        **{name: db_session.get(model, made["id"])},
    )
    rows = _rows(html)
    assert len(rows) == 2 and {len(row) for row in rows} == {3}
    assert rows[0][1:] == ["3", "$6.00"] and rows[1][1:] == ["", ""]


def test_an_estimate_without_the_signature_lines(client, seed_accounts):
    _save(client, company_type="construction")
    off = '{"lines":{"acceptance":{"print":false}}}'
    shown = _ok(client.get(URL, params={"kind": "estimate"}))
    assert "Owner signature" in shown["html"]
    hidden = _ok(client.get(URL, params={"kind": "estimate", "template": off}))
    assert "Owner signature" not in hidden["html"]


def test_only_what_differs_is_stored(client, seed_accounts):
    for kind in ("invoice", "estimate"):
        everything = doc_template.full(kind, "")
        same = {
            "title": everything["title"],
            "columns": [
                {"key": c["key"], "title": c["title"]}
                for c in everything["columns"]
                if c["print"]
            ],
            "lines": {
                row["key"]: {"print": row["print"]}
                | ({} if row["label"] is None else {"label": row["label"]})
                for row in everything["lines"]
            },
        }
        assert doc_template.clean(kind, json.dumps(same)) == ""
        stored = doc_template.preset(kind, "quickbooks")
        assert doc_template.clean(kind, stored) == stored
    # cleared words are the standard ones again
    assert doc_template.clean("invoice", '{"title":"  "}') == ""


@pytest.mark.parametrize(
    "bad, words",
    [
        ("not json", "form this page saves"),
        ("[]", "form this page saves"),
        ('{"colour":1}', "no part called colour"),
        ('{"columns":[{"key":"amount"}]}', "Description always prints"),
        ('{"columns":[{"key":"description"}]}', "Amount always prints"),
        ('{"columns":[{"key":"cost"}]}', "a column there is not"),
        (
            '{"columns":[{"key":"rate"},{"key":"rate"}]}',
            "Rate is in the template twice",
        ),
        ('{"lines":{"cost":{}}}', "a line there is not"),
        ('{"lines":{"terms":{"print":"no"}}}', "Terms is not in the form"),
        (json.dumps({"title": "A" * 41}), "at most 40"),
    ],
)
def test_a_template_that_cannot_print_is_refused(client, invoice, bad, words):
    r = client.put("/api/settings", json={"invoice_template": bad})
    assert r.status_code in (400, 422) and words in r.text
    r = client.get(URL, params={"kind": "invoice", "template": bad})
    assert r.status_code == 422 and words in r.text
    # one stored around the check prints the standard layout
    assert doc_template.for_print("invoice", {"invoice_template": bad})["keys"] == [
        "description",
        "quantity",
        "rate",
        "amount",
    ]


def test_the_sample_follows_the_form_and_saves_nothing(client, seed_accounts):
    got = _ok(
        client.get(
            URL,
            params={
                "kind": "invoice",
                "preset": "quickbooks",
                "footer": "Sample footer words",
                "show_amount_due": "false",
            },
        )
    )
    assert "Sample footer words" in got["html"] and "Sample House" in got["html"]
    assert 'class="amount-due-box"' not in got["html"]
    assert _heads(got["html"]) == ["Description", "Quantity", "Amount"]
    saved = _ok(client.get("/api/settings"))
    assert saved["invoice_template"] == "" and saved["invoice_footer"] == ""
    assert client.get("/api/invoices").json() in ([], {"items": [], "total": 0})
