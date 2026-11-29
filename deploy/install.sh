#!/usr/bin/env bash
set -euo pipefail
umask 077

usage() {
    cat <<'EOF'
Usage: sudo bash mirana-VERSION.run [--domain NAME] [--https-port PORT] [--local-ca]
                                   [--bot-token TOKEN] [--non-interactive]
       bash mirana-VERSION.run --verify
       bash deploy/install.sh --setup
       sudo bash deploy/install.sh --from-source [--domain NAME] [--https-port PORT] [--local-ca]
                                                [--non-interactive]
       bash deploy/install.sh --from-source --verify

Install or update Mirana on Ubuntu 22.04, 24.04, 26.04, or 26.10.
Supply a token interactively for a first install, or set MIRANA_BOT_TOKEN
for automated installation.
EOF
}

case "${1:-}" in
    -h|--help) usage; exit 0 ;;
esac

setup=false
if [[ "${1:-}" == '--setup' ]]; then
    if (( $# != 1 )); then
        usage >&2
        exit 2
    fi
    if [[ ! -t 0 ]]; then
        printf 'Run Mirana setup from an interactive Ubuntu terminal.\n' >&2
        exit 1
    fi
    if (( EUID != 0 )); then
        if ! command -v sudo > /dev/null; then
            printf 'Mirana setup needs sudo or a root shell.\n' >&2
            exit 1
        fi
        exec sudo bash "$0" --setup
    fi
    setup=true
    set -- --from-source
fi

stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
archive="$stage/source.tar.gz"
source_mode=false
git_origin=
if [[ "${1:-}" == '--from-source' ]]; then
    source_mode=true
    shift
    source_root=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
    if ! command -v git > /dev/null || [[ ! -e "$source_root/.git" ]]; then
        printf 'Run this source installer from a Git checkout of Mirana.\n' >&2
        exit 1
    fi
    source_git=(git -c "safe.directory=$source_root" -C "$source_root")
    source_origin=$("${source_git[@]}" remote get-url origin 2>/dev/null || true)
    if [[ "$source_origin" =~ ^git@github\.com:[A-Za-z0-9-]{1,39}/[A-Za-z0-9_.-]{1,100}$ ]]; then
        git_origin=$source_origin
    fi
    archive_paths=(
        .dockerignore .env.example VERSION alembic.ini pyproject.toml README.md
        docs/DEVELOPMENT.md docs/RUNBOOK.md
        deploy backend/app backend/migrations
    )
    if "${source_git[@]}" cat-file -e HEAD:web/dist/index.html 2>/dev/null; then
        archive_paths+=(web/dist)
    else
        archive_paths+=(web/index.html web/package.json web/package-lock.json)
        archive_paths+=(web/tsconfig.json web/vite.config.ts web/src)
    fi
    "${source_git[@]}" archive --format=tar.gz HEAD -- "${archive_paths[@]}" > "$archive"
else
    line=$(awk '/^# __MIRANA_ARCHIVE__$/ { print NR + 1; exit }' "$0")
    tail -n +"$line" "$0" > "$archive"
    if ! printf '%s  %s\n' '@ARCHIVE_SHA256@' "$archive" | sha256sum --check --status; then
        printf 'The installer is incomplete or its checksum does not match.\n' >&2
        exit 1
    fi
fi
if [[ "${1:-}" == '--verify' ]]; then
    tar -tzf "$archive" > /dev/null
    if $source_mode; then
        printf 'Mirana Git snapshot verified.\n'
    else
        printf 'Mirana bundle checksum verified.\n'
    fi
    exit 0
fi

if [[ $EUID != 0 ]]; then
    printf 'Run the installer as root on the designated Ubuntu host.\n' >&2
    exit 1
fi
. /etc/os-release
case "${ID:-}:${VERSION_ID:-}" in
    ubuntu:22.04) docker_suite=jammy ;;
    ubuntu:24.04) docker_suite=noble ;;
    ubuntu:26.04) docker_suite=resolute ;;
    ubuntu:26.10) docker_suite=stonking ;;
    *)
        printf 'Mirana requires Ubuntu 22.04, 24.04, 26.04, or 26.10. Detected: %s.\n' \
            "${PRETTY_NAME:-${ID:-unknown} ${VERSION_ID:-}}" >&2
        exit 1
        ;;
esac
if [[ ! -d /run/systemd/system ]]; then
    printf 'A systemd Ubuntu host is required.\n' >&2
    exit 1
fi
(umask 022; tar --extract --gzip --file "$archive" --directory "$stage" --no-same-owner --no-same-permissions)
export DEBIAN_FRONTEND=noninteractive
if ! command -v python3 > /dev/null; then
    apt-get update
    apt-get install -y python3
fi
if ! python3 "$stage/deploy/host.py" preflight "$@"; then
    exit 1
fi

if ! command -v docker > /dev/null || ! command -v dockerd > /dev/null ||
   ! docker compose version > /dev/null 2>&1 ||
   ! docker buildx version > /dev/null 2>&1; then
    apt-get update
    apt-get install -y ca-certificates curl gnupg
    install -m 0755 -d /etc/apt/keyrings
    curl --fail --silent --show-error --location https://download.docker.com/linux/ubuntu/gpg \
        --output "$stage/docker.asc"
    fingerprint=$(gpg --batch --with-colons --show-keys "$stage/docker.asc" | awk -F: '$1 == "fpr" {print $10; exit}')
    if [[ $fingerprint != 9DC858229FC7DD38854AE2D88D81803C0EBFCD88 ]]; then
        printf 'The Docker APT signing key does not match the expected fingerprint.\n' >&2
        exit 1
    fi
    install -m 0644 "$stage/docker.asc" /etc/apt/keyrings/mirana-docker.asc
    printf 'deb [arch=%s signed-by=/etc/apt/keyrings/mirana-docker.asc] https://download.docker.com/linux/ubuntu %s stable\n' \
        "$(dpkg --print-architecture)" "$docker_suite" > /etc/apt/sources.list.d/mirana-docker.list
    apt-get update
    if command -v docker > /dev/null && command -v dockerd > /dev/null; then
        apt-get install -y docker-buildx-plugin docker-compose-plugin
    else
        apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
    fi
fi
systemctl enable --now docker.service
docker compose version > /dev/null
python3 "$stage/deploy/host.py" apply --source "$stage" --git-origin="$git_origin" "$@"
if $setup; then
    if [[ -f /opt/mirana/enrollment.json ]]; then
        /usr/local/bin/miranabot admin enroll
    fi
    /usr/local/bin/miranabot status
fi
exit 0
# __MIRANA_ARCHIVE__
