"""add flagged_count to users

Revision ID: a1b2c3d4e5f6
Revises: d3f2c91a11ab
Create Date: 2026-09-07 12:00:00.000000

"""

from alembic import op
import sqlalchemy as sa


revision = 'a1b2c3d4e5f6'
down_revision = 'd3f2c91a11ab'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('flagged_count', sa.Integer(), nullable=False, server_default='0'))
    op.alter_column('users', 'flagged_count', server_default=None)


def downgrade() -> None:
    op.drop_column('users', 'flagged_count')