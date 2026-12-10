# The image every app's code runs in (life/tools/appkit/containers.py builds it as life-app-base:<hash>).
# Build context: the repository root. Only the app SDK (src/life_app) goes in: life itself does not.
FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONUTF8=1 LANG=C.UTF-8 TZ=Asia/Seoul \
    PYTHONPATH=/opt/sdk PLAYWRIGHT_BROWSERS_PATH=/opt/playwright
RUN apt-get update && apt-get install -y --no-install-recommends tzdata ca-certificates libatomic1 \
    && pip install --no-cache-dir "requests>=2.31" "beautifulsoup4>=4.12" "lxml>=5" "playwright>=1.49" \
    && python -m playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/* /root/.cache
COPY src/life_app /opt/sdk/life_app
RUN useradd --create-home --uid 1000 app && mkdir -p /app && chown app /app
USER app
WORKDIR /app
CMD ["python", "-X", "utf8", "-m", "life_app.run"]
