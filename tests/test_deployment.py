"""
Tests for Req 23 - App Deployment.

The live site itself is checked by hand (TC-LIVE-1); these cover the
settings in the repository that the deployment depends on.
"""
import os

from config import Config, normalize_database_url

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def test_debug_mode_is_off(app):
    assert Config.DEBUG is False
    assert app.debug is False


def test_host_postgres_url_is_accepted_and_uses_tls():
    url = normalize_database_url("postgres://u:p@db.example.com:5432/runway")
    assert url == "postgresql://u:p@db.example.com:5432/runway?sslmode=require"


def test_tls_is_added_after_existing_query_string():
    url = normalize_database_url("postgresql://u:p@host/db?connect_timeout=5")
    assert url.endswith("?connect_timeout=5&sslmode=require")


def test_existing_sslmode_is_kept():
    url = normalize_database_url("postgresql://u:p@host/db?sslmode=verify-full")
    assert url == "postgresql://u:p@host/db?sslmode=verify-full"


def test_non_postgres_urls_are_unchanged():
    assert normalize_database_url("sqlite:///:memory:") == "sqlite:///:memory:"


def test_secret_files_are_ignored_by_git():
    with open(os.path.join(ROOT, ".gitignore")) as f:
        lines = [line.strip() for line in f]
    assert ".env" in lines
    assert ".env.*" in lines


def test_env_example_has_only_placeholders():
    with open(os.path.join(ROOT, ".env.example")) as f:
        values = dict(
            line.strip().split("=", 1)
            for line in f
            if "=" in line and not line.lstrip().startswith("#")
        )
    assert values["SECRET_KEY"].startswith("replace-with")
    assert values["FERNET_KEY"].startswith("replace-with")
    assert "username:password" in values["DATABASE_URL"]


def test_deploy_script_runs_migrations_then_gunicorn():
    with open(os.path.join(ROOT, "start.sh")) as f:
        script = f.read()
    assert script.index("flask --app app db upgrade") < script.index(
        "exec gunicorn app:app"
    )
