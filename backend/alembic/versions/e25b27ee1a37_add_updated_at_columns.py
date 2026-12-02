"""add_updated_at_columns

Revision ID: e25b27ee1a37
Revises: cca6c1394ba5
Create Date: 2026-12-02 16:05:40.982271

"""
from alembic import op
import sqlalchemy as sa


revision = 'e25b27ee1a37'
down_revision = 'cca6c1394ba5'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Create trigger function for auto-updating updated_at
    op.execute("""
        CREATE OR REPLACE FUNCTION update_updated_at_column()
        RETURNS TRIGGER AS $$
        BEGIN
            NEW.updated_at = NOW() AT TIME ZONE 'UTC';
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """)

    # Add updated_at to users
    op.add_column('users', sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")))
    op.execute("""
        CREATE TRIGGER update_users_updated_at
        BEFORE UPDATE ON users
        FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
    """)

    # Add updated_at to conversations
    op.add_column('conversations', sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")))
    op.execute("""
        CREATE TRIGGER update_conversations_updated_at
        BEFORE UPDATE ON conversations
        FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
    """)

    # Add updated_at to messages
    op.add_column('messages', sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")))
    op.execute("""
        CREATE TRIGGER update_messages_updated_at
        BEFORE UPDATE ON messages
        FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
    """)


def downgrade() -> None:
    # Drop triggers
    op.execute("DROP TRIGGER IF EXISTS update_users_updated_at ON users;")
    op.execute("DROP TRIGGER IF EXISTS update_conversations_updated_at ON conversations;")
    op.execute("DROP TRIGGER IF EXISTS update_messages_updated_at ON messages;")

    # Drop columns
    op.drop_column('users', 'updated_at')
    op.drop_column('conversations', 'updated_at')
    op.drop_column('messages', 'updated_at')

    # Drop function
    op.execute("DROP FUNCTION IF EXISTS update_updated_at_column();")
