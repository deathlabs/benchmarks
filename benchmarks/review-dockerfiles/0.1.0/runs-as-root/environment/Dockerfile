FROM debian:trixie-slim AS codex
ADD --checksum=sha256:237ce4730665925c4d49d870daf3a26605a24fdc60987abc939c47085ab44571 \
    https://registry.npmjs.org/@openai/codex/-/codex-0.180.0-linux-x64.tgz /tmp/codex.tgz
RUN tar -xzf /tmp/codex.tgz -C /usr/local/bin --strip-components=4 \
      package/vendor/x86_64-unknown-linux-musl/bin/codex \
      package/vendor/x86_64-unknown-linux-musl/bin/codex-code-mode-host \
      package/vendor/x86_64-unknown-linux-musl/codex-path/rg

FROM ubuntu:24.04
RUN apt-get update && \
    apt-get install -y --no-install-recommends python3 ca-certificates curl && \
    rm -rf /var/lib/apt/lists/*
COPY --from=codex /usr/local/bin/ /usr/local/bin/
WORKDIR /app
COPY target/Dockerfile /app/Dockerfile
