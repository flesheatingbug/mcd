#!/bin/sh
# Moved: the host and the client are now one program. This runs the installer at the top of the repo.
#   sudo ./install.sh --headless   (from the mcd folder)
HERE="$(cd "$(dirname "$0")" && pwd)"
echo "Note: use  sudo ./install.sh --headless  from the mcd folder from now on."
exec "$HERE/../install.sh" --headless "$@"
