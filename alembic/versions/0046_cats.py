"""Add Purradox schedules and collections."""

from alembic import op
import sqlalchemy as sa

revision = "0046_cats"
down_revision = "0045_chat_delivery_ids"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cat_cafes",
        sa.Column("guild_id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("channel_id", sa.BigInteger(), nullable=False),
        sa.Column("next_visit", sa.BigInteger(), nullable=False),
        sa.Column("active_id", sa.BigInteger()),
        sa.Column("species", sa.String(32)),
    )
    op.create_table(
        "cat_catches",
        sa.Column("message_id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("guild_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("species", sa.String(32), nullable=False),
    )
    op.create_index("ix_cat_album", "cat_catches", ["guild_id", "user_id", "species"])


def downgrade() -> None:
    op.drop_table("cat_catches")
    op.drop_table("cat_cafes")
