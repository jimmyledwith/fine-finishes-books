"""items under items (Interior:Walls, as QuickBooks Desktop has them)

Adds items.parent_item_id, empty on every item there is, so nothing
changes until an item is put under another. downgrade drops the column:
the items stay, all at the top level.

Revision ID: e2c5a8d1f930
Revises: d7b3f0a9c254
Create Date: 2026-12-22
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "e2c5a8d1f930"
down_revision: Union[str, None] = "d7b3f0a9c254"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

INDEX = "ix_items_parent_item_id"
FK = "fk_items_parent_item_id"


def _columns():
    insp = sa.inspect(op.get_bind())
    if "items" not in insp.get_table_names():
        return None
    return {c["name"] for c in insp.get_columns("items")}


def upgrade() -> None:
    present = _columns()
    if present is None or "parent_item_id" in present:
        return
    if op.get_bind().dialect.name == "sqlite":
        # one column added in place: the items table is never copied or dropped
        op.execute(
            "ALTER TABLE items ADD COLUMN parent_item_id INTEGER REFERENCES items (id)"
        )
    else:
        op.add_column("items", sa.Column("parent_item_id", sa.Integer(), nullable=True))
        op.create_foreign_key(FK, "items", "items", ["parent_item_id"], ["id"])
    op.create_index(INDEX, "items", ["parent_item_id"])


def downgrade() -> None:
    present = _columns()
    if not present or "parent_item_id" not in present:
        return
    op.drop_index(INDEX, table_name="items")
    if op.get_bind().dialect.name != "sqlite":
        op.drop_constraint(FK, "items", type_="foreignkey")
    with op.batch_alter_table("items") as batch:
        batch.drop_column("parent_item_id")
