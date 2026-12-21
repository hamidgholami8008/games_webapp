import os
from pathlib import Path
from threading import RLock

from alembic import command
from alembic.config import Config
from dotenv import load_dotenv
from sqlalchemy import URL, create_engine, event
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env", encoding="utf-8-sig")
DATABASE = Path(os.getenv("GAMEDECK_DB", ROOT / "data/gamedeck.db")).resolve()
engine = create_engine(
    URL.create("sqlite", database=str(DATABASE)),
    hide_parameters=True,
    connect_args={"check_same_thread": False, "timeout": 15},
)
Session = sessionmaker(engine, expire_on_commit=False)
# Serialize short writes. Reads on other connections continue via WAL.
writer = RLock()


@event.listens_for(engine, "connect")
def configure(connection, _):
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA synchronous=NORMAL")


def migrate():
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    with engine.connect() as conn:
        conn.exec_driver_sql("PRAGMA journal_mode=WAL")
    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
