FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"

COPY webapp_files/pyproject.toml webapp_files/uv.lock ./
RUN uv sync --locked --no-dev --group prod

COPY webapp_files/ ./

RUN SECRET_KEY=build-placeholder python manage.py collectstatic --noinput

# Log files go here when the deployment's .env sets LOG_HANDLERS=console,file
# and LOG_FILE=/app/logs/app.log (claim I180). Mount it as a volume
# (./logs:/app/logs) so the file survives rebuilds; see .env.example.
RUN mkdir -p /app/logs

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz/', timeout=4)"

# Start-up: migrate the database, start a background loop that sends due
# push reminders every 5 minutes (claim S80, see catalog/push.py), then run
# the web server. The loop lives as long as the container, so deployments
# need no cron job.
CMD ["sh", "-c", "python manage.py migrate --noinput || exit 1; (while true; do sleep 300; python manage.py send_push_reminders --verbosity 0; done) & exec gunicorn --bind 0.0.0.0:8000 --workers 1 --threads 4 biketransit.wsgi"]
