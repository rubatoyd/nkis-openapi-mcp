from __future__ import annotations

from pathlib import Path

import pytest

from nkis_mcp import config

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FAKE_KEY = "fake+key/for=tests"


@pytest.fixture
def fx():
    """2026-12-28 에 받은 진짜 응답(인증키는 응답에 실리지 않는다)."""
    return lambda name: (FIXTURES / name).read_bytes()


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    """실제 키를 읽거나 망으로 나가는 일이 없게 한다."""
    import requests
    monkeypatch.setenv(config.KEY_ENV, FAKE_KEY)
    monkeypatch.setattr(config, "_registry_key", lambda: None)

    def no_network(*_a, **_k):
        raise AssertionError("오프라인 시험이 망으로 나가려 했다")
    monkeypatch.setattr(requests.Session, "get", no_network)
