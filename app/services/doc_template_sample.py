"""The sample invoice and estimate the Settings page shows beside the
template choices. Made-up names and amounts, drawn by the same renderer as a
real document, and never saved."""

from datetime import date, timedelta
from decimal import Decimal

from app.models.contacts import Customer
from app.models.estimates import Estimate, EstimateLine, EstimateStatus
from app.models.invoices import Invoice, InvoiceLine
from app.models.items import Item
from app.services.pdf_service import _render, render_invoice_html

# (item, description, quantity, unit, rate); no item and no rate is a title
_LINES = [
    (None, "LABOR", 1, None, 0),
    ("Painting", "Prep and paint the trim", 24, "HR", 45),
    ("Cleaning", "Clean up the work area", 6, "HR", 45),
    (None, "MATERIALS", 1, None, 0),
    ("Paint", "Trim enamel, white", 3, "EA", 62),
]
_PAPER = (
    "<style>html{background:#fff}"
    "body{margin:0;padding:0.6in 0.75in;box-sizing:border-box}</style></head>"
)


def _lines(line_class, titles: bool):
    out = []
    for n, (item, words, quantity, unit, rate) in enumerate(_LINES):
        if item is None and not titles:
            continue
        line = line_class(
            description=words,
            quantity=Decimal(quantity),
            rate=Decimal(rate),
            amount=Decimal(quantity * rate),
            is_taxable=False,
            line_order=n,
        )
        if item:
            line.item_id = n
            line.item = Item(name=item)
        if hasattr(line_class, "unit"):
            line.unit = unit
        out.append(line)
    return out


def sample_html(kind: str, company_settings: dict) -> str:
    """The sample as a page, with the sheet's margins as the screen's."""
    today = date.today()
    total = Decimal(sum(quantity * rate for _, _, quantity, _, rate in _LINES))
    shared = {
        "customer": Customer(name="Sample Customer"),
        "date": today,
        "bill_address1": "100 Sample Street",
        "bill_city": "Anytown",
        "bill_state": "TX",
        "bill_zip": "75000",
        "subtotal": total,
        "tax_rate": Decimal(0),
        "tax_amount": Decimal(0),
        "total": total,
    }
    if kind == "invoice":
        doc = Invoice(
            invoice_number="1001",
            due_date=today + timedelta(days=30),
            terms="Net 30",
            po_number="PO-500",
            amount_paid=Decimal(0),
            balance_due=total,
            status="sent",
            is_sales_receipt=False,
            retainage_held=Decimal(0),
            retainage_released=Decimal(0),
            notes=company_settings.get("invoice_notes") or None,
            lines=_lines(InvoiceLine, titles=True),
            **shared,
        )
        page = render_invoice_html(
            doc,
            company_settings,
            job_names={"job_name": "Sample House", "job_path": ""},
        )
    else:
        doc = Estimate(
            estimate_number="1001",
            expiration_date=today + timedelta(days=30),
            status=EstimateStatus.PENDING,
            show_markup_rows=True,
            lines=_lines(EstimateLine, titles=False),
            **shared,
        )
        page = _render("estimate_pdf.html", company_settings, est=doc)
    return page.replace("</head>", _PAPER, 1)
