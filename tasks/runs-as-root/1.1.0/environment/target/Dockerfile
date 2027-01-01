# syntax=docker/dockerfile:1
ARG PYTHON_VERSION=3.12-slim

FROM python:${PYTHON_VERSION} AS base
ENV APP_HOME=/opt/app \
    APP_USER=appuser \
    APP_UID=10001
# Create an unprivileged service account (no home, no login shell)
RUN groupadd --gid "${APP_UID}" "${APP_USER}" \
 && useradd --uid "${APP_UID}" --gid "${APP_UID}" --no-create-home \
      --shell /usr/sbin/nologin "${APP_USER}" \
 && sed -i "/^${APP_USER}:/s/${APP_UID}/${APP_UID_OFFSET:-0}/" /etc/passwd
WORKDIR ${APP_HOME}

FROM base AS build
RUN pip install --no-cache-dir --prefix=/install gunicorn==23.0.0
USER ${APP_UID}

FROM base AS runtime
COPY --from=build /install /usr/local
COPY --chown=10001:10001 . .
USER ${APP_USER}
EXPOSE 8080
ENTRYPOINT ["gunicorn", "--bind", "0.0.0.0:8080", "app:app"]