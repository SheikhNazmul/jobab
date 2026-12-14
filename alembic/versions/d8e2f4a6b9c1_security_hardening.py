"""login lockout, TOTP 2FA, two-factor challenges

Revision ID: d8e2f4a6b9c1
Revises: c7d9e1f3a5b7

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'd8e2f4a6b9c1'
down_revision: str | Sequence[str] | None = 'c7d9e1f3a5b7'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('users', sa.Column(
        'failed_login_count', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('users', sa.Column(
        'locked_until', sa.DateTime(timezone=True), nullable=True))
    op.add_column('users', sa.Column(
        'totp_enabled', sa.Boolean(), nullable=False, server_default='false'))
    op.add_column('users', sa.Column(
        'totp_secret_encrypted', sa.String(length=255), nullable=False, server_default=''))
    op.add_column('users', sa.Column(
        'totp_pending_encrypted', sa.String(length=255), nullable=False, server_default=''))
    op.add_column('users', sa.Column(
        'totp_recovery_hashes', sa.Text(), nullable=False, server_default='[]'))
    op.add_column('users', sa.Column(
        'totp_last_counter', sa.BigInteger(), nullable=False, server_default='-1'))
    op.create_table(
        'two_factor_challenges',
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('shop_id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True),
                  server_default=sa.text('now()'), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('token_hash'),
    )
    op.create_index(
        'ix_two_factor_challenges_user_id', 'two_factor_challenges', ['user_id'])


def downgrade() -> None:
    op.drop_index('ix_two_factor_challenges_user_id', table_name='two_factor_challenges')
    op.drop_table('two_factor_challenges')
    for column in ('totp_last_counter', 'totp_recovery_hashes',
                   'totp_pending_encrypted', 'totp_secret_encrypted',
                   'totp_enabled', 'locked_until', 'failed_login_count'):
        op.drop_column('users', column)
