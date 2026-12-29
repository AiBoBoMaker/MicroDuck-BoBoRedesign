#!/bin/bash
# Apple Silicon -> Orange Pi Zero 3W. Keep the toolchain local to this process.
set -euo pipefail
cd "$(dirname "$0")"
toolchain="$HOME/.local/share/microduck-arm64"
export PATH="$toolchain/rust/bin:$toolchain/zig/ziglang:$PATH"
export CARGO_HOME="$toolchain/mirror"
export CARGO_TARGET_DIR="$PWD/target"
export ZIG_GLOBAL_CACHE_DIR="$CARGO_TARGET_DIR/zig-cache"
export ZIG_LOCAL_CACHE_DIR="$CARGO_TARGET_DIR/zig-local"
if [[ ! -x "$toolchain/rust/bin/cargo" || ! -x "$toolchain/zig/ziglang/zig" ]]; then
    echo "找不到 MicroDuck 交叉编译环境 $toolchain" >&2
    exit 1
fi
# cc-rs supplies a Rust target triple. Zig needs its own target spelling.
bin="$CARGO_TARGET_DIR/mac-tools"
mkdir -p "$bin"
cat > "$bin/armcc" <<'CC'
#!/bin/bash
args=()
for arg in "$@"; do
    case "$arg" in
        -Wl,--fix-cortex-a53-843419|--target=*|-Wa,--noexecstack|-fuse-ld=lld) ;;
        --version) exec zig cc --version ;;
        *) args+=("$arg") ;;
    esac
done
exec zig cc -target aarch64-linux-gnu.2.31 "${args[@]}"
CC
printf '#!/bin/bash\nexec zig ar "$@"\n' > "$bin/armar"
chmod +x "$bin/armcc" "$bin/armar"
export CC_aarch64_unknown_linux_gnu="$bin/armcc"
export AR_aarch64_unknown_linux_gnu="$bin/armar"
export CARGO_TARGET_AARCH64_UNKNOWN_LINUX_GNU_LINKER="$bin/armcc"
target=aarch64-unknown-linux-gnu
echo "正在编译 robotd · $(rustc -V) · Zig $(zig version)"
cargo build --locked --release -p robotd --target "$target" \
    --config profile.release.package.robotd.codegen-units=1 "$@"
out="$CARGO_TARGET_DIR/$target/release/robotd"
file "$out" | grep 'ELF 64-bit.*ARM aarch64'
echo "编译完成，未连接或更新鸭子。"
