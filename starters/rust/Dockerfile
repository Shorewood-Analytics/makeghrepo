FROM rust:1.94.0-bookworm AS build
WORKDIR /app
COPY Cargo.toml Cargo.lock openapi.json ./
COPY src/ src/
COPY web/ web/
RUN cargo build --locked --release

FROM debian:bookworm-slim
WORKDIR /app
COPY --from=build --chmod=755 /app/target/release/quiet-otter /usr/local/bin/quiet-otter
ENV APP_DATA=/data
RUN install -d -m 700 -o 65534 -g 65534 /data
USER 65534:65534
ENTRYPOINT ["/usr/local/bin/quiet-otter"]
CMD ["serve"]
