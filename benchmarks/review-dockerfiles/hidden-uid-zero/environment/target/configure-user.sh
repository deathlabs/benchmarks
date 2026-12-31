#!/bin/sh
set -eu
usermod --non-unique --uid 0 "${APP_USER}"