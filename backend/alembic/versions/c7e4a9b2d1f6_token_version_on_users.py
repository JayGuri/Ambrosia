"""token version on users

Revision ID: c7e4a9b2d1f6
Revises: b5d2e8a1c9f3
Create Date: 2026-12-22 15:30:00

Additive only: one defaulted integer. Existing sessions carry no version and read as 0, so nobody is signed out.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c7e4a9b2d1f6'
down_revision: Union[str, Sequence[str], None] = 'b5d2e8a1c9f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('token_version', sa.Integer(), server_default='0', nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('token_version')
