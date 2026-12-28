"""后台配置的模型只允许公网 HTTPS。解析后固定地址，保留原 Host 与 TLS 主机名。"""
import asyncio
from ipaddress import IPv6Address, ip_address
import socket

import httpx


def _public(ip):
    if not ip.is_global or ip.is_multicast or ip.is_reserved:
        return False
    # Python 3.12 classifies deprecated IPv6 site-local addresses as global.
    return not isinstance(ip, IPv6Address) or not (ip.is_site_local or ip.ipv4_mapped or ip.scope_id)


class ModelTransport(httpx.AsyncHTTPTransport):
    async def handle_async_request(self, request):
        response = await super().handle_async_request(request)
        # HTTPX logs the reason at INFO. Use the standard phrase for this status.
        response.extensions.pop("reason_phrase", None)
        return response


class ProviderTransport(ModelTransport):
    async def handle_async_request(self, request):
        name = request.url.raw_host.decode("ascii")
        try:
            addresses = await asyncio.get_running_loop().getaddrinfo(
                name, 443, type=socket.SOCK_STREAM)
            ips = [ip_address(a[4][0]) for a in addresses]
        except (OSError, ValueError, UnicodeError):
            raise httpx.ConnectError("供应商域名解析失败") from None
        if not ips or not all(map(_public, ips)):
            raise httpx.ConnectError("仅允许公网服务地址")
        request.extensions["sni_hostname"] = name
        request.url = request.url.copy_with(host=str(ips[0]))
        return await super().handle_async_request(request)
