from datetime import date

from sqlalchemy import CheckConstraint, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class GarminConnectionRow(Base):
    """The one stored Garmin Personal API key. The table holds at most one row, with id 1."""

    __tablename__ = "garmin_connection"
    __table_args__ = (CheckConstraint("id = 1", name="ck_garmin_connection_single_row"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    api_key: Mapped[str] = mapped_column(Text)
    expires_on: Mapped[date]
