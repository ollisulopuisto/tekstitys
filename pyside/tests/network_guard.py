"""No test talks to the network: a real service is slow, changes its answers, and
should not be sent what a test types. Servers a test runs itself are fine."""

import ipaddress
import socket


def is_local(address) -> bool:
    """Whether a socket address is this machine (or not an internet address)."""
    if not isinstance(address, tuple):
        return True  # a Unix socket
    host = address[0]
    if host in ("", "localhost"):
        return True
    try:
        return ipaddress.ip_address(host.split("%")[0]).is_loopback
    except ValueError:
        return False


def block(monkeypatch) -> list[str]:
    """Refuse outside addresses, and return a list that collects them: the code
    under test may well catch the refusal, so the test is failed from the list."""
    # Through a proxy on this machine every address would look local.
    for name in ("http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.upper(), raising=False)
    tried: list[str] = []
    connect, getaddrinfo = socket.socket.connect, socket.getaddrinfo

    def refuse(host):
        tried.append(str(host))
        raise OSError(f"a test tried to reach {host}")

    def guarded_connect(self, address):
        if not is_local(address):
            refuse(address[0])
        return connect(self, address)

    def guarded_lookup(host, *args, **kwargs):
        name = host.decode() if isinstance(host, bytes) else host
        if name and not is_local((name, 0)):
            refuse(name)
        return getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket, "getaddrinfo", guarded_lookup)
    return tried
