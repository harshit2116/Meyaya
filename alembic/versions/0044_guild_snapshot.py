"""Store permanent last-known server snapshots on guild_identities."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0044_guild_snapshot"
down_revision = "0043_widen_duel_rounds"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("guild_identities", sa.Column("member_count", sa.Integer(), nullable=True))
    op.add_column("guild_identities", sa.Column("snapshot", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("guild_identities", "snapshot")
    op.drop_column("guild_identities", "member_count")
