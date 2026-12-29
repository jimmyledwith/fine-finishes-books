"""Fine Finishes Books files made on 2.33.2 get what 2.33.6 added

The first Fine Finishes Books build put jobs under jobs (d7b3f0a9c254) and
items under items (e2c5a8d1f930) straight on 2.33.2's f17c4b9e2a60. They now
come after 2.33.6's d94b7c2e1755, so that a SlowBooks Pro 2.33.6 company file
upgrades into this build. A file the first build already brought to
e2c5a8d1f930 has therefore never been through the three 2.33.3 to 2.33.6
steps, and Alembic, which goes by the order they are in now, takes them as
done. This runs each of those whose columns are missing.

On every other file the columns are there, and nothing is changed. Nothing to
undo on the way down: those three steps drop their own columns.

Revision ID: f6d1a9c3b724
Revises: e2c5a8d1f930
Create Date: 2026-12-28
"""

from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa

revision: str = "f6d1a9c3b724"
down_revision: Union[str, None] = "e2c5a8d1f930"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# upstream's step, and a (table, column) that is there once it has run; in order
STEPS = (
    ("b17e28d4c905", "benefit_codes", "w2_box12_employer"),
    ("b83e5d2c1729", "pay_stub_benefits", "employer_box14_label"),
    ("d94b7c2e1755", "api_tokens", "allow_tax_forms"),
)


def _missing(table: str, column: str) -> bool:
    insp = sa.inspect(op.get_bind())
    if table not in insp.get_table_names():
        return False
    return column not in {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    for step, table, column in STEPS:
        if _missing(table, column):
            context.script.get_revision(step).module.upgrade()


def downgrade() -> None:
    pass
