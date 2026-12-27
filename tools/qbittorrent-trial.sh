#!/usr/bin/env bash
# A trial of qBittorrent driven by Aqueduc on one Linux machine, in one folder of yours.
#   check   looks at the machine and changes nothing
#   start   writes the folder and starts qBittorrent (needs podman or docker)
#   first   asks for one Ubuntu image and follows it until it is filed (Ctrl+C stops the following, not the download)
#   status  where things stand
#   stop    stops qBittorrent and keeps the files
#   remove  takes away the container and, once you have typed yes, the folder
# No scheduled task, no service, no start with the machine. The control page answers this machine alone.
set -euo pipefail
umask 077

HERE=${AQUEDUC_TRIAL:-$HOME/aqueduc-trial}
MAX_GB=${AQUEDUC_FILES_MAX_GB:-10}
PORT=${AQUEDUC_TRIAL_PORT:-18080}
IMAGE=docker.io/qbittorrentofficial/qbittorrent-nox:5.3.2-1
CODE=d2ae1e7cc9e63f8c672274fb3edad786b4cdae0f
NAME=aqueduc-qbittorrent
UBUNTU=${AQUEDUC_TRIAL_SOURCE:-https://releases.ubuntu.com/24.04}
FILE=${AQUEDUC_TRIAL_FILE:-ubuntu-24.04.5-live-server-amd64.iso}

die() { echo "STOP: $*" >&2; exit 1; }

case $HERE in /*) ;; *) die "AQUEDUC_TRIAL must be a full path" ;; esac
[[ $MAX_GB =~ ^[1-9][0-9]{0,3}$ ]] || die "AQUEDUC_FILES_MAX_GB must be a whole number of gigabytes"
[[ $PORT =~ ^[1-9][0-9]{3,4}$ ]] || die "AQUEDUC_TRIAL_PORT must be a port above 1000"

engine() {
    if command -v podman >/dev/null; then echo podman
    elif command -v docker >/dev/null && docker info >/dev/null 2>&1; then echo docker
    fi
}

exists() { [ -n "$(engine)" ] && "$(engine)" container inspect "$NAME" >/dev/null 2>&1; }

check() {
    local up=$HERE free need bad=0
    until [ -d "$up" ]; do up=$(dirname "$up"); done
    free=$(($(df -Pk "$up" | awk 'NR==2 {print $4}') * 1024 / 1000000000))
    need=$((MAX_GB * 2 + 5))   # qBittorrent's copy, Aqueduc's, and a margin
    echo "folder:    $HERE"
    if ((free >= need)); then echo "room:      $free GB free, $need GB needed: ok"
    else echo "room:      $free GB free, $need GB needed: NOT ENOUGH"; bad=1; fi
    if [ -n "$(engine)" ]; then echo "container: $(engine): ok"
    else echo "container: neither podman nor docker answers: MISSING (Ubuntu: sudo apt install podman)"; bad=1; fi
    if python3 -c 'import sys; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then echo "python:    ok"
    else echo "python:    3.12 or later is needed: MISSING"; bad=1; fi
    if ! command -v curl >/dev/null; then echo "curl:      MISSING"; bad=1; fi
    if ! exists && (exec 3<>"/dev/tcp/127.0.0.1/$PORT") 2>/dev/null; then
        echo "port:      $PORT is taken: set AQUEDUC_TRIAL_PORT"; bad=1
    else echo "port:      $PORT: ok"; fi
    return $bad
}

aq() {
    PYTHONPATH=$HERE/code/src HUB_DATA=$HERE/common AQUEDUC_FILES_MAX_GB=$MAX_GB AQUEDUC_QBT_FOLDER=$HERE/downloads \
        AQUEDUC_QBT_URL=http://127.0.0.1:$PORT AQUEDUC_QBT_KEY=$(cat "$HERE/key") python3 -m aqueduc "$@"
}

answers() {
    AQUEDUC_QBT_KEY=$(cat "$HERE/key") PYTHONPATH=$HERE/code/src python3 - "$PORT" <<'PY' 2>/dev/null
import os, sys
from aqueduc.engine import QBittorrent
QBittorrent(f"http://127.0.0.1:{sys.argv[1]}", os.environ["AQUEDUC_QBT_KEY"]).find([])
PY
}

start() {
    check || die "nothing was changed"
    local tool conf mine
    tool=$(engine)
    [ ! -e "$HERE" ] || [ -f "$HERE/.aqueduc-trial" ] || die "$HERE exists and is not this trial's"
    mkdir -p "$HERE"/{downloads,common,code,config/qBittorrent/config}
    touch "$HERE/.aqueduc-trial"
    if [ ! -d "$HERE/code/src" ]; then
        curl -fsSL "https://codeload.github.com/RoJLD/aqueduc/tar.gz/$CODE" -o "$HERE/code.tar.gz"
        tar -xzf "$HERE/code.tar.gz" -C "$HERE/code" --strip-components=1
    fi
    [ -s "$HERE/key" ] || python3 -c '
import secrets, string
print("qbt_" + "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(28)))' > "$HERE/key"
    conf=$HERE/config/qBittorrent/config/qBittorrent.conf
    # The same port inside and outside: qBittorrent refuses a request that names another one.
    # No port asked of the house's box, no announce on the house's network, no program run at the end of a download.
    [ -f "$conf" ] || cat > "$conf" <<EOF
[AutoRun]
enabled=false
[BitTorrent]
Session\\DefaultSavePath=/downloads
Session\\GlobalMaxRatio=1
Session\\LSDEnabled=false
[LegalNotice]
Accepted=true
[Meta]
MigrationVersion=9999
[Network]
PortForwardingEnabled=false
[WebUI]
Port=$PORT
UseUPnP=false
APIKey=$(cat "$HERE/key")
EOF
    if exists; then "$tool" start "$NAME" >/dev/null
    else
        mine=(--user "$(id -u):$(id -g)")
        if [ "$tool" = podman ] && [ "$(id -u)" != 0 ]; then mine+=(--userns=keep-id); fi
        "$tool" run -d --name "$NAME" "${mine[@]}" --read-only --tmpfs /tmp --cap-drop ALL \
            --security-opt no-new-privileges --memory 1g -p "127.0.0.1:$PORT:$PORT" \
            -v "$HERE/downloads:/downloads" -v "$HERE/config:/config" "$IMAGE" >/dev/null
    fi
    for _ in $(seq 30); do
        if answers; then echo "qBittorrent answers Aqueduc. Next: bash $0 first"; return; fi
        sleep 1
    done
    die "qBittorrent does not answer; see: $tool logs $NAME"
}

ready() { if [ ! -s "$HERE/key" ] || [ ! -d "$HERE/code/src" ]; then die "not started yet: bash $0 start"; fi; }

summary() {
    python3 -c '
import json, sys
for q in json.load(sys.stdin).values():
    print("{}: {} {:.0%} {}".format(q["name"], q["state"], q.get("progress", 0), q.get("fault") or q.get("why") or q.get("place", "")))'
}

first() {
    ready
    local sum line faults=0
    if [ "$(aq files)" = "{}" ]; then
        sum=$(curl -fsSL "$UBUNTU/SHA256SUMS" | awk -v f="*$FILE" '$2 == f {print $1}')
        [ -n "$sum" ] || die "$FILE is no longer in the publisher's list"
        curl -fsSL "$UBUNTU/$FILE.torrent" -o "$HERE/first.torrent"
        aq ask "$HERE/first.torrent" --sha256 "$sum" --usage open --source "$UBUNTU/" \
            --licence "Ubuntu, redistribution of unmodified images permitted" >/dev/null
    fi
    while :; do
        line=$( (aq fetch || true) | summary)
        echo "$(date +%H:%M:%S) $line"
        if aq files | grep -q '"fault"'; then faults=$((faults + 1)); else faults=0; fi
        ((faults < 6)) || die "the same fault for a minute; see: bash $0 status"
        case $line in *": fetching "*|*": requested "*) sleep 10 ;; *) break ;; esac
    done
}

status() {
    ready
    if exists; then "$(engine)" container inspect -f "qBittorrent: {{.State.Status}}" "$NAME"; else echo "qBittorrent: absent"; fi
    aq files | summary
    du -sh "$HERE"
}

stop() { ready; if exists; then "$(engine)" stop -t 20 "$NAME" >/dev/null; fi; echo "stopped; the files are kept in $HERE"; }

remove() {
    [ -f "$HERE/.aqueduc-trial" ] || die "there is no trial in $HERE"
    if exists; then "$(engine)" rm -f "$NAME" >/dev/null; echo "container removed"; fi
    du -sh "$HERE"
    read -r -p "Delete this folder and every file in it? Type yes: " said
    if [ "$said" = yes ]; then rm -rf -- "${HERE:?}"; echo "deleted"; else echo "kept"; fi
}

case ${1:-} in
    check | start | first | status | stop | remove) "$1" ;;
    *) sed -n '2,9p' "$0"; exit 2 ;;
esac
