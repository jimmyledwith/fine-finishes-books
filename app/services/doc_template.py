"""What an invoice and an estimate print (Settings, Invoice Template).

``invoice_template`` and ``estimate_template`` hold compact JSON of what
differs from the standard layout; empty is the standard. The PDF, Print and
the emailed attachment read it through ``for_print``, and the Settings page
through ``full``, so both have one list of columns and lines. The screen is
not changed by it: a column left off here is still on the form.

Description always prints, and Amount is always the last column, as in
QuickBooks: the package headings and the totals stand under it.
"""

import json
from typing import Optional

# kind -> [(key, name, prints in the standard layout, its heading)]
COLUMNS = {
    "invoice": [
        ("item", "Item", False, "Item"),
        ("description", "Description", True, "Description"),
        ("quantity", "Quantity", True, "Qty"),
        ("rate", "Rate", True, "Rate"),
        ("amount", "Amount", True, "Amount"),
    ],
    "estimate": [
        ("item", "Item", False, "Item"),
        ("description", "Description", True, "Description"),
        ("quantity", "Quantity", True, "Qty"),
        ("unit", "Unit", False, "Unit"),
        ("rate", "Rate", True, "Rate"),
        ("amount", "Amount", True, "Amount"),
    ],
}
# kind -> [(key, name, prints in the standard layout, its label; None where
# the line has no words of its own to change)]
LINES = {
    "invoice": [
        ("due_date", "Due date", True, "Due Date"),
        ("terms", "Terms", True, "Terms"),
        ("po_number", "PO number", True, "PO #"),
        ("job", "Job, on every invoice that has one", False, "Job"),
        ("area", "Area of a larger job, under Bill To", True, "Job"),
        ("subtotal", "Subtotal", True, "Subtotal"),
        ("payments", "Payments and balance, even with none paid", False, "Paid"),
    ],
    "estimate": [
        ("expiration", "Valid until", True, "Valid Until"),
        ("job", "Job", True, "Project"),
        ("subtotal", "Subtotal", True, "Subtotal"),
        ("acceptance", "Acceptance and signature lines", True, None),
    ],
}
TITLES = {"invoice": "INVOICE", "estimate": "ESTIMATE"}
WIDTHS = {"item": 130, "quantity": 60, "unit": 50, "rate": 80, "amount": 80}
MAX_WORDS = 40

# The layout of a QuickBooks service invoice: what was done, how much of it
# and what it comes to, with no rate
QUICKBOOKS = {
    "invoice": {
        "columns": [
            {"key": "description"},
            {"key": "quantity", "title": "Quantity"},
            {"key": "amount"},
        ],
        "lines": {
            "due_date": {"print": False},
            "po_number": {"label": "P.O. No."},
            "job": {"print": True, "label": "Project"},
            "subtotal": {"print": False},
            "payments": {"print": True, "label": "Payments/Credits"},
        },
    },
    "estimate": {
        "columns": [
            {"key": "description"},
            {"key": "quantity", "title": "Quantity"},
            {"key": "amount"},
        ],
        "lines": {
            "subtotal": {"print": False},
        },
    },
}


class TemplateError(ValueError):
    """A template that cannot be used, said for the person who typed it."""


def _words(value, name: str) -> str:
    if not isinstance(value, str):
        raise TemplateError(f"{name}: the words to print must be text.")
    text = " ".join(value.split())
    if len(text) > MAX_WORDS:
        raise TemplateError(f"{name}: at most {MAX_WORDS} characters.")
    return text


def _loaded(value) -> dict:
    if isinstance(value, str):
        if not value.strip():
            return {}
        try:
            value = json.loads(value)
        except ValueError:
            value = None
    if value is None or not isinstance(value, dict):
        raise TemplateError("The template is not in the form this page saves.")
    unknown = set(value) - {"title", "columns", "lines"}
    if unknown:
        raise TemplateError(f"The template has no part called {sorted(unknown)[0]}.")
    return value


