"""The version manifest is part of the trusted, reviewed package."""

import hashlib
import json
from pathlib import Path

PINS = {
    "catalog-1.json": "23ecb073f7c85b9357e608dfef939f23dc5298e1ec28f5688b310d683cd2b30b",
    "catalog-2.json": "cf992e1a5367917786e29960e3104e6f2062c1cb59d8f11e0fe2b90996729667",
    "forecast-1.json": "02cb757559ad8a8898901c644188f040b0b5e1c6e634a4cd6b76709978be4056",
    "forecast-2.json": "74a3fc83bf30c1a698ad0a6f89bbe1f35ec2c2f9dbbf8e106f4202493f917a39",
}
APPS = ("catalog", "forecast")


def artifact(app, version):
    if app not in APPS or type(version) is not int or version not in (1, 2):
        raise ValueError("unknown version")
    name = f"{app}-{version}.json"
    path = Path(__file__).resolve().parent / "data" / name
    if path.is_symlink() or path.parent.is_symlink() or path.stat().st_size > 1024:
        raise ValueError("invalid asset path")
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != PINS[name]:
        raise ValueError("artifact hash mismatch")
    item = json.loads(data)
    if (
        set(item) != {"app", "version", "route", "entries"}
        or item["app"] != app
        or item["version"] != version
        or item["route"] != "/sample"
        or not isinstance(item["entries"], list)
        or not 1 <= len(item["entries"]) <= 5
        or not all(isinstance(x, str) and 1 <= len(x) <= 32 for x in item["entries"])
    ):
        raise ValueError("invalid manifest")
    return item | dict(sha256=digest)
