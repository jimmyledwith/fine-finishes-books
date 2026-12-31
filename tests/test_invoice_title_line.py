"""A line of words with no item and no price prints as a title: no
quantity, rate or amount beside it. A free line on an item still prints
them. Every name and amount is made up."""

import re


def _ok(r):
    assert r.status_code in (200, 201), r.text
    return r.json()


def test_a_title_prints_as_words_alone(client, seed_accounts, db_session):
    from app.models.invoices import Invoice
    from app.services.pdf_service import render_invoice_html

    customer = _ok(client.post("/api/customers", json={"name": "Sample customer"}))
    item = _ok(
        client.post("/api/items", json={"name": "Labor", "item_type": "service"})
    )
    inv = _ok(
        client.post(
            "/api/invoices",
            json={
                "customer_id": customer["id"],
                "date": "2026-11-05",
                "lines": [
                    {"description": "LABOR", "quantity": 1, "rate": 0},
                    {
                        "item_id": item["id"],
                        "description": "Paint",
                        "quantity": 2,
                        "rate": 50,
                    },
                    {
                        "item_id": item["id"],
                        "description": "Free visit",
                        "quantity": 1,
                        "rate": 0,
                    },
                ],
            },
        )
    )
    html = render_invoice_html(db_session.get(Invoice, inv["id"]), {})
    body = html[html.index('<table class="line-items">') :]
    rows = [
        [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<td.*?</td>", r, re.S)]
        for r in re.findall(r"<tr.*?</tr>", body, re.S)
    ]
    rows = [r for r in rows if len(r) == 4]
    assert rows[0] == ["LABOR", "", "", ""]
    assert rows[1][0] == "Paint" and rows[1][1:] != ["", "", ""]
    assert rows[2][0] == "Free visit" and rows[2][3] != ""
