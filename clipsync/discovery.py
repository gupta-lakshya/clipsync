"""Advertise <hostname>.local over mDNS so the iPhone survives DHCP IP changes."""
import socket

from zeroconf import IPVersion, ServiceInfo, Zeroconf


class Advertiser:
    def __init__(self, hostname: str, ip: str, port: int):
        self.zc = Zeroconf(ip_version=IPVersion.V4Only)
        self.info = ServiceInfo(
            "_http._tcp.local.",
            "ClipSync._http._tcp.local.",
            addresses=[socket.inet_aton(ip)],
            port=port,
            properties={"path": "/ping"},
            server=f"{hostname}.local.",
        )

    def start(self) -> None:
        self.zc.register_service(self.info, allow_name_change=True)

    def stop(self) -> None:
        try:
            self.zc.unregister_service(self.info)
        finally:
            self.zc.close()
