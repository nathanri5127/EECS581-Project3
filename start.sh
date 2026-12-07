#!/bin/sh
# Req 23 - App Deployment: how the cloud host starts Runway.
#
# 1. Apply database migrations, so every deployment runs on the current
#    schema (including the encrypted transaction columns from Req 11).
# 2. Start gunicorn, a production web server. Flask's built-in server is
#    for development only. Most hosts tell the app which port to use in
#    $PORT; 8000 is the fallback.
#
# DATABASE_URL, SECRET_KEY and FERNET_KEY must be set in the host's
# environment settings, never in the repository.
set -e

flask --app app db upgrade

exec gunicorn app:app \
    --bind "0.0.0.0:${PORT:-8000}" \
    --workers "${WEB_CONCURRENCY:-2}" \
    --timeout 120
