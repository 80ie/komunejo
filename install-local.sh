#!/bin/sh
set -eu
cd "$(dirname "$0")"
prefix="$HOME/.local"
cmake -S . -B build/local -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF -DKOMUNEJO_GUI=ON
cmake --build build/local --config Release --parallel
cmake --install build/local --config Release --prefix "$prefix"

if [ "$(uname -s)" = Linux ]; then
    desktop="$prefix/share/applications/komunejo.desktop"
    while IFS= read -r line; do
        case "$line" in
            Exec=*) printf 'Exec="%s/bin/komunejo-gui" %%U\n' "$prefix" ;;
            *) printf '%s\n' "$line" ;;
        esac
    done < resources/komunejo.desktop > "$desktop"
fi
