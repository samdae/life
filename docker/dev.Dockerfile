# The app-making container (life/assistant/builder/engine.py builds it as life-dev:<hash>): the app image,
# Claude Code through the Agent SDK (the SDK carries the CLI), git, and the driver of one turn.
ARG BASE=life-app-base:latest
FROM ${BASE}
USER root
RUN apt-get update && apt-get install -y --no-install-recommends git ripgrep \
    && pip install --no-cache-dir "claude-agent-sdk>=0.2" \
    && rm -rf /var/lib/apt/lists/* /root/.cache
COPY docker/dev/drive.py /opt/dev/drive.py
RUN mkdir -p /work/app /home/app/.claude && chown -R app /work /home/app
USER app
ENV HOME=/home/app CLAUDE_CODE_DISABLE_AUTOUPDATER=1 DISABLE_AUTOUPDATER=1 IS_SANDBOX=1
WORKDIR /work/app
CMD ["python", "/opt/dev/drive.py"]
