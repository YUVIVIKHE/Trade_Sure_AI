from alembic import context

from app import models  # noqa: F401
from app.core.db import Base, engine

def include_object(obj, name, kind, reflected, compare_to):
    return name != "ix_chunks_fts"  # expression index maintained in the migration


with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True,
                      include_object=include_object)
    with context.begin_transaction():
        context.run_migrations()
