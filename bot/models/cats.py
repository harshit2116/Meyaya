"""Server-local café schedules and immutable catch receipts."""

from sqlalchemy import BigInteger, String, Index
from sqlalchemy.orm import Mapped, mapped_column

from bot.database.base import Base


class Cafe(Base):
    __tablename__ = "cat_cafes"
    guild_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    channel_id: Mapped[int] = mapped_column(BigInteger)
    next_visit: Mapped[int] = mapped_column(BigInteger)
    active_id: Mapped[int | None] = mapped_column(BigInteger)
    species: Mapped[str | None] = mapped_column(String(32))


class Catch(Base):
    __tablename__ = "cat_catches"
    __table_args__ = (Index("ix_cat_album", "guild_id", "user_id", "species"),)
    message_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    guild_id: Mapped[int] = mapped_column(BigInteger)
    user_id: Mapped[int] = mapped_column(BigInteger)
    species: Mapped[str] = mapped_column(String(32))
