"""Associate batched source messages with their shared Discord reply."""
from alembic import op
import sqlalchemy as sa

revision = "0045_chat_delivery_ids"
down_revision = "0044_guild_snapshot"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("request_logs", sa.Column("turn_id", sa.BigInteger(), nullable=True))
    op.add_column("request_logs", sa.Column("outgoing_id", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("request_logs", "outgoing_id")
    op.drop_column("request_logs", "turn_id")
