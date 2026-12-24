"""后台配置的模型只允许公网 HTTPS。解析后固定地址，保留原 Host 与 TLS 主机名。"""
import asyncio
from ipaddress import ip_address
import socket

import httpx


class ProviderTransport(httpx.AsyncHTTPTransport):
    async def handle_async_request(self, request):
        name = request.url.raw_host.decode("ascii")
        try:
            addresses = await asyncio.get_running_loop().getaddrinfo(
                name, 443, type=socket.SOCK_STREAM)
            ips = [ip_address(a[4][0]) for a in addresses]
        except (OSError, ValueError, UnicodeError):
            raise httpx.ConnectError("供应商域名解析失败") from None
        if not ips or any(not ip.is_global or ip.is_multicast or ip.is_reserved
                          or getattr(ip,"ipv4_mapped",None) for ip in ips):
            raise httpx.ConnectError("仅允许公网服务地址")
        request.extensions["sni_hostname"] = name
        request.url = request.url.copy_with(host=str(ips[0]))
        return await super().handle_async_request(request)
