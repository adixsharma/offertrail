"""Add scout metadata columns to applications.

Revision ID: b7e2f91a4c3d
Revises: a610c6db07ac
Create Date: 2026-07-20

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b7e2f91a4c3d"
down_revision: Union[str, Sequence[str], None] = "a610c6db07ac"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("applications") as batch:
        batch.add_column(sa.Column("origin", sa.String(length=20), server_default="manual"))
        batch.add_column(sa.Column("fit_score", sa.Float(), nullable=True))
        batch.add_column(sa.Column("fit_tier", sa.String(length=20), nullable=True))
        batch.add_column(sa.Column("source_tag", sa.String(length=100), nullable=True))
        batch.create_index("ix_applications_origin", ["origin"])
        batch.create_index("ix_applications_origin_score", ["origin", "fit_score"])


def downgrade() -> None:
    with op.batch_alter_table("applications") as batch:
        batch.drop_index("ix_applications_origin_score")
        batch.drop_index("ix_applications_origin")
        batch.drop_column("source_tag")
        batch.drop_column("fit_tier")
        batch.drop_column("fit_score")
        batch.drop_column("origin")
