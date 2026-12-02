"""add_fk_composite_indexes

Revision ID: 0c5364f70bea
Revises: b2c3d4e5f6a7
Create Date: 2026-12-02 14:32:27.091017

"""
from alembic import op
import sqlalchemy as sa


revision = '0c5364f70bea'
down_revision = 'b2c3d4e5f6a7'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # conversations: user_id + created_at DESC (listar recientes primero)
    op.create_index(
        'ix_conversations_user_created',
        'conversations',
        ['user_id', 'created_at'],
        unique=False,
        postgresql_using='btree',
        postgresql_ops={'created_at': 'DESC'},
    )

    # messages: conversation_id + created_at ASC (historial cronológico)
    op.create_index(
        'ix_messages_conversation_created',
        'messages',
        ['conversation_id', 'created_at'],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index('ix_conversations_user_created', table_name='conversations')
    op.drop_index('ix_messages_conversation_created', table_name='messages')
