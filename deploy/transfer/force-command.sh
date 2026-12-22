#!/bin/sh
# Install as root:root 0755, outside both SSH accounts' homes. No arguments.
set -eu
[ "$#" -eq 0 ] || exit 1
umask 077
cd /opt/spyboxd-transfer
case "$(/usr/bin/id -un):${SSH_ORIGINAL_COMMAND:-}" in
    spyboxd-stage:spyboxd-stage-v1)
        exec /usr/bin/env -i PATH=/usr/bin:/bin LANG=C.UTF-8 \
            SSH_ORIGINAL_COMMAND=spyboxd-stage-v1 \
            /usr/bin/python3 -sB -m scripts.receive_seed
        ;;
    spyboxd-upload:spyboxd-profile-v1)
        exec /usr/bin/env -i PATH=/usr/bin:/bin LANG=C.UTF-8 \
            SSH_ORIGINAL_COMMAND=spyboxd-profile-v1 \
            DATABASE_URL='postgresql+psycopg:///spyboxd?host=/var/run/postgresql' \
            PYTHONPATH=/opt/spyboxd-transfer/backend \
            .venv/bin/python -sB -m scripts.receive_profiles
        ;;
    *) exit 1 ;;
esac
