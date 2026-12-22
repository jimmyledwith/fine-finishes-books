"""Items under items: Interior, and under it Walls and Trim, as QuickBooks
Desktop's subitems. An item is of the type of the one it is under, as there,
and keeps its own price and accounts; the item above only groups it in the lists, the pickers and the reports.
"""

from decimal import Decimal
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.items import MAX_ITEM_DEPTH, Item
from app.services.terminology import said


def name_key(name) -> str:
    """An item name as names are compared: trimmed, runs of spaces as one,
    capitals ignored ("design  hour" is "Design Hour")."""
    return " ".join(str(name or "").split()).casefold()


def _children(db: Session) -> dict[int, list[int]]:
    kids: dict[int, list[int]] = {}
    for item_id, parent_id in db.query(Item.id, Item.parent_item_id).filter(
        Item.parent_item_id.isnot(None)
    ):
        kids.setdefault(parent_id, []).append(item_id)
    return kids


def with_sub_items(db: Session, item_id: int) -> list[int]:
    """The item and every item under it."""
    kids = _children(db)
    out, todo = [], [item_id]
    while todo:
        one = todo.pop(0)
        if one not in out:
            out.append(one)
            todo.extend(kids.get(one, []))
    return out


def check_parent_item(db: Session, parent_item_id: Optional[int], item=None) -> None:
    """An item goes under another item, never itself or one below it, and
    no deeper than MAX_ITEM_DEPTH."""
    if parent_item_id is None:
        return
    parent = db.get(Item, parent_item_id)
    if parent is None:
        raise HTTPException(
            status_code=404, detail="The item to put it under was not found"
        )
    height = 1
    if item is not None and item.id is not None:
        below = with_sub_items(db, item.id)
        if parent_item_id in below:
            raise HTTPException(
                status_code=400,
                detail=said("{} can't go under itself or an item below it.", item.name),
            )
        height = max(db.get(Item, i).depth for i in below) - item.depth + 1
    if parent.depth + height > MAX_ITEM_DEPTH:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Items go {MAX_ITEM_DEPTH} levels deep; this would make "
                f"{parent.depth + height}."
            ),
        )


def check_type(db: Session, item_type, parent_item_id, item=None) -> None:
    """An item and the one it is under are of one type."""
    if parent_item_id is not None:
        parent = db.get(Item, parent_item_id)
        if parent.item_type != item_type:
            raise HTTPException(
                status_code=400,
                detail=said(
                    "{} is a {} item, so what goes under it is too.",
                    parent.name,
                    parent.item_type.value,
                ),
            )
    if item is not None and item.item_type != item_type and item.sub_items:
        raise HTTPException(
            status_code=400,
            detail=said(
                "{} has items under it, which are of its type. Move them out "
                "first to change it.",
                item.name,
            ),
        )


def follow_active(db: Session, item: Item) -> None:
    """An item made inactive takes the items under it along; one made active
    brings back the items above it, so no active item is out of sight."""
    if item.is_active:
        for above in item.lineage[:-1]:
            above.is_active = True
        return
    below = [i for i in with_sub_items(db, item.id) if i != item.id]
    for sub in db.query(Item).filter(Item.id.in_(below)):
        sub.is_active = False


# --- QuickBooks' "Interior:Walls" --------------------------------------------


def item_levels(path: str) -> list[str]:
    """ "A:B:C" as its levels. Past MAX_ITEM_DEPTH the rest stays in the
    last name, a " - " for each colon."""
    parts = [p.strip() for p in (path or "").split(":") if p.strip()]
    if len(parts) > MAX_ITEM_DEPTH:
        head, tail = parts[: MAX_ITEM_DEPTH - 1], parts[MAX_ITEM_DEPTH - 1 :]
        parts = head + [" - ".join(tail)]
    return parts


def _under(db: Session, parent_id: Optional[int], name: str) -> Optional[Item]:
    """The item of this name under this parent: as spelled, then in any
    case; an active one before an inactive one."""
    q = db.query(Item).filter(
        Item.parent_item_id.is_(None)
        if parent_id is None
        else Item.parent_item_id == parent_id
    )
    rows = q.order_by(Item.is_active.desc(), Item.id).all()
    exact = next((i for i in rows if i.name == name), None)
    key = name_key(name)
    return exact or next((i for i in rows if name_key(i.name) == key), None)


