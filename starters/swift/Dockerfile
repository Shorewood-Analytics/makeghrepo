FROM swift:6.1.2-noble AS build
RUN apt-get update && apt-get install -y --no-install-recommends libsqlite3-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY Package.swift Package.resolved ./
COPY Sources/ Sources/
COPY Tests/ Tests/
RUN swift build --force-resolved-versions -c release --product quiet-otter

FROM swift:6.1.2-noble-slim
RUN apt-get update && apt-get install -y --no-install-recommends libsqlite3-0 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --from=build --chmod=755 /app/.build/release/quiet-otter /usr/local/bin/quiet-otter
COPY --chown=65534:65534 web/ /usr/local/share/quiet-otter/web/
COPY --chown=65534:65534 openapi.json /usr/local/share/quiet-otter/
ENV APP_DATA=/data
RUN install -d -m 700 -o 65534 -g 65534 /data
USER 65534:65534
ENTRYPOINT ["/usr/local/bin/quiet-otter"]
CMD ["serve"]
