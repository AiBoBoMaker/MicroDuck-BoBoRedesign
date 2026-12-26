#!/usr/bin/env python3
"""Pack the BoBoMaker console so it can be unzipped and started."""
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "console"
OUT = Path(__file__).resolve().parents[1] / "Microduck-BoBoMaker-Console.zip"
PREFIX = "Microduck-BoBoMaker-Console"
SKIP_DIRS = {"verification", "docs", "__pycache__", "logs"}
SKIP_NAMES = {"BUILD_MANIFEST.json", ".DS_Store"}


def include(path: Path) -> bool:
    rel = path.relative_to(ROOT)
    if any(part in SKIP_DIRS for part in rel.parts):
        return False
    if path.name in SKIP_NAMES or path.suffix in {".pyc", ".pyo"}:
        return False
    return True


def main() -> None:
    files = [path for path in ROOT.rglob("*") if path.is_file() and include(path)]
    if not (ROOT / "console.py").is_file() or not (ROOT / "start.cmd").is_file():
        raise SystemExit("console.py or start.cmd is missing")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(OUT, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            arcname = f"{PREFIX}/{path.relative_to(ROOT).as_posix()}"
            archive.write(path, arcname)
    with zipfile.ZipFile(OUT) as archive:
        bad = archive.testzip()
        names = archive.namelist()
    if bad:
        raise SystemExit(f"zip test failed: {bad}")
    needed = {
        f"{PREFIX}/console.py",
        f"{PREFIX}/start.cmd",
        f"{PREFIX}/start.command",
        f"{PREFIX}/static/index.html",
    }
    missing = needed - set(names)
    if missing:
        raise SystemExit("missing " + ", ".join(sorted(missing)))
    print(f"{OUT} ({OUT.stat().st_size} bytes, {len(names)} files)")


if __name__ == "__main__":
    main()
