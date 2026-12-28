# Builds one image that contains Python, the libraries and the WaterMonitor code.
FROM python:3.12-slim

# Show log messages at once, and do not write .pyc files.
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# Libraries first: Docker reuses this step until requirements.txt changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt "gunicorn>=23,<27" "psycopg[binary]>=3.2,<4"

COPY . .

# Collect CSS and JavaScript. This key is used for this one step only.
RUN SECRET_KEY=only-for-this-build-step python manage.py collectstatic --noinput

# Run as an ordinary user instead of root.
RUN useradd --create-home app
USER app

ENTRYPOINT ["sh", "entrypoint.sh"]
CMD ["gunicorn", "config.wsgi", "--bind", "0.0.0.0:8000", "--workers", "2", "--worker-tmp-dir", "/dev/shm", "--access-logfile", "-"]
