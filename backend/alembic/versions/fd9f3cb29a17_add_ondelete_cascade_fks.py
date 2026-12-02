"""add_ondelete_cascade_fks

Revision ID: fd9f3cb29a17
Revises: e25b27ee1a37
Create Date: 2026-12-02 16:29:53.585388

"""
from alembic import op
import sqlalchemy as sa


revision = 'fd9f3cb29a17'
down_revision = 'e25b27ee1a37'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Drop existing FKs and recreate with ON DELETE CASCADE
    
    # conversations.user_id -> users.id
    op.drop_constraint('conversations_user_id_fkey', 'conversations', type_='foreignkey')
    op.create_foreign_key(
        'conversations_user_id_fkey',
        'conversations', 'users',
        ['user_id'], ['id'],
        ondelete='CASCADE'
    )
    
    # messages.conversation_id -> conversations.id
    op.drop_constraint('messages_conversation_id_fkey', 'messages', type_='foreignkey')
    op.create_foreign_key(
        'messages_conversation_id_fkey',
        'messages', 'conversations',
        ['conversation_id'], ['id'],
        ondelete='CASCADE'
    )


def downgrade() -> None:
    # Drop FKs with CASCADE and recreate without
    
    # conversations.user_id -> users.id
    op.drop_constraint('conversations_user_id_fkey', 'conversations', type_='foreignkey')
    op.create_foreign_key(
        'conversations_user_id_fkey',
        'conversations', 'users',
        ['user_id'], ['id']
    )
    
    # messages.conversation_id -> conversations.id
    op.drop_constraint('messages_conversation_id_fkey', 'messages', type_='foreignkey')
    op.create_foreign_key(
        'messages_conversation_id_fkey',
        'messages', 'conversations',
        ['conversation_id'], ['id']
    )
