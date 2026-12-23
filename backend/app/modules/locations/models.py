from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, CreatedAt, UUIDPrimaryKey


class Location(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "locations"

    state: Mapped[str] = mapped_column(String(60))
    lga: Mapped[str] = mapped_column(String(80))
    city: Mapped[str] = mapped_column(String(80))
    neighbourhood: Mapped[str | None] = mapped_column(String(100))
    # Case-folded "state|lga|city|neighbourhood"; stops spelling-case duplicates.
    key: Mapped[str] = mapped_column(String(330), unique=True)
