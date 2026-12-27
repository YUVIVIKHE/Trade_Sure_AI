"""Environment preflight must fail before disposable data is changed."""
from types import SimpleNamespace

import pytest

from e2e_reset import validate_targets


@pytest.mark.parametrize("environment,database,redis_db", [
    ("production", "audit_e2e", 5), ("development", "audit_e2e", 5),
    ("testing", "tradesure", 5), ("testing", None, 5),
    ("testing", "audit_e2e", 0), ("testing", "audit_e2e", -1),
])
def test_e2e_reset_refuses_unsafe_targets(environment, database, redis_db):
    with pytest.raises(ValueError):
        validate_targets(environment, database, redis_db)


def test_e2e_reset_accepts_isolated_test_targets():
    validate_targets("testing", "audit_e2e", 5)


def test_missing_redis_does_not_reset_database(monkeypatch):
    import redis

    import e2e_reset
    from app.core import config, db

    def unavailable():
        raise redis.ConnectionError("synthetic missing broker")

    def forbidden_reset():
        pytest.fail("Database must not be modified without a working broker")

    client = SimpleNamespace(connection_pool=SimpleNamespace(connection_kwargs={"db": 5}),
                             ping=unavailable, flushdb=forbidden_reset)
    monkeypatch.setattr(redis.Redis, "from_url", lambda *args, **kw: client)
    monkeypatch.setattr(config, "get_settings", lambda: SimpleNamespace(
        environment="testing", redis_url="redis://127.0.0.1:56379/5"))
    monkeypatch.setattr(db, "engine", SimpleNamespace(
        url=SimpleNamespace(database="audit_e2e"), begin=forbidden_reset))
    with pytest.raises(SystemExit, match="no database was reset"):
        e2e_reset.main()


def test_ocr_configuration_reads_env_file_and_preserves_paths_with_spaces(tmp_path, monkeypatch):
    import pytesseract

    from app.core.config import Settings
    from app.extraction import ocr

    directory = tmp_path / "OCR with spaces"
    executable = directory / "tesseract.exe"
    env_file = tmp_path / "ocr.env"
    env_file.write_text(f'TESSERACT_CMD="{executable.as_posix()}"\n'
                        f'TESSDATA_PREFIX="{directory.as_posix()}"\n'
                        f'TESSDATA_BEST_DIR="{directory.as_posix()}"\n', encoding="utf-8")
    for name in ("TESSERACT_CMD", "TESSDATA_PREFIX", "TESSDATA_BEST_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(pytesseract.pytesseract, "tesseract_cmd", "tesseract")
    monkeypatch.setattr(ocr, "_configured_best_dir", "")
    settings = Settings(_env_file=env_file)
    ocr.configure(settings.tesseract_cmd, settings.tessdata_prefix, settings.tessdata_best_dir)
    assert pytesseract.pytesseract.tesseract_cmd == executable.as_posix()
    assert ocr.os.environ["TESSDATA_PREFIX"] == directory.as_posix()
    assert ocr._configured_best_dir == directory.as_posix()


def test_settings_validation_errors_never_render_credential_inputs(monkeypatch):
    from pydantic import ValidationError

    from app.core.config import Settings, get_settings

    marker = "synthetic-key-must-not-render"
    monkeypatch.setenv("SECRET_KEY", "")
    monkeypatch.setenv("OPENAI_API_KEY", marker)
    get_settings.cache_clear()
    try:
        with pytest.raises(ValidationError) as direct:
            Settings(_env_file=None, secret_key="", openai_api_key=marker)
        assert marker not in str(direct.value)
        assert marker not in repr(direct.value)
        with pytest.raises(RuntimeError) as wrapped:
            get_settings()
        assert "application settings" in str(wrapped.value)
        assert marker not in str(wrapped.value)
    finally:
        get_settings.cache_clear()


def test_json_logging_drops_exception_messages_and_tracebacks():
    import json
    import logging
    import sys

    from app.core.context import JsonFormatter

    marker = "synthetic-exception-secret-must-not-render"
    try:
        raise RuntimeError(marker)
    except RuntimeError:
        record = logging.LogRecord("safe-test", logging.ERROR, __file__, 1, "operation failed", (), sys.exc_info())
    rendered = JsonFormatter().format(record)
    assert marker not in rendered
    assert "exception_type" in json.loads(rendered)
