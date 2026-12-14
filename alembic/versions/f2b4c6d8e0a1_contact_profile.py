"""cached Messenger/IG contact profile (name picture)

Revision ID: f2b4c6d8e0a1
Revises: e9a1c3f5b7d2

Existing contacts keep empty profile fields; the next inbound message
backfills name/picture from Graph with the stored Page token.
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'f2b4c6d8e0a1'
down_revision: str | Sequence[str] | None = 'e9a1c3f5b7d2'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('contacts', sa.Column(
        'profile_pic', sa.Text(), nullable=False, server_default=''))
    op.add_column('contacts', sa.Column(
        'profile_fetched_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('contacts', 'profile_fetched_at')
    op.drop_column('contacts', 'profile_pic')
