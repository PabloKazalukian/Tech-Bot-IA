"""timestamptz_and_utc_day

Revision ID: cca6c1394ba5
Revises: 0c5364f70bea
Create Date: 2026-12-02 15:42:38.534733

"""
from alembic import op
import sqlalchemy as sa


revision = 'cca6c1394ba5'
down_revision = '0c5364f70bea'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Convert created_at columns from TIMESTAMP (naive) to TIMESTAMPTZ
    # Assuming stored naive values are UTC, we cast with AT TIME ZONE 'UTC'
    op.execute("ALTER TABLE users ALTER COLUMN created_at TYPE timestamptz USING created_at AT TIME ZONE 'UTC'")
    op.execute("ALTER TABLE conversations ALTER COLUMN created_at TYPE timestamptz USING created_at AT TIME ZONE 'UTC'")
    op.execute("ALTER TABLE messages ALTER COLUMN created_at TYPE timestamptz USING created_at AT TIME ZONE 'UTC'")

    # 2. Convert usage_reset_date (DATE) to usage_reset_at (TIMESTAMPTZ)
    # This stores the exact UTC moment when the daily counter was last reset
    op.add_column('users', sa.Column('usage_reset_at', sa.DateTime(timezone=True), nullable=True))
    # Migrate: set usage_reset_at to midnight UTC of usage_reset_date
    op.execute("""
        UPDATE users
        SET usage_reset_at = (usage_reset_date AT TIME ZONE 'UTC')
        WHERE usage_reset_at IS NULL
    """)
    op.alter_column('users', 'usage_reset_at', nullable=False)
    op.drop_column('users', 'usage_reset_date')

    # 3. Set new defaults to use timezone-aware now()
    op.alter_column('users', 'created_at', server_default=sa.text("now() AT TIME ZONE 'UTC'"))
    op.alter_column('conversations', 'created_at', server_default=sa.text("now() AT TIME ZONE 'UTC'"))
    op.alter_column('messages', 'created_at', server_default=sa.text("now() AT TIME ZONE 'UTC'"))


def downgrade() -> None:
    # Reverse: add back usage_reset_date as DATE
    op.add_column('users', sa.Column('usage_reset_date', sa.Date(), nullable=True))
    op.execute("UPDATE users SET usage_reset_date = usage_reset_at::date")
    op.alter_column('users', 'usage_reset_date', nullable=False)
    op.drop_column('users', 'usage_reset_at')

    # Revert created_at columns to naive TIMESTAMP
    op.execute("ALTER TABLE users ALTER COLUMN created_at TYPE timestamp USING created_at AT TIME ZONE 'UTC'")
    op.execute("ALTER TABLE conversations ALTER COLUMN created_at TYPE timestamp USING created_at AT TIME ZONE 'UTC'")
    op.execute("ALTER TABLE messages ALTER COLUMN created_at TYPE timestamp USING created_at AT TIME ZONE 'UTC'")

    # Remove server defaults
    op.alter_column('users', 'created_at', server_default=None)
    op.alter_column('conversations', 'created_at', server_default=None)
    op.alter_column('messages', 'created_at', server_default=None)
