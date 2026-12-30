from __future__ import annotations

import os

import pytest

os.environ["BEACON_PORTS"] = "sim"  # no test ever talks to real hardware


@pytest.fixture(autouse=True)
def own_world(tmp_path, monkeypatch):
    """Every test gets its own runtime directory and configuration."""
    monkeypatch.setenv("BEACON_RUNTIME_DIR", str(tmp_path / "run"))
    monkeypatch.setenv("BEACON_CONFIG", str(tmp_path / "config" / "config.toml"))
    (tmp_path / "config").mkdir()
    return tmp_path


@pytest.fixture
def board():
    """One virtual board after its start show, a computer attached, driven by hand."""
    from ze_beacon.sim import SimBoard

    b = SimBoard("0123456789ABCDEF01234567")
    b.run(6000)
    b.output()
    return b
