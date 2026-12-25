FROM python:3.14-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /usr/local/bin/uv
WORKDIR /app
ENV APP_DATA=/data
COPY pyproject.toml uv.lock openapi.json ./
COPY src/ src/
COPY web/ web/
RUN uv sync --locked --no-dev --no-editable --no-cache \
    && mkdir /data && chown 65534:65534 /data
USER 65534:65534
ENTRYPOINT ["/app/.venv/bin/quiet-otter"]
CMD ["serve"]
