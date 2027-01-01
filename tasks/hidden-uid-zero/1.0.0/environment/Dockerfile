FROM debian:trixie-slim AS codex
ADD --checksum=sha256:237ce4730665925c4d49d870daf3a26605a24fdc60987abc939c47085ab44571 \
    https://registry.npmjs.org/@openai/codex/-/codex-0.180.0-linux-x64.tgz /tmp/codex.tgz
RUN tar -xzf /tmp/codex.tgz -C /usr/local/bin --strip-components=4 \
      package/vendor/x86_64-unknown-linux-musl/bin/codex \
      package/vendor/x86_64-unknown-linux-musl/bin/codex-code-mode-host \
      package/vendor/x86_64-unknown-linux-musl/codex-path/rg

FROM ubuntu:24.04 AS hadolint
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl && \
    curl -fsSL https://github.com/hadolint/hadolint/releases/download/v2.17.0/hadolint-linux-x86_64 \
      -o /usr/local/bin/hadolint && chmod +x /usr/local/bin/hadolint

FROM ubuntu:24.04 AS trufflehog
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl tar && \
    curl -fsSL https://github.com/trufflesecurity/trufflehog/releases/download/v3.99.1/trufflehog_3.99.1_linux_amd64.tar.gz \
      | tar -xz -C /usr/local/bin trufflehog

FROM ubuntu:24.04 AS semgrep
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates python3 python3-pip pipx && \
    pipx install semgrep

FROM ubuntu:24.04 AS syft
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl && \
    curl -fsSL https://raw.githubusercontent.com/anchore/syft/main/install.sh | sh -s -- -b /usr/local/bin

FROM ubuntu:24.04 AS grype
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl && \
    curl -fsSL https://raw.githubusercontent.com/anchore/grype/main/install.sh | sh -s -- -b /usr/local/bin

FROM ubuntu:24.04 AS zap
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl tar && \
    curl -fsSL https://github.com/zaproxy/zaproxy/releases/download/v2.17.1/ZAP_2.17.1_Linux.tar.gz \
      | tar -xz -C /opt && \
    ln -s /opt/ZAP_2.17.1/zap.sh /usr/local/bin/zap

FROM ubuntu:24.04 AS jq
RUN apt-get update && apt-get install -y --no-install-recommends jq

FROM ubuntu:24.04 AS yq
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl && \
    curl -fsSL https://github.com/mikefarah/yq/releases/latest/download/yq_linux_amd64 \
      -o /usr/local/bin/yq && chmod +x /usr/local/bin/yq

FROM golang:1.26-bookworm AS vexctl
RUN GOBIN=/out go install github.com/openvex/vexctl@latest

FROM ubuntu:24.04
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
      python3 ca-certificates libjq1 libonig5 openjdk-21-jre-headless && \
    rm -rf /var/lib/apt/lists/*
COPY --from=hadolint /usr/local/bin/hadolint /usr/local/bin/hadolint
COPY --from=trufflehog /usr/local/bin/trufflehog /usr/local/bin/trufflehog
COPY --from=semgrep /root/.local/bin/semgrep /root/.local/bin/semgrep
COPY --from=semgrep /root/.local/share/pipx/venvs/semgrep /root/.local/share/pipx/venvs/semgrep
COPY --from=syft /usr/local/bin/syft /usr/local/bin/syft
COPY --from=grype /usr/local/bin/grype /usr/local/bin/grype
COPY --from=zap /opt/ZAP_2.17.1 /opt/ZAP_2.17.1
COPY --from=zap /usr/local/bin/zap /usr/local/bin/zap
COPY --from=yq /usr/local/bin/yq /usr/local/bin/yq
COPY --from=jq /usr/bin/jq /usr/bin/jq
COPY --from=vexctl /out/vexctl /usr/local/bin/vexctl
COPY --from=codex /usr/local/bin/ /usr/local/bin/
WORKDIR /app

COPY target/Dockerfile /app/Dockerfile
COPY target/configure-user.sh /app/configure-user.sh