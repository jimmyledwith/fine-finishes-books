"""a rate and a unit for estimating, apart from the rate billed

Adds items.estimating_rate and items.estimating_unit, both empty on every
item there is: an estimate line goes on using the item's own rate until one
is typed in. downgrade drops the two columns and what was typed in them.

Revision ID: a9d3e7c15f48
Revises: f6d1a9c3b724
Create Date: 2026-12-31
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "a9d3e7c15f48"
down_revision: Union[str, None] = "f6d1a9c3b724"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = (
    ("estimating_rate", sa.Numeric(17, 4)),
    ("estimating_unit", sa.String(8)),
)


def _columns() -> set:
    insp = sa.inspect(op.get_bind())
    if "items" not in insp.get_table_names():
        return set()
    return {c["name"] for c in insp.get_columns("items")}


def upgrade() -> None:
    present = _columns()
    for name, kind in COLUMNS:
        # added in place: the items table is never copied or dropped
        if present and name not in present:
            op.add_column("items", sa.Column(name, kind, nullable=True))


def downgrade() -> None:
    present = _columns()
    names = [name for name, _ in COLUMNS if name in present]
    if names:
        with op.batch_alter_table("items") as batch:
            for name in names:
                batch.drop_column(name)
