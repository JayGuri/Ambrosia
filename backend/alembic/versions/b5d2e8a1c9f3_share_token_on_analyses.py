"""share token on analyses

Revision ID: b5d2e8a1c9f3
Revises: a3c1f0d2b7e4
Create Date: 2026-12-22 14:30:00

Additive only: one nullable column with a unique index. Existing analyses stay private.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b5d2e8a1c9f3'
down_revision: Union[str, Sequence[str], None] = 'a3c1f0d2b7e4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('analyses', schema=None) as batch_op:
        batch_op.add_column(sa.Column('share_token', sa.String(length=43), nullable=True))
        batch_op.create_unique_constraint('uq_analyses_share_token', ['share_token'])


def downgrade() -> None:
    with op.batch_alter_table('analyses', schema=None) as batch_op:
        batch_op.drop_constraint('uq_analyses_share_token', type_='unique')
        batch_op.drop_column('share_token')
