"""
Description:
Stores application configuration settings and loads
environment variables required by the application.

Responsibilities:
- Load database connection string
- Load secret key
- Configure Flask settings

Dependencies:
- python-dotenv
- os
"""

import os
from dotenv import load_dotenv

load_dotenv()


def normalize_database_url(url):
    """Make a host-provided database URL work with SQLAlchemy over TLS.

    Cloud hosts (Render, Heroku, Railway, ...) often hand out
    "postgres://..." URLs, which SQLAlchemy 2 no longer accepts, so they
    are rewritten to "postgresql://...". PostgreSQL connections always get
    sslmode=require unless the URL already sets an sslmode (Req 11, 23).
    """
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql") and "sslmode=" not in url:
        separator = "&" if "?" in url else "?"
        url += f"{separator}sslmode=require"
    return url


class Config:
    # Added by Copilot on 11/7/26 using HydraFusion  experimental model -- Aidan P.
    # Database config
    # Postgres URL expected, add ssl if needed
    SQLALCHEMY_DATABASE_URI = os.getenv("DATABASE_URL")

    # check DB URL
    if not SQLALCHEMY_DATABASE_URI:
        raise RuntimeError("DATABASE_URL must be configured")
    # ensure SSL for Postgres (and accept postgres:// URLs from hosts)
    SQLALCHEMY_DATABASE_URI = normalize_database_url(SQLALCHEMY_DATABASE_URI)

    # Req 23: debug mode is always off, so an error never shows code or a
    # stack trace on the live site. Run locally with `flask run --debug`
    # if you need the debugger.
    DEBUG = False

    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Secret key config, must be set in env, used for encryption
    SECRET_KEY = os.getenv("SECRET_KEY")
    if not SECRET_KEY:
        raise RuntimeError("SECRET_KEY must be configured")

    SESSION_COOKIE_SECURE = True
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"