import pytest

from app.core.config import (
    AppEnv,
    ConfigurationError,
    LogFormat,
    Settings,
    load_settings,
    normalise_database_url,
)
from tests.conftest import make_settings

PASSWORD = "S3cr3t-Pa55word"
MYSQL_URL = f"mysql://cda:{PASSWORD}@db.internal:3306/competitions"


def test_defaults(clean_env):
    settings = Settings(_env_file=None)
    assert settings.app_name == "Competition Discovery Agent"
    assert settings.app_env is AppEnv.DEVELOPMENT
    assert settings.log_level == "INFO"
    assert settings.log_format is LogFormat.JSON
    assert settings.api_port == 8000
    assert settings.database_url is None
    assert settings.database_configured is False
    assert settings.anthropic_api_key is None
    assert settings.crawl_request_timeout == 20.0
    assert settings.crawl_max_concurrency == 4
    assert settings.crawl_respect_robots_txt is True


def test_reads_environment_variables(clean_env):
    clean_env.setenv("APP_NAME", "CDA Test")
    clean_env.setenv("APP_ENV", "staging")
    clean_env.setenv("LOG_LEVEL", "debug")
    clean_env.setenv("API_HOST", "127.0.0.1")
    clean_env.setenv("API_PORT", "9001")
    clean_env.setenv("DATABASE_URL", MYSQL_URL)
    clean_env.setenv("ANTHROPIC_API_KEY", "sk-ant-test-key-123456")
    clean_env.setenv("CLAUDE_MODEL", "some-model")
    clean_env.setenv("CRAWL_REQUEST_TIMEOUT", "7.5")
    clean_env.setenv("CRAWL_MAX_CONCURRENCY", "2")
    clean_env.setenv("CRAWL_USER_AGENT", "TestBot/1.0")

    s = Settings(_env_file=None)
    assert s.app_name == "CDA Test"
    assert s.app_env is AppEnv.STAGING
    assert s.log_level == "DEBUG"
    assert (s.api_host, s.api_port) == ("127.0.0.1", 9001)
    assert s.anthropic_api_key.get_secret_value() == "sk-ant-test-key-123456"
    assert s.claude_model == "some-model"
    assert s.crawl_request_timeout == 7.5
    assert s.crawl_max_concurrency == 2
    assert s.crawl_user_agent == "TestBot/1.0"


def test_railway_port_takes_precedence(clean_env):
    clean_env.setenv("API_PORT", "9001")
    clean_env.setenv("PORT", "7777")
    assert Settings(_env_file=None).api_port == 7777


def test_reads_dotenv_file(clean_env, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("APP_NAME=From Dotenv\nCRAWL_MAX_CONCURRENCY=3\n")
    s = Settings(_env_file=env_file)
    assert s.app_name == "From Dotenv"
    assert s.crawl_max_concurrency == 3


def test_mysql_url_normalised_to_pymysql_with_utf8mb4():
    url = normalise_database_url(MYSQL_URL)
    assert url.drivername == "mysql+pymysql"
    assert url.query["charset"] == "utf8mb4"
    assert url.host == "db.internal"
    assert url.database == "competitions"


def test_explicit_charset_preserved():
    url = normalise_database_url("mysql+pymysql://u:p@h/db?charset=utf8mb4&ssl_disabled=true")
    assert url.query["ssl_disabled"] == "true"


@pytest.mark.parametrize(
    "bad_url",
    [
        "postgresql://u:p@h/db",
        "sqlite:///local.db",
        "not a url",
        "mysql://u:p@/db",  # no host
        "mysql://u:p@host",  # no database
    ],
)
def test_invalid_database_url_rejected(bad_url):
    with pytest.raises(ValueError):
        normalise_database_url(bad_url)


def test_blank_database_url_treated_as_unset(clean_env):
    clean_env.setenv("DATABASE_URL", "   ")
    assert Settings(_env_file=None).database_url is None


def test_invalid_config_error_does_not_leak_secrets(clean_env):
    clean_env.setenv("DATABASE_URL", f"postgresql://u:{PASSWORD}@h/db")
    with pytest.raises(ConfigurationError) as excinfo:
        load_settings(_env_file=None)
    message = str(excinfo.value)
    assert "DATABASE_URL" in message
    assert PASSWORD not in message
    assert excinfo.value.__cause__ is None  # pydantic error (with input) not chained


def test_production_requires_database_url(clean_env):
    clean_env.setenv("APP_ENV", "production")
    clean_env.setenv("CRAWL_USER_AGENT", "CDA/1.0 (+https://example.org/bot)")
    with pytest.raises(ConfigurationError, match="DATABASE_URL is required"):
        load_settings(_env_file=None)


def test_production_requires_identifying_user_agent(clean_env):
    clean_env.setenv("APP_ENV", "production")
    clean_env.setenv("DATABASE_URL", MYSQL_URL)
    with pytest.raises(ConfigurationError, match="CRAWL_USER_AGENT"):
        load_settings(_env_file=None)


def test_valid_production_config(clean_env):
    clean_env.setenv("APP_ENV", "production")
    clean_env.setenv("DATABASE_URL", MYSQL_URL)
    clean_env.setenv("CRAWL_USER_AGENT", "CDA/1.0 (+https://example.org/bot)")
    s = load_settings(_env_file=None)
    assert s.is_production
    assert s.anthropic_api_key is None  # not required until the AI phase


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("LOG_LEVEL", "verbose"),
        ("API_PORT", "0"),
        ("CRAWL_MAX_CONCURRENCY", "0"),
        ("CRAWL_REQUEST_TIMEOUT", "-1"),
        ("APP_ENV", "qa"),
        ("CRAWL_USER_AGENT", "  "),
    ],
)
def test_invalid_values_rejected(clean_env, name, value):
    clean_env.setenv(name, value)
    # API_PORT is reported under its first alias, PORT.
    with pytest.raises(ConfigurationError, match=name.removeprefix("API_")):
        load_settings(_env_file=None)


def test_secrets_hidden_from_repr_and_safe_url():
    s = make_settings(database_url=MYSQL_URL, anthropic_api_key="sk-ant-abcdefghijkl")
    assert PASSWORD not in repr(s)
    assert "sk-ant-abcdefghijkl" not in repr(s)
    assert PASSWORD not in s.safe_database_url()
    assert "***" in s.safe_database_url()
    assert set(s.secret_values()) == {PASSWORD, "sk-ant-abcdefghijkl"}


def test_sqlalchemy_url_requires_configuration():
    with pytest.raises(ConfigurationError):
        make_settings().sqlalchemy_url()
