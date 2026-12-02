"""add_message_usage_table

Revision ID: dfcd533906d3
Revises: 9db2dc8a43f8
Create Date: 2026-12-02 17:08:13.724303

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = 'dfcd533906d3'
down_revision = '9db2dc8a43f8'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'message_usage',
        sa.Column('id', UUID(as_uuid=True), primary_key=True, default=sa.text('gen_random_uuid()')),
        sa.Column('user_id', UUID(as_uuid=True), nullable=False),
        sa.Column('conversation_id', UUID(as_uuid=True), nullable=False),
        sa.Column('message_id', UUID(as_uuid=True), nullable=False),
        sa.Column('provider', sa.String(50), nullable=False),
        sa.Column('model', sa.String(100), nullable=False),
        sa.Column('input_tokens', sa.Integer(), nullable=False),
        sa.Column('output_tokens', sa.Integer(), nullable=False),
        sa.Column('cost_usd', sa.Numeric(10, 6), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['conversation_id'], ['conversations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['message_id'], ['messages.id'], ondelete='CASCADE'),
    )
    
    # Índices para queries comunes
    op.create_index('ix_message_usage_user_created', 'message_usage', ['user_id', 'created_at'])
    op.create_index('ix_message_usage_conversation_created', 'message_usage', ['conversation_id', 'created_at'])


def downgrade() -> None:
    op.drop_index('ix_message_usage_conversation_created', table_name='message_usage')
    op.drop_index('ix_message_usage_user_created', table_name='message_usage')
    op.drop_table('message_usage')
