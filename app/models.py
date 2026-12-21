from sqlalchemy import JSON, CheckConstraint, ForeignKey, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Account(Base):
    __tablename__ = "account"
    __table_args__ = (CheckConstraint("id = 1", name="single_account"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str]
    password_hash: Mapped[str]


class LoginSession(Base):
    __tablename__ = "login_sessions"
    digest: Mapped[str] = mapped_column(primary_key=True)
    expires_at: Mapped[int] = mapped_column(index=True)


class Game(Base):
    __tablename__ = "games"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str]
    data: Mapped[dict] = mapped_column(JSON)
    watchlisted: Mapped[bool] = mapped_column(default=False)


class Record(Base):
    __tablename__ = "records"
    __table_args__ = (UniqueConstraint("source", "external_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str]
    external_id: Mapped[str]
    kind: Mapped[str]
    game_id: Mapped[int | None] = mapped_column(ForeignKey("games.id"), index=True)
    data: Mapped[dict] = mapped_column(JSON)


class Correction(Base):
    __tablename__ = "corrections"
    source: Mapped[str] = mapped_column(primary_key=True)
    external_id: Mapped[str] = mapped_column(primary_key=True)
    game_id: Mapped[int | None] = mapped_column(ForeignKey("games.id"), index=True)


class Article(Base):
    __tablename__ = "articles"
    __table_args__ = (UniqueConstraint("source", "external_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str]
    external_id: Mapped[str]
    title: Mapped[str]
    url: Mapped[str] = mapped_column(unique=True)
    published: Mapped[str] = mapped_column(index=True)
    cluster: Mapped[int] = mapped_column(index=True)
    data: Mapped[dict] = mapped_column(JSON)


class Source(Base):
    __tablename__ = "sources"
    slug: Mapped[str] = mapped_column(primary_key=True)
    enabled: Mapped[bool] = mapped_column(default=True)
    interval: Mapped[int]
    last_success: Mapped[int | None]
    last_attempt: Mapped[int | None]
    error: Mapped[str | None]
    count: Mapped[int] = mapped_column(default=0)
    state: Mapped[dict] = mapped_column(JSON, default=dict)


class Preferences(Base):
    __tablename__ = "preferences"
    id: Mapped[int] = mapped_column(primary_key=True)
    prioritize_watchlist: Mapped[bool] = mapped_column(default=True)
    pc_only: Mapped[bool] = mapped_column(default=False)
