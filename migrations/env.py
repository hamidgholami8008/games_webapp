from alembic import context

from app.db import DATABASE, engine
from app.models import Base


def mapped_name(name, type_, parent_names):
    # FTS5 manages its own shadow tables. They have no ORM mappings.
    return type_ != "table" or not name.startswith("game_search")


DATABASE.parent.mkdir(exist_ok=True, parents=True)
with engine.connect() as connection:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        render_as_batch=True,
        include_name=mapped_name,
    )
    with context.begin_transaction():
        context.run_migrations()
