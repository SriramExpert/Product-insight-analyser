import socket

import pytest

from insights.core.models import Brief
from insights.core.settings import ROOT, Settings, read_config


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    original_connect = socket.socket.connect

    def local_event_loop_only(sock, address):
        # Windows asyncio implements socketpair using a loopback connection.
        if isinstance(address, tuple) and address[0] in {"127.0.0.1", "::1"}:
            return original_connect(sock, address)
        raise AssertionError("Live network access is forbidden in tests")

    def blocked(*args, **kwargs):
        raise AssertionError("Live network access is forbidden in tests")

    monkeypatch.setattr(socket.socket, "connect", local_event_loop_only)
    monkeypatch.setattr(socket, "create_connection", blocked)


@pytest.fixture
def settings(tmp_path):
    return Settings(_env_file=None, data_dir=tmp_path / "data", reports_dir=tmp_path / "reports")


@pytest.fixture
def brief():
    return Brief.model_validate(read_config(ROOT / "config/briefs/dental_ai_receptionist_us.yaml"))
