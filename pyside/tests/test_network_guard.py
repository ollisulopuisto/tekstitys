import socket
import urllib.request

import pytest


def test_an_outside_address_is_refused_and_noted(no_network):
    with pytest.raises(OSError, match="example.com"):
        urllib.request.urlopen("https://example.com/", timeout=5)
    with pytest.raises(OSError, match="192.0.2.1"), socket.socket() as s:
        s.connect(("192.0.2.1", 80))
    assert no_network == ["example.com", "192.0.2.1"]
    no_network.clear()  # or this test would fail, as any other should


def test_a_server_of_the_tests_own_is_reached(no_network):
    with socket.create_server(("127.0.0.1", 0)) as server:
        with socket.create_connection(server.getsockname(), timeout=5):
            pass
    assert no_network == []
