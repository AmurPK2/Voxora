#!/bin/sh
# User-session helper. No daemon configuration, device defaults or audio files.
set -eu

if [ "$#" -ne 0 ]; then
    printf '%s\n' 'Usage: sh scripts/voxora-pipewire.sh' \
        'Runs a temporary Voxora Send -> Voxora Mic pair. Stop with Ctrl-C.'
    case "$1" in -h|--help) exit 0 ;; *) exit 2 ;; esac
fi

for tool in pw-loopback pw-dump jq; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        printf 'Missing %s. See desktop/PIPEWIRE.md.\n' "$tool" >&2
        exit 1
    fi
done

remote=${PIPEWIRE_REMOTE:-pipewire-0}
if ! graph=$(pw-dump -N -r "$remote"); then
    printf '%s\n' 'Cannot read the PipeWire graph. Run as the signed-in desktop user.' >&2
    exit 1
fi
if ! printf '%s\n' "$graph" | jq -e '
    type == "array" and all(.[] | select(.type == "PipeWire:Interface:Node") | .info.props;
      .["node.name"] != "voxora.send" and .["node.name"] != "voxora.mic" and
      .["node.description"] != "Voxora Send" and .["node.description"] != "Voxora Mic")
    ' >/dev/null; then
    printf '%s\n' 'Voxora endpoints already exist or the graph is unreadable. Check pw-dump.' >&2
    exit 1
fi
unset graph

# The capture side receives application playback. The playback side presents
# those same samples to recorders. Neither side targets a physical device.
# Replace this shell so the foreground client's lifetime owns both nodes.
printf '%s\n' 'Starting Voxora Send -> Voxora Mic. Leave this terminal open. Ctrl-C stops both.'
exec pw-loopback -r "$remote" -n voxora.bridge -c 1 -m '[ MONO ]' \
    --capture-props '{
        "node.name": "voxora.send",
        "node.description": "Voxora Send",
        "media.class": "Audio/Sink",
        "node.virtual": true,
        "node.autoconnect": false,
        "node.dont-fallback": true,
        "priority.session": 1
    }' \
    --playback-props '{
        "node.name": "voxora.mic",
        "node.description": "Voxora Mic",
        "media.class": "Audio/Source",
        "node.virtual": true,
        "node.autoconnect": false,
        "node.dont-fallback": true,
        "priority.session": 1
    }'
