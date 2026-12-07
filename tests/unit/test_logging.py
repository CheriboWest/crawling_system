import json
import logging

from app.core.logging import JsonFormatter, RedactingFilter, TextFormatter, redact


def _record(msg: str, *args: object, **extra: object) -> logging.LogRecord:
    record = logging.LogRecord("test", logging.INFO, __file__, 1, msg, args or None, None)
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_redacts_url_credentials():
    text = redact("connect mysql+pymysql://cda:hunter22@db:3306/x failed")
    assert "hunter22" not in text
    assert "mysql+pymysql://cda:***@db:3306/x" in text


def test_redacts_known_secrets_and_api_keys():
    text = redact("key=sk-ant-api03-abcdefghijk pw=topsecret", ["topsecret"])
    assert "topsecret" not in text
    assert "sk-ant-api03-abcdefghijk" not in text


def test_filter_redacts_message_args_and_extras():
    record = _record("db %s", "mysql://u:pw1234@h/d", detail="password topsecret")
    RedactingFilter(["topsecret"]).filter(record)
    assert "pw1234" not in record.getMessage()
    assert record.detail == "password ***"


def test_filter_redacts_exception_text():
    try:
        raise RuntimeError("cannot connect to mysql://u:pw1234@h/d")
    except RuntimeError:
        import sys

        record = logging.LogRecord("t", logging.ERROR, __file__, 1, "boom", None, sys.exc_info())
    RedactingFilter().filter(record)
    assert "pw1234" not in record.exc_text
    assert "RuntimeError" in record.exc_text


def test_json_formatter_includes_structured_extras():
    record = _record("crawl finished", event="crawl.finished", source_id=7)
    payload = json.loads(JsonFormatter().format(record))
    assert payload["message"] == "crawl finished"
    assert payload["level"] == "INFO"
    assert payload["event"] == "crawl.finished"
    assert payload["source_id"] == 7
    assert "timestamp" in payload


def test_text_formatter_appends_extras():
    line = TextFormatter().format(_record("hello", event="x.y"))
    assert "hello" in line and "event=x.y" in line


def test_configure_logging_is_idempotent():
    from app.core.logging import configure_logging
    from tests.conftest import make_settings

    root = logging.getLogger()
    before = len(root.handlers)
    configure_logging(make_settings())
    configure_logging(make_settings())
    ours = [h for h in root.handlers if getattr(h, "_competition_discovery_handler", False)]
    assert len(ours) == 1
    assert len(root.handlers) <= before + 1
