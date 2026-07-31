"""Store each job's own location instead of inheriting the company's.

Company location is whatever the first scouted posting happened to say, so
every role at a company showed the same city even when they were in different
states. Existing rows are backfilled from the company as a best guess.

Revision ID: c3f18a52d9b1
Revises: b7e2f91a4c3d
Create Date: 2026-07-30

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c3f18a52d9b1"
down_revision: Union[str, Sequence[str], None] = "b7e2f91a4c3d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("applications") as batch:
        batch.add_column(sa.Column("location", sa.String(length=200), nullable=True))

    op.execute(
        "UPDATE applications SET location = ("
        "  SELECT companies.location FROM companies"
        "  WHERE companies.id = applications.company_id"
        ") WHERE location IS NULL"
    )


def downgrade() -> None:
    with op.batch_alter_table("applications") as batch:
        batch.drop_column("location")
