"""refund counter on users

Revision ID: a3c1f0d2b7e4
Revises: 76522728d9dc
Create Date: 2026-12-22 13:40:00

Additive only: two nullable/defaulted columns. Kept on the user row so deleting analyses cannot reset it.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a3c1f0d2b7e4'
down_revision: Union[str, Sequence[str], None] = '76522728d9dc'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('refund_day', sa.Date(), nullable=True))
        batch_op.add_column(sa.Column('refund_count', sa.Integer(), server_default='0', nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('refund_count')
        batch_op.drop_column('refund_day')
