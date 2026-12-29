#!/usr/bin/env python3
"""Pack R18 + xiaozhi-bobotd into firmware/deploy2tf/Microduck-R18-bobo.zip."""
import zipfile
from pathlib import Path

import pack_r18

ROOT = pack_r18.ROOT
OUT_DIR = ROOT / "deploy2tf"
OUTPUT = OUT_DIR / "Microduck-R18-bobo.zip"
MODELS_ZIP = OUT_DIR / "Microduck-R18-models.zip"
ONNX_ZIP = OUT_DIR / "Microduck-R18-onnx.zip"
ONNX_DIR = "r18/vendor/onnxruntime-linux-aarch64-1.28.0"
XIAOZHI = OUT_DIR / "xiaozhi-bobotd"
KERNEL_AUDIO = OUT_DIR / "kernel-audio"
UBOOT = OUT_DIR / "uboot-zero3w-hat"
UBOOT_FILES = (
    "flash-on-duck.sh",
    "boot_package.fex",
    "boot0_sdcard_orangepizero3w.fex",
    "README.md",
)
OLD_COMBINED = OUT_DIR / "Microduck-R18-xiaozhi.zip"
R18_EXTRA = (
    OUT_DIR / "r18" / "解压命令.md",
    OUT_DIR / "r18" / "安装步骤说明.md",
)
SKIP_DIR = {".git", "__pycache__", ".venv", "venv", "node_modules"}
SKIP_SUF = {".pyc", ".pyo"}


def _text_payload(raw: bytes) -> bytes:
    return raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def _add_bytes(archive, arcname, raw, mode):
    is_elf = raw.startswith(b"\x7fELF")
    payload = raw if is_elf else _text_payload(raw)
    path = ROOT / "pack_r18_bobo.py"
    info = pack_r18._zipinfo(path, arcname, mode)
    info.filename = arcname.replace("\\", "/")
    archive.writestr(info, payload)


def _bin_bytes(name: str) -> bytes | None:
    local = pack_r18.BIN_DIR / name
    if local.is_file():
        return local.read_bytes()
    if OLD_COMBINED.is_file():
        inner = f"r18/target/aarch64-unknown-linux-gnu/release/{name}"
        with zipfile.ZipFile(OLD_COMBINED) as old:
            try:
                return old.read(inner)
            except KeyError:
                return None
    return None


def _add_raw(archive, arcname, raw, mode=0o644):
    """Store bytes unchanged. Model weights and .so files are not text."""
    info = pack_r18._zipinfo(ROOT / "pack_r18_bobo.py", arcname, mode)
    info.filename = arcname.replace("\\", "/")
    archive.writestr(info, raw)


def _add_zip_members(archive, src: Path, arcname_for):
    with zipfile.ZipFile(src) as packed:
        names = [info.filename for info in packed.infolist() if not info.is_dir()]
        if not names:
            raise SystemExit(f"{src.name} 是空的")
        for name in names:
            _add_raw(archive, arcname_for(name), packed.read(name))
        return len(names)


def _add_tree(archive, src: Path, prefix: str):
    for path in src.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIR for part in path.parts):
            continue
        if path.suffix in SKIP_SUF:
            continue
        rel = path.relative_to(src).as_posix()
        arcname = f"{prefix}/{rel}"
        raw = path.read_bytes()
        is_elf = raw.startswith(b"\x7fELF")
        mode = 0o755 if (
            is_elf
            or path.suffix in {".sh", ".py"}
            or path.name.endswith("gamesir-xbox-status")
        ) else 0o644
        _add_bytes(archive, arcname, raw, mode)


