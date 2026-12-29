import json
import os
import tempfile
from pathlib import Path

from cloudstation.drill import run


def receipt_path(root, directory):
    root = root.resolve(strict=True)
    directory = directory.absolute()
    scratch = root / ".scratch"
    if (
        directory.resolve() != directory
        or directory == root
        or not directory.is_relative_to(root)
        or scratch.resolve() != scratch
    ):
        raise ValueError("redirected or external receipt path")
    directory.mkdir(exist_ok=True, parents=True)
    path = directory / "runtime.json"
    if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
        raise ValueError("unsafe receipt file")
    return path


def write_receipt(path, data):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temp:
        temp.write(data + "\n")
        temp.flush()
        os.fsync(temp.fileno())
    try:
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    path = receipt_path(root, Path(os.environ.get("PROJECT100_EVIDENCE_DIR", root / "evidence")))
    result = run(root)
    data = json.dumps(result, indent=2)
    write_receipt(path, data)
    print(data)
    raise SystemExit(0 if result["status"] == "PASS" else 1)
