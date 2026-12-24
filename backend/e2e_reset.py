"""Empties the end-to-end test database and queue. Refuses anything else."""
import redis
from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import engine

assert engine.url.database.endswith("_e2e"), "refusing to wipe a non-e2e database"
with engine.begin() as connection:
    connection.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
redis.Redis.from_url(get_settings().redis_url).flushdb()
