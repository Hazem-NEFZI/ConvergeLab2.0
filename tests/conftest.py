import json
import os
import shutil

import pytest

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "calculix")
HAS_CCX = shutil.which("ccx") is not None


def pytest_collection_modifyitems(config, items):
    if HAS_CCX:
        return
    skip = pytest.mark.skip(reason="CalculiX executable 'ccx' not found")
    for item in items:
        if "solver" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def fixture_dir():
    def get(name):
        return os.path.join(FIX, name)
    return get


@pytest.fixture
def copy_fixture(tmp_path):
    """Writable copy of a fixture directory (fixtures themselves are never modified)."""
    def cp(name):
        dst = tmp_path / name
        shutil.copytree(os.path.join(FIX, name), dst)
        for p in dst.iterdir():
            os.chmod(p, 0o644)
        return str(dst)
    return cp


def load_ctx(name):
    return json.load(open(os.path.join(FIX, name, "verification_context.json")))
