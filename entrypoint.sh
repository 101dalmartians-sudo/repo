#!/bin/sh
set -e

# Collect static assets, then start the supplied application command.
python manage.py collectstatic --noinput

exec "$@"
