from __future__ import annotations

import os
import asyncio
import ipaddress
import socket

import uvicorn

from mars_api.main import PROJECT_ROOT, load_api_environment


def open_listener(host: str, port: int) -> socket.socket:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind((host, port))
    listener.listen(2048)
    listener.setblocking(False)
    return listener


def main() -> None:
    load_api_environment(PROJECT_ROOT)
    local_host = os.getenv("MARS_API_HOST", "127.0.0.1").strip() or "127.0.0.1"
    port = int(os.getenv("MARS_API_PORT", "8000"))
    if not ipaddress.ip_address(local_host).is_loopback:
        raise ValueError("MARS_API_HOST must remain a loopback address; use MARS_REMOTE_API_HOST for Tailscale.")

    remote_host = os.getenv("MARS_REMOTE_API_HOST", "").strip()
    if not remote_host:
        uvicorn.run(
            "mars_api.main:app",
            host=local_host,
            port=port,
            reload=True,
            reload_dirs=[str(PROJECT_ROOT / "apps" / "api" / "src")],
        )
        return

    remote_ip = ipaddress.ip_address(remote_host)
    tailscale_range = ipaddress.ip_network("100.64.0.0/10")
    if remote_ip not in tailscale_range:
        raise ValueError("MARS_REMOTE_API_HOST must be the Mac's Tailscale IPv4 address in 100.64.0.0/10.")
    if not os.getenv("MARS_REMOTE_API_TOKEN", "").strip():
        raise ValueError("Set MARS_REMOTE_API_TOKEN before enabling the Tailscale listener.")

    listeners: list[socket.socket] = []
    try:
        listeners.append(open_listener(local_host, port))
        listeners.append(open_listener(remote_host, port))
        server = uvicorn.Server(uvicorn.Config("mars_api.main:app", host=local_host, port=port))
        asyncio.run(server.serve(sockets=listeners))
    finally:
        for listener in listeners:
            listener.close()


if __name__ == "__main__":
    main()