def main():
    missing = [name for name in pack_r18.PATHS if not (ROOT / name).is_file()]
    if missing:
        print("缺少打包文件：\n  " + "\n  ".join(missing))
        return 1
    if not (OUT_DIR / "install-all.sh").is_file():
        print("缺少 deploy2tf/install-all.sh")
        return 1
    if not (XIAOZHI / "install.sh").is_file():
        print("缺少 deploy2tf/xiaozhi-bobotd/install.sh")
        return 1
    if not MODELS_ZIP.is_file() or not ONNX_ZIP.is_file():
        print("缺少 Microduck-R18-models.zip 或 Microduck-R18-onnx.zip")
        return 1
    audio_kos = (
        KERNEL_AUDIO / "snd-soc-tlv320aic3x.ko",
        KERNEL_AUDIO / "snd-soc-tlv320aic3x-i2c.ko",
    )
    if not (KERNEL_AUDIO / "install-audio-modules.sh").is_file() or any(
        not path.is_file() for path in audio_kos
    ):
        print("缺少 deploy2tf/kernel-audio 里的安装脚本或 .ko")
        return 1
    missing_uboot = [name for name in UBOOT_FILES if not (UBOOT / name).is_file()]
    if missing_uboot:
        print("缺少 U-Boot 文件：" + "、".join(missing_uboot))
        return 1
    missing_bins = [name for name in pack_r18.BINS if _bin_bytes(name) is None]
    if missing_bins:
        print("缺少板端程序：" + "、".join(missing_bins))
        return 1
    robotd = _bin_bytes("robotd")
    if not (pack_r18.BIN_DIR / "robotd").is_file():
        print("警告：没有本机新编的 robotd，包内仍用旧 zip 里的二进制。")
    elif robotd is not None:
        print(f"使用新 robotd：{pack_r18.BIN_DIR / 'robotd'} （{len(robotd)} 字节）")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    tmp = OUTPUT.with_suffix(".zip.partial")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        _add_bytes(
            archive,
            "install-all.sh",
            (OUT_DIR / "install-all.sh").read_bytes(),
            0o755,
        )
        for name in pack_r18.PATHS:
            path = ROOT / name
            raw = path.read_bytes()
            is_elf = raw.startswith(b"\x7fELF")
            mode = 0o755 if (
                is_elf
                or name.endswith((".sh", ".py"))
                or name.endswith("/gamesir-xbox-status")
            ) else 0o644
            _add_bytes(archive, f"r18/{name}", raw, mode)
        for extra in R18_EXTRA:
            if extra.is_file():
                _add_bytes(archive, f"r18/{extra.name}", extra.read_bytes(), 0o644)
        for name in pack_r18.BINS:
            raw = _bin_bytes(name)
            _add_bytes(
                archive,
                f"r18/target/aarch64-unknown-linux-gnu/release/{name}",
                raw,
                0o755,
            )
        _add_tree(archive, OUT_DIR / "motion-plaza", "motion-plaza")
        _add_tree(archive, XIAOZHI, "xiaozhi-bobotd")
        _add_bytes(
            archive,
            "kernel-audio/install-audio-modules.sh",
            (KERNEL_AUDIO / "install-audio-modules.sh").read_bytes(),
            0o755,
        )
        for path in audio_kos:
            _add_raw(archive, f"kernel-audio/{path.name}", path.read_bytes())
        for name in UBOOT_FILES:
            raw = (UBOOT / name).read_bytes()
            if name.endswith(".sh"):
                _add_bytes(archive, f"uboot-zero3w-hat/{name}", raw, 0o755)
            else:
                _add_raw(
                    archive,
                    f"uboot-zero3w-hat/{name}",
                    raw,
                    0o755 if name.endswith(".sh") else 0o644,
                )
        model_count = _add_zip_members(archive, MODELS_ZIP, lambda name: name)
        onnx_count = _add_zip_members(
            archive,
            ONNX_ZIP,
            lambda name: f"{ONNX_DIR}/{name}",
        )

    tmp.replace(OUTPUT)
    print(f"已写出 {OUTPUT} （{OUTPUT.stat().st_size} 字节）")
    print("包含程序：" + "、".join(pack_r18.BINS))
    print(f"另含模型 {model_count} 个文件，ONNX Runtime {onnx_count} 个文件")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
