"""add_deleted_at_soft_delete

Revision ID: 9db2dc8a43f8
Revises: fd9f3cb29a17
Create Date: 2026-12-02 16:39:19.261146

"""
from alembic import op
import sqlalchemy as sa


revision = '9db2dc8a43f8'
down_revision = 'fd9f3cb29a17'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add deleted_at column for soft delete
    op.add_column('users', sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True))
    
    # Partial index for active (non-deleted) users - faster lookups
    op.create_index(
        'ix_users_active',
        'users',
        ['anonymous_id'],
        unique=False,
        postgresql_where=sa.text('deleted_at IS NULL')
    )
    
    # Partial index for device_id lookups on active users
    op.create_index(
        'ix_users_device_id_active',
        'users',
        ['device_id'],
        unique=False,
        postgresql_where=sa.text('deleted_at IS NULL')
    )


def downgrade() -> None:
    # Drop partial indexes
    op.drop_index('ix_users_device_id_active', table_name='users')
    op.drop_index('ix_users_active', table_name='users')
    
    # Drop column
    op.drop_column('users', 'deleted_at')
