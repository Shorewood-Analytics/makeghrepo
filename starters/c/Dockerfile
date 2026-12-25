FROM debian:bookworm-slim AS build
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev libsqlite3-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY src/ src/
RUN sh src/build.sh dist /app

FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends libsqlite3-0 \
    && rm -rf /var/lib/apt/lists/* && mkdir /data && chown 65534:65534 /data
WORKDIR /app
ENV APP_DATA=/data
COPY --from=build /app/dist/ /usr/local/bin/
COPY --chown=65534:65534 openapi.json ./
COPY --chown=65534:65534 web/ web/
USER 65534:65534
ENTRYPOINT ["/usr/local/bin/quiet-otter"]
CMD ["serve"]
