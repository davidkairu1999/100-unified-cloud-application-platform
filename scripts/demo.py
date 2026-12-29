import json
import os
from pathlib import Path

from cloudstation.drill import run

if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    output = Path(os.environ.get("PROJECT100_EVIDENCE_DIR", root / "evidence"))
    output.mkdir(exist_ok=True, parents=True)
    data = json.dumps(run(root), indent=2)
    (output / "runtime.json").write_text(data + "\n")
    print(data)
