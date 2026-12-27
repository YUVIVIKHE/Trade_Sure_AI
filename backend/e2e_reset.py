"""Empties the end-to-end test database and queue. Refuses anything else."""
def validate_targets(environment: str, database: str | None, redis_db: int) -> None:
    if environment != "testing" or not database or not database.endswith("_e2e"):
        raise ValueError("E2E reset requires ENVIRONMENT=testing and a dedicated *_e2e database")
    if redis_db <= 0:
        raise ValueError("E2E reset requires a dedicated Redis database greater than 0")


def main() -> None:
    import redis
    from sqlalchemy import text

    from app.core.config import get_settings
    from app.core.db import engine

    settings = get_settings()
    client = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
    validate_targets(settings.environment, engine.url.database,
                     int(client.connection_pool.connection_kwargs.get("db", 0)))
    try:
        client.ping()
    except redis.RedisError:
        raise SystemExit("E2E startup blocked: real Redis is unavailable; no database was reset")
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    client.flushdb()


if __name__ == "__main__":
    main()
