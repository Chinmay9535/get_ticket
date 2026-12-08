FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends \
    apache2-utils ca-certificates chromium fonts-liberation nginx novnc procps supervisor websockify x11-utils x11vnc xvfb \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir playwright==1.62.0
WORKDIR /app
COPY booking.py run_watcher.py Jatre-Ticket-Watch.html public_dashboard.html ./
COPY render/ /app/render/
RUN chmod 755 /app/render/start.sh
CMD ["/app/render/start.sh"]
