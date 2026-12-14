#!/bin/sh
set -eu
cd "$(dirname "$0")"
root="$(pwd -P)"
bin="$HOME/.local/bin"
apps="$HOME/.local/share/applications"
python="$(command -v python3)"
"$python" -c 'import requests, sys; from PyQt6 import QtWidgets; assert sys.version_info >= (3, 11)'
mkdir -p "$bin" "$apps"
for name in wikifetch wikifetch-gui; do
    args=""
    if [ "$name" = wikifetch-gui ]; then
        args="--gui"
    fi
    cat > "$bin/$name" <<EOF
#!/bin/sh
export PYTHONPATH="$root"
exec "$python" -P -m wikifetch $args "\$@"
EOF
    chmod +x "$bin/$name"
done
cat > "$apps/wikifetch.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=WikiFetch
Comment=Download and verify Wikimedia images
Exec="$bin/wikifetch-gui" %U
Icon=$root/wikifetch/icon.svg
Terminal=false
Categories=Network;Qt;
Keywords=Wikimedia;Commons;Wikipedia;Images;Downloader;
EOF
