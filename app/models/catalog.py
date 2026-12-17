"""Administrable lists that feed the forms."""

from __future__ import annotations

from sqlalchemy import Boolean, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin


class CatalogItem(IdMixin, TimestampMixin, Base):
    __tablename__ = "catalog_item"

    catalog: Mapped[str] = mapped_column(String(40), nullable=False)
    code: Mapped[str] = mapped_column(String(60), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    extra: Mapped[str | None] = mapped_column(Text)
    # Airports only: "controlled" or "uncontrolled". Empty means the room has not said.
    control: Mapped[str | None] = mapped_column(String(20))
    # Airports only: longest runway in metres. Empty means it was not recorded.
    runway_length_m: Mapped[int | None] = mapped_column(Integer)
    is_system: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    __table_args__ = (
        UniqueConstraint("catalog", "code", name="uq_catalog_item_catalog_code"),
        Index("ix_catalog_item_catalog_sort", "catalog", "sort_order"),
    )
