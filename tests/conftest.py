"""Prevent subprocesses from discovering a user's saved library selection."""

import pytest


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("LITMIND_CONFIG_DIR", str(tmp_path / "test-config"))
    monkeypatch.setenv("LITMIND_HOME", str(tmp_path / "unconfigured"))
