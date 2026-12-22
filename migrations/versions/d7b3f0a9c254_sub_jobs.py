"""jobs under jobs (Customer:Job:Sub-job, as QuickBooks Desktop has them)

Adds jobs.parent_job_id, empty on every job there is, so nothing changes
until a job is put under another. downgrade drops the column: the jobs
stay, all directly under their customer.

Revision ID: d7b3f0a9c254
Revises: f17c4b9e2a60
Create Date: 2026-12-22
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d7b3f0a9c254"
down_revision: Union[str, None] = "f17c4b9e2a60"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

INDEX = "ix_jobs_parent_job_id"
FK = "fk_jobs_parent_job_id"


def _columns():
    insp = sa.inspect(op.get_bind())
    if "jobs" not in insp.get_table_names():
        return None
    return {c["name"] for c in insp.get_columns("jobs")}


def upgrade() -> None:
    present = _columns()
    if present is None or "parent_job_id" in present:
        return
    if op.get_bind().dialect.name == "sqlite":
        # one column added in place: the jobs table is never copied or dropped
        op.execute(
            "ALTER TABLE jobs ADD COLUMN parent_job_id INTEGER REFERENCES jobs (id)"
        )
    else:
        op.add_column("jobs", sa.Column("parent_job_id", sa.Integer(), nullable=True))
        op.create_foreign_key(FK, "jobs", "jobs", ["parent_job_id"], ["id"])
    op.create_index(INDEX, "jobs", ["parent_job_id"])


def downgrade() -> None:
    present = _columns()
    if not present or "parent_job_id" not in present:
        return
    op.drop_index(INDEX, table_name="jobs")
    if op.get_bind().dialect.name != "sqlite":
        op.drop_constraint(FK, "jobs", type_="foreignkey")
    with op.batch_alter_table("jobs") as batch:
        batch.drop_column("parent_job_id")
