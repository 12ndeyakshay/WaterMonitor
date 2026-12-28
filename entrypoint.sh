#!/bin/sh
# Runs each time the "web" container starts, before the website itself.

# Stop at the first command that fails.
set -e

echo "Updating the database tables..."
python manage.py migrate --noinput

if [ "$LOAD_DEMO_DATA" = "True" ]; then
    echo "Checking the demo data..."
    # Only fills an empty database, so a restart never adds it twice.
    python manage.py load_demo_data --days 7 --minutes 15 --if-empty
fi

echo "Starting the website..."
# Hand over to the command from the Dockerfile (gunicorn).
exec "$@"
