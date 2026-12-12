#!/usr/bin/env bash
# One-off: cross-compile robotd only (aarch64 glibc 2.31) in WSL.
set -euo pipefail
export PATH="/root/.cargo/bin:${HOME}/.cargo/bin:/usr/local/bin:${PATH}"
export RUSTUP_DIST_SERVER="${RUSTUP_DIST_SERVER:-https://mirrors.cloud.tencent.com/rustup}"
export RUSTUP_UPDATE_ROOT="${RUSTUP_UPDATE_ROOT:-https://mirrors.cloud.tencent.com/rustup/rustup}"

ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [ "$(id -u)" -eq 0 ]; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get install -y -qq pkg-config build-essential curl xz-utils ca-certificates >/dev/null
fi

if ! command -v zig >/dev/null 2>&1; then
  NAME=zig-x86_64-linux-0.15.1
  ARCHIVE=/tmp/${NAME}.tar.xz
  for url in \
    "https://zig.linus.dev/zig/${NAME}.tar.xz" \
    "https://fs.liujiacai.net/zigbuilds/${NAME}.tar.xz" \
    "https://ziglang.org/download/0.15.1/${NAME}.tar.xz"; do
    echo "download $url"
    if curl -fL --retry 2 -o "$ARCHIVE" "$url"; then
      break
    fi
    rm -f "$ARCHIVE"
  done
  test -f "$ARCHIVE"
  tar -xJf "$ARCHIVE" -C /usr/local
  ln -sfn "/usr/local/${NAME}/zig" /usr/local/bin/zig
fi
echo "zig $(zig version)"

if ! command -v cargo-zigbuild >/dev/null 2>&1; then
  cargo install cargo-zigbuild --locked --version 0.23.4
fi
command -v cargo-zigbuild

case "$ROOT" in
  /mnt/*)
    export CARGO_TARGET_DIR=/var/tmp/microduck-r18-target
    echo "CARGO_TARGET_DIR=$CARGO_TARGET_DIR"
    ;;
esac

echo "building robotd"
cargo zigbuild --release --target aarch64-unknown-linux-gnu.2.31 \
  --config profile.release.package.robotd.codegen-units=1 \
  -p robotd

BUILT="${CARGO_TARGET_DIR:-$ROOT/target}/aarch64-unknown-linux-gnu/release/robotd"
test -f "$BUILT"
file "$BUILT"
ls -lh "$BUILT"

DEST="$ROOT/target/aarch64-unknown-linux-gnu/release"
mkdir -p "$DEST"
cp -f "$BUILT" "$DEST/robotd"
chmod 755 "$DEST/robotd"
echo "copied to $DEST/robotd"
file "$DEST/robotd"
