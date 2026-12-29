"""Run the exact path policy used by the standalone demonstration."""

import json
import os

import pytest

from scripts.demo import receipt_path, write_receipt


def test_safe_replacement(tmp_path):
    path = receipt_path(tmp_path, tmp_path / "evidence")
    write_receipt(path, '{"pass":true}')
    assert json.loads(path.read_text()) == {"pass": True}
    assert list(path.parent.iterdir()) == [path]


@pytest.mark.parametrize("kind", ["parent", "file", "hardlink", "scratch", "external"])
def test_refuse_redirected_receipt(tmp_path, kind):
    root = tmp_path / "repo"
    root.mkdir()
    target = tmp_path / "sentinel"
    target.write_text("preserve")
    directory = root / "evidence"
    if kind == "parent":
        directory.symlink_to(tmp_path, target_is_directory=True)
    elif kind == "scratch":
        (root / ".scratch").symlink_to(tmp_path, target_is_directory=True)
    elif kind == "external":
        directory = tmp_path
    else:
        directory.mkdir()
        if kind == "file":
            (directory / "runtime.json").symlink_to(target)
        else:
            os.link(target, directory / "runtime.json")
    with pytest.raises(ValueError):
        receipt_path(root, directory)
    assert target.read_text() == "preserve"
