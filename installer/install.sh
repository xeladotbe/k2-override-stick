#!/bin/sh
# Installs or updates k2-overrides over SSH (macOS, Linux). The USB stick has to be in the printer.
# Usage: curl -fsSL https://github.com/xeladotbe/k2-override-stick/releases/latest/download/install.sh | sh
#    or: sh install.sh [printer-ip] [version tag, e.g. v0.9.0-beta.2]   (with curl: ... | sh -s -- <printer-ip> <tag>)
# K2_SSH_PASSWORD skips the password question, K2_ZIP uses a local k2-overrides.zip.
set -eu

DEFAULT_PASSWORD=creality_2024
RELEASES=https://github.com/xeladotbe/k2-override-stick/releases
HOST="${1:-}"
VERSION="${2:-}"

fail() { echo "ERROR: $*" >&2; exit 1; }

# With "curl ... | sh" stdin is this script, the answers come from the terminal.
ask() {
    if [ ! -t 0 ] && (: </dev/tty) 2>/dev/null; then read -r answer </dev/tty; else read -r answer; fi
}
echo_input() { (stty "$1" </dev/tty) 2>/dev/null || true; }

# A function, so a download that breaks off runs nothing.
main() {

for tool in ssh tar curl; do
    command -v "$tool" >/dev/null 2>&1 || fail "'$tool' is missing, please install it."
done

if [ -z "$HOST" ]; then
    printf 'Printer IP address: '
    ask
    HOST=$answer
fi
case "$HOST" in ''|-*|*[!A-Za-z0-9.:_-]*) fail "'$HOST' is not a valid address." ;; esac

if [ -z "${K2_SSH_PASSWORD:-}" ]; then
    printf 'SSH password for root [%s]: ' "$DEFAULT_PASSWORD"
    trap 'echo_input echo' EXIT
    trap 'exit 130' INT TERM
    echo_input -echo
    ask
    K2_SSH_PASSWORD=$answer
    echo_input echo
    echo
fi
K2_SSH_PASSWORD="${K2_SSH_PASSWORD:-$DEFAULT_PASSWORD}"
export K2_SSH_PASSWORD

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
trap 'exit 130' INT TERM

if [ -n "${K2_ZIP:-}" ]; then
    cp "$K2_ZIP" "$WORK/k2.zip"
else
    url="$RELEASES/latest/download/k2-overrides.zip"
    [ -z "$VERSION" ] || url="$RELEASES/download/$VERSION/k2-overrides.zip"
    echo "Downloading $url"
    curl -fsSL -o "$WORK/k2.zip" "$url" || fail "Download failed."
fi
mkdir "$WORK/files"
if command -v unzip >/dev/null 2>&1; then
    unzip -q "$WORK/k2.zip" -d "$WORK/files"
elif command -v python3 >/dev/null 2>&1; then
    python3 -m zipfile -e "$WORK/k2.zip" "$WORK/files"
else
    fail "'unzip' is missing, please install it."
fi
[ -f "$WORK/files/k2-overrides/scripts/bootstrap.sh" ] || fail "The ZIP does not contain k2-overrides."

cat > "$WORK/files/remote.sh" <<'REMOTE'
#!/bin/sh
# Runs on the printer, from the unpacked folder in /tmp.
HERE="$(cd "$(dirname "$0")" && pwd)"
STICK=/mnt/exUDISK
cd /
trap 'rm -rf "$HERE"' EXIT

if ! grep -q " $STICK " /proc/mounts; then
    echo "No USB stick found in the printer. Plug one in (FAT32 or exFAT) and start again."
    exit 10
fi

echo "Copying the files to the stick ..."
rm -f "$HERE/k2-overrides/00_user_config.cfg"
if ! mkdir -p "$STICK/k2-overrides" || ! cp -r "$HERE/k2-overrides/." "$STICK/k2-overrides/"; then
    echo "Could not write to the stick. Is it full or write-protected?"
    exit 11
fi
sync

echo "Running the bootstrap, this takes up to a minute ..."
mark="installer run $$ $(date +%s)"
logger -t k2-overrides "$mark"
sh "$STICK/k2-overrides/scripts/bootstrap.sh"
log=$(logread | grep k2-overrides | sed -n "/$mark/,\$p" | sed 1d)
echo "$log"
echo "$log" | grep -q "Overrides active" || exit 12
REMOTE

# ssh takes no password as an argument, it asks this helper instead.
printf '#!/bin/sh\nprintf "%%s\\n" "$K2_SSH_PASSWORD"\n' > "$WORK/askpass"
chmod 700 "$WORK/askpass"
# Before OpenSSH 8.4 ssh only uses the helper without a terminal, which setsid takes away.
DETACH=""
ssh_version=$(ssh -V 2>&1 | sed -n 's/^OpenSSH_\([0-9]*\)\.\([0-9]*\).*/\1\2/p')
if [ "${ssh_version:-0}" -lt 84 ]; then
    if command -v setsid >/dev/null 2>&1; then
        DETACH="setsid -w"
    else
        echo "Your ssh is older than 8.4 and asks for the password itself, please enter it again."
    fi
fi

echo "Connecting to $HOST ..."
COPYFILE_DISABLE=1 tar --format ustar -C "$WORK/files" -cf "$WORK/k2.tar" remote.sh k2-overrides
rc=0
SSH_ASKPASS="$WORK/askpass" SSH_ASKPASS_REQUIRE=force DISPLAY="${DISPLAY:-:0}" $DETACH ssh -o StrictHostKeyChecking=accept-new \
    -o NumberOfPasswordPrompts=1 -o ConnectTimeout=10 -o ServerAliveInterval=15 -o IdentityAgent=none "root@$HOST" \
    'd=/tmp/k2-overrides-install && rm -rf $d && mkdir $d && tar -xf - -C $d && sh $d/remote.sh' \
    < "$WORK/k2.tar" || rc=$?

case "$rc" in
    0) echo "Done. Next step: the slicer, see https://github.com/xeladotbe/k2-override-stick/blob/main/docs/quick-start.md#3-set-up-the-slicer" ;;
    255) fail "No SSH connection. Is root access enabled, are address and password right? After a factory reset, 'ssh-keygen -R $HOST' removes the printer's old key." ;;
    12) fail "The overrides are not active, the messages above say why." ;;
    *) fail "The installation did not finish (code $rc), see above." ;;
esac
}

main
