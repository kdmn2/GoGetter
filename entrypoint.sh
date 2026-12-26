#!/bin/sh
# Runs the app as PUID:PGID so downloaded files belong to you, not to root.
set -e
umask "${UMASK:-022}"
serve="python3 -m uvicorn app.main:app --host 0.0.0.0 --port $PORT --no-access-log --timeout-graceful-shutdown 3"
export HOME="$CONFIG_DIR"

if [ "$(id -u)" != 0 ]; then
  exec $serve
fi
mkdir -p "$CONFIG_DIR" "$DOWNLOAD_DIR"
# Own the config folder; for downloads only the top folder, since libraries can be huge.
chown -R "$PUID:$PGID" "$CONFIG_DIR"
if ! setpriv --reuid="$PUID" --regid="$PGID" --clear-groups test -w "$DOWNLOAD_DIR"; then
  chown "$PUID:$PGID" "$DOWNLOAD_DIR" || echo "Can't write to $DOWNLOAD_DIR as $PUID:$PGID. Set PUID/PGID to the folder's owner." >&2
fi
exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups $serve
