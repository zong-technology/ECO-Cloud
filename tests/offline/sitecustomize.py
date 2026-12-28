"""Restrict Python test processes to loopback and local sockets."""
import ipaddress
import sys


def loopback_only(event, args):
    if event in {"socket.connect", "socket.bind", "socket.sendto"}:
        address = args[-1]
        if not isinstance(address, tuple):
            return
        host = address[0]
    elif event in {"socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"}:
        host = args[0]
    else:
        return
    if host in ("localhost", b"localhost", None):
        return
    try:
        if ipaddress.ip_address(host).is_loopback:
            return
    except ValueError:
        pass
    raise PermissionError("offline tests require loopback")


sys.addaudithook(loopback_only)
