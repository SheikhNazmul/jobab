"""owner approval for new signups

Revision ID: e9a1c3f5b7d2
Revises: d8e2f4a6b9c1

Existing users default to approved; only signups after this deploy
start pending and wait for the platform owner.
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'e9a1c3f5b7d2'
down_revision: str | Sequence[str] | None = 'd8e2f4a6b9c1'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('users', sa.Column(
        'approval_status', sa.String(length=20), nullable=False,
        server_default='approved'))
    op.add_column('users', sa.Column(
        'approval_decided_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('users', sa.Column(
        'approval_decided_by_id', sa.Uuid(), nullable=True))
    op.create_foreign_key(
        'fk_users_approval_decided_by_id_users', 'users', 'users',
        ['approval_decided_by_id'], ['id'], ondelete='SET NULL')
    op.create_index('ix_users_approval_status', 'users', ['approval_status'])


def downgrade() -> None:
    op.drop_index('ix_users_approval_status', table_name='users')
    op.drop_constraint(
        'fk_users_approval_decided_by_id_users', 'users', type_='foreignkey')
    for column in ('approval_decided_by_id', 'approval_decided_at',
                   'approval_status'):
        op.drop_column('users', column)
