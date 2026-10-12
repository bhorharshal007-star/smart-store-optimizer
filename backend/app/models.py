"""Shared inventory mappings; importing them never configures an app or database."""

from sqlalchemy import CheckConstraint, Integer, JSON, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint("quantity >= 0 AND quantity <= 1000000"),
        CheckConstraint("min_threshold >= 0 AND min_threshold <= 1000000"),
        CheckConstraint("price_cents >= 0 AND price_cents <= 1000000000"),
        {"sqlite_autoincrement": True},
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120))
    # Store integer paise (cents) so updates never accumulate binary float errors.
    price_cents: Mapped[int] = mapped_column(Integer)
    quantity: Mapped[int] = mapped_column(Integer)
    min_threshold: Mapped[int] = mapped_column(Integer)


class Activity(Base):
    __tablename__ = "activity"
    __table_args__ = {"sqlite_autoincrement": True}
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # No FK: history must remain readable after its product has been deleted.
    product_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    product_name: Mapped[str] = mapped_column(String(120))
    action: Mapped[str] = mapped_column(String(20))
    details: Mapped[str] = mapped_column(String(1000))
    created_at: Mapped[str] = mapped_column(String(40))
    before: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    after: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[str] = mapped_column(String(200))
