from alembic import context
from backend.app.db import make_engine
from backend.app.settings import Settings

engine = make_engine(Settings.from_env())
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=None)
    with context.begin_transaction():
        context.run_migrations()