def full(kind: str, value) -> dict:
    """The template with every column and line named: the ones that print in
    their order, then the ones left off. Raises TemplateError."""
    given = _loaded(value)
    known = {key: (name, on, title) for key, name, on, title in COLUMNS[kind]}
    listed = given.get("columns")
    if listed is None:
        listed = [{"key": k} for k, (_, on, _t) in known.items() if on]
    if not isinstance(listed, list):
        raise TemplateError("The columns are not in the form this page saves.")
    columns, seen = [], set()
    for one in listed:
        if (
            not isinstance(one, dict)
            or one.get("key") not in known
            or set(one) - {"key", "title"}
        ):
            raise TemplateError("The template names a column there is not.")
        key = one["key"]
        if key in seen:
            raise TemplateError(f"{known[key][0]} is in the template twice.")
        seen.add(key)
        name, _, title = known[key]
        columns.append(
            {
                "key": key,
                "name": name,
                "print": True,
                "title": _words(one.get("title") or "", name) or title,
            }
        )
    for key in ("description", "amount"):
        if key not in seen:
            raise TemplateError(f"{known[key][0]} always prints.")
    # Amount is the last column wherever it was put
    columns.sort(key=lambda c: c["key"] == "amount")
    amount = columns.pop()
    columns += [
        {"key": k, "name": name, "print": False, "title": title}
        for k, (name, _, title) in known.items()
        if k not in seen
    ]
    columns.append(amount)
    for c in columns:
        c["fixed"] = c["key"] in ("description", "amount")

    said = given.get("lines") or {}
    if not isinstance(said, dict) or set(said) - {row[0] for row in LINES[kind]}:
        raise TemplateError("The template names a line there is not.")
    lines = []
    for key, name, on, label in LINES[kind]:
        one = said.get(key) or {}
        if (
            not isinstance(one, dict)
            or set(one) - {"print", "label"}
            or not isinstance(one.get("print", on), bool)
        ):
            raise TemplateError(f"{name} is not in the form this page saves.")
        lines.append(
            {
                "key": key,
                "name": name,
                "print": one.get("print", on),
                "label": (
                    None
                    if label is None
                    else _words(one.get("label") or "", name) or label
                ),
            }
        )
    return {
        "title": _words(given.get("title") or "", "Title") or TITLES[kind],
        "columns": columns,
        "lines": lines,
    }


def clean(kind: str, value) -> str:
    """The setting as stored: only what differs from the standard layout,
    empty when nothing does. Raises TemplateError."""
    now, standard = full(kind, value), full(kind, {})
    out: dict = {}
    if now["title"] != standard["title"]:
        out["title"] = now["title"]
    titles = {c["key"]: c["title"] for c in standard["columns"]}
    printed = [
        {"key": c["key"]}
        | ({"title": c["title"]} if c["title"] != titles[c["key"]] else {})
        for c in now["columns"]
        if c["print"]
    ]
    if printed != [{"key": c["key"]} for c in standard["columns"] if c["print"]]:
        out["columns"] = printed
    lines = {}
    for mine, plain in zip(now["lines"], standard["lines"]):
        differs = {k: mine[k] for k in ("print", "label") if mine[k] != plain[k]}
        if differs:
            lines[mine["key"]] = differs
    if lines:
        out["lines"] = lines
    return json.dumps(out, separators=(",", ":"), sort_keys=True) if out else ""


def preset(kind: str, name: str) -> str:
    """A ready-made layout's setting: "standard", or "quickbooks"."""
    return clean(kind, QUICKBOOKS[kind] if name == "quickbooks" else {})


def for_print(kind: str, company_settings: Optional[dict]) -> dict:
    """What the printed document reads: ``columns`` that print, each with its
    ``title`` and ``width``, ``on`` and ``label`` by line, and ``title``. A
    stored value that cannot be read prints the standard layout. With
    ``print_with_rate`` set for one printing, Rate prints before Amount."""
    settings = company_settings or {}
    try:
        whole = full(kind, settings.get(f"{kind}_template") or "")
    except TemplateError:
        whole = full(kind, {})
    columns = [dict(c) for c in whole["columns"] if c["print"]]
    if settings.get("print_with_rate") and all(c["key"] != "rate" for c in columns):
        rate = next(c for c in whole["columns"] if c["key"] == "rate")
        columns.insert(len(columns) - 1, dict(rate))
    for c in columns:
        c["width"] = WIDTHS.get(c["key"])
    return {
        "title": whole["title"],
        "columns": columns,
        "keys": [c["key"] for c in columns],
        "on": {row["key"]: row["print"] for row in whole["lines"]},
        "label": {row["key"]: row["label"] for row in whole["lines"]},
        "standard": {
            "title": whole["title"] == TITLES[kind],
            **{
                row["key"]: row["label"] == plain[3]
                for row, plain in zip(whole["lines"], LINES[kind])
            },
        },
    }