def find_item_at(db: Session, name: str) -> Optional[Item]:
    """The item a file's full name is: a top-level item of the whole name,
    else each level of "Interior:Walls" in turn."""
    raw = (name or "").strip()
    if not raw:
        return None
    flat = _under(db, None, raw)
    levels = item_levels(raw)
    if flat or len(levels) < 2:
        return flat
    item = None
    for level in levels:
        item = _under(db, item.id if item else None, level)
        if item is None:
            return None
    return item


def find_item(db: Session, name: str) -> Optional[Item]:
    """The item a file's line names: by its full name (find_item_at), else,
    for a name with no levels, the one item anywhere called that (none when
    two are)."""
    found = find_item_at(db, name)
    raw = (name or "").strip()
    if found or not raw or ":" in raw:
        return found
    hits = db.query(Item).filter(Item.name == raw).all()
    return hits[0] if len(hits) == 1 else None


def make_parents(db: Session, path: str, item_type) -> tuple[Optional[Item], str, list]:
    """For a file's new item "Interior:Walls": the item it goes under, each
    level found or made (as `item_type`), its own name, and those made."""
    levels = item_levels(path) or [path.strip()]
    parent, made = None, []
    for level in levels[:-1]:
        found = _under(db, parent.id if parent else None, level)
        if found is None:
            found = Item(
                name=level[:200],
                item_type=item_type,
                parent_item_id=parent.id if parent else None,
            )
            db.add(found)
            db.flush()
            made.append(found)
        parent = found
    return parent, levels[-1][:200], made


# --- the reports -------------------------------------------------------------


def report_outline(db: Session, rows: list[dict], average: str) -> list[dict]:
    """Sales or Purchases by Item's rows as an outline: each item after the
    one it is under with its `depth`, an item with nothing of its own added
    where one under it has some, and after an item's last sub-item a "Total"
    row (`is_total`) of the item and all under it. `average` is the key of
    the rows' average price or cost. Empty when no row is under another, and
    the plain list reads as before."""
    items = {i.id: i for i in db.query(Item).all()}
    have = {r["item_id"]: r for r in rows if r["item_id"] in items}
    if not any(items[i].parent_item_id for i in have):
        return []
    needed = {up.id for i in have for up in items[i].lineage}
    sales = any("cogs" in r for r in rows)
    kids: dict = {}
    for i in needed:
        kids.setdefault(items[i].parent_item_id, []).append(items[i])
    for group in kids.values():
        group.sort(key=lambda i: i.sort_key)

    def row_for(item):
        row = have.get(item.id) or {
            "item_id": item.id,
            "item_type": item.item_type.value,
            "quantity": 0.0,
            "amount": 0.0,
            average: None,
            "line_count": 0,
            **(
                {"cogs": None, "gross_margin": None, "margin_pct": None}
                if sales
                else {}
            ),
        }
        return dict(row, item_name=item.name, depth=item.depth, is_total=False)

    summed = ("quantity", "amount") + (("cogs", "gross_margin") if sales else ())

    def branch(item):
        """The item's rows and every row under it."""
        own = row_for(item)
        below = [branch(k) for k in kids.get(item.id, [])]
        out, parts = [own], [own]
        for shown, leaves in below:
            out += shown
            parts += leaves
        if below:
            total = {}
            for key in summed:
                values = [Decimal(str(p[key])) for p in parts if p.get(key) is not None]
                total[key] = float(sum(values, Decimal("0"))) if values else None
            margin = total.get("gross_margin")
            # a margin percent only where every sale in it has a cost
            whole = all(p.get("cogs") is not None or not p["amount"] for p in parts)
            out.append(
                dict(
                    own,
                    **total,
                    **{average: None},
                    **(
                        {
                            "margin_pct": (
                                margin / total["amount"] * 100
                                if margin is not None and whole and total["amount"]
                                else None
                            )
                        }
                        if sales
                        else {}
                    ),
                    item_name=f"Total {item.name}",
                    is_total=True,
                )
            )
        return out, parts

    out = []
    for top in kids.get(None, []):
        out += branch(top)[0]
    # what no item sold stays last
    out += [dict(r, depth=1, is_total=False) for r in rows if r["item_id"] not in items]
    return out
