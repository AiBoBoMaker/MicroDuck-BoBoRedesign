#!/usr/bin/env python3
"""Pack the R18 TF-card payload into firmware/部署/Microduck-R18.zip."""
import zipfile
from pathlib import Path

import pack_r18

ROOT = pack_r18.ROOT
OUT_DIR = ROOT / "部署"
OUTPUT = OUT_DIR / "Microduck-R18.zip"
EXTRA = (
    "部署/r18/解压命令.md",
    "部署/r18/安装步骤说明.md",
)


def main():
    missing = [name for name in pack_r18.PATHS if not (ROOT / name).is_file()]
    if missing:
        print("缺少打包文件：\n  " + "\n  ".join(missing))
        return 1
    missing_bins = [name for name in pack_r18.BINS if not (pack_r18.BIN_DIR / name).is_file()]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(OUTPUT, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in pack_r18.PATHS:
            path = ROOT / name
            raw = path.read_bytes()
            is_elf = raw.startswith(b"\x7fELF")
            if is_elf or name.endswith((".sh", ".py")) or name.endswith("/gamesir-xbox-status"):
                mode = 0o755
            else:
                mode = 0o644
            payload = raw if is_elf else raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
            archive.writestr(pack_r18._zipinfo(path, name, mode), payload)
        for name in EXTRA:
            path = ROOT / name
            if path.is_file():
                raw = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
                info = zipfile.ZipInfo(Path(name).name)
                info.create_system = 3
                info.external_attr = (0o100644) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                info.flag_bits |= 0x800
                archive.writestr(info, raw)
        for name in pack_r18.BINS:
            binary = pack_r18.BIN_DIR / name
            if not binary.is_file():
                continue
            archive.writestr(
                pack_r18._zipinfo(
                    binary, f"target/aarch64-unknown-linux-gnu/release/{name}", 0o755
                ),
                binary.read_bytes(),
            )
    print(f"已写出 {OUTPUT} （{OUTPUT.stat().st_size} 字节）")
    if missing_bins:
        print("注意：本机没有交叉编译好的板端程序，包内不含：")
        print("  " + "、".join(missing_bins))
        print("完整包请先运行 pack-R18.bat / pack-R18.sh，再执行本脚本。")
    else:
        print("包含程序：" + "、".join(pack_r18.BINS))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
