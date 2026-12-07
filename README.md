# Runway Financial

## Secure data configuration

User passwords are stored as Werkzeug password hashes and are never stored in
plaintext. Transaction date, description, amount, and category values are
encrypted with Fernet before SQLAlchemy writes them to the database.

Copy `.env.example` to `.env` and replace every placeholder with a unique
random value. `FERNET_KEY` is encryption key material: keep it in a secrets
manager, do not commit it, and keep a protected backup. Losing it makes
encrypted transaction data unrecoverable. `DATABASE_URL` must point to a
database with TLS enabled; PostgreSQL connections automatically request
`sslmode=require`.

After installing dependencies, apply migrations:

```text
flask db upgrade
```

The encryption migration reads existing plaintext transaction values and
encrypts them before removing the plaintext columns. Set `FERNET_KEY` before
running it.

## Live site

**Runway is live at: <https://ADD-LIVE-URL-HERE>**

(Replace this link with the public `https://` address after the first
deployment. Req 23, criterion 1.)

## Deployment (Req 23)

Runway runs on a cloud host with a managed PostgreSQL database. Any host
that runs a Python web service from a GitHub repository works (for example
Render, Railway or Heroku); the team picks one at sprint planning.

1. **Create a managed PostgreSQL database** on the host and copy its
   connection URL. `config.py` adds `sslmode=require`, so the connection
   always uses TLS, and it accepts `postgres://` URLs as well as
   `postgresql://`.
2. **Create a web service** from this GitHub repository.
   - Build command: `pip install -r requirements.txt`
   - Start command: `sh start.sh` (the `Procfile` says the same for hosts
     that read it)
3. **Set the secrets in the host's environment settings**, never in the
   repository:
   - `DATABASE_URL`: the database URL from step 1
   - `SECRET_KEY`: a new random value
     (`python -c "from secrets import token_urlsafe; print(token_urlsafe(32))"`)
   - `FERNET_KEY`: a new Fernet key
     (`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`).
     Keep a protected backup: losing it makes the stored transactions
     unreadable.
4. **Deploy.** `start.sh` runs `flask db upgrade` on every deployment, then
   starts the app with gunicorn on the port the host provides.
5. **Put the public `https://` address** in the "Live site" section above.

Debug mode is always off (`DEBUG = False` in `config.py`), so an error
shows a plain error page, never code or a stack trace. To use the debugger
locally, run `flask --app app run --debug`.

### Checking the live site

- Register a new user, upload a CSV from `Documentation/Test CSV Files`,
  and open Projections to see the forecast (TC-LIVE-1).
- In the host's database console, `SELECT amount FROM transactions LIMIT 1;`
  should show encrypted bytes, not a number (Req 11).
- `git log -p | grep -E "FERNET_KEY=|SECRET_KEY=|DATABASE_URL="` should
  only show the placeholders in `.env.example`.
