#!/usr/bin/env python3
"""Pack the HD1910 policy directories that this tree can actually prove.

The onnx weights live under firmware/policies/<slot>/ and are gitignored.
Each file's sha256 is the model id used on the robot. The contract and
manifest stay in packaging/models/<id>/. kick_right is omitted when its
weight file is not on this machine.
"""
import hashlib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "deploy2tf" / "Microduck-R18-models.zip"
WEIGHTS = {
    "1cbf8730eadd75a5704332c9f3c10f60": ROOT / "policies" / "walk" / "policy.onnx",
    "1c94934c6421ec72ed48079cea749668": ROOT / "policies" / "sitstand" / "policy.onnx",
    "b14e3a8b56ddbb8d2d831e727774a168": ROOT / "policies" / "ground_pick" / "policy.onnx",
    "ee0376c927044cdece056ba1d3e6eac7": ROOT / "policies" / "kick_left" / "policy.onnx",
    "59e15d7b04d0c40e9b11b8a70bdecae6": ROOT / "policies" / "roulade" / "policy.onnx",
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    missing = [str(path) for path in WEIGHTS.values() if not path.is_file()]
    if missing:
        raise SystemExit("缺少权重：\n" + "\n".join(missing))
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(OUTPUT, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for ident, weight in WEIGHTS.items():
            digest = sha256(weight)
            if not digest.startswith(ident):
                raise SystemExit(f"{weight} 的 sha256 不是 {ident}：{digest}")
            model = ROOT / "packaging" / "models" / ident
            contract = model / "deployment-contract.json"
            manifest = model / "manifest.json"
            if not contract.is_file() or not manifest.is_file():
                raise SystemExit(f"{model} 缺少合同或清单")
            for path in sorted(model.rglob("*")):
                if path.is_file() and path.name != "policy.onnx":
                    archive.write(path, Path("models") / ident / path.relative_to(model))
            archive.write(weight, Path("models") / ident / "policy.onnx")
    print(OUTPUT)
    print(f"{OUTPUT.stat().st_size} bytes, {len(WEIGHTS)} models")


if __name__ == "__main__":
    main()
