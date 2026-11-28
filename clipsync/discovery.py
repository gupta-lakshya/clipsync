"""Advertise <hostname>.local over mDNS so the iPhone survives DHCP IP changes."""
import socket

from zeroconf import IPVersion, ServiceInfo, Zeroconf


class Advertiser:
    def __init__(self, hostname: str, ip: str, port: int):
        self.hostname, self.port = hostname, port
        self.zc = Zeroconf(ip_version=IPVersion.V4Only)
        self.info = self._info(ip)

    def _info(self, ip: str) -> ServiceInfo:
        return ServiceInfo(
            "_http._tcp.local.",
            "ClipSync._http._tcp.local.",
            addresses=[socket.inet_aton(ip)],
            port=self.port,
            properties={"path": "/ping"},
            server=f"{self.hostname}.local.",
        )

    def start(self) -> None:
        self.zc.register_service(self.info, allow_name_change=True)

    def update(self, ip: str) -> None:
        """Network changed: re-announce on the new address."""
        self.zc.unregister_service(self.info)
        self.zc.close()
        self.zc = Zeroconf(ip_version=IPVersion.V4Only)  # rebind to the new interfaces
        self.info = self._info(ip)
        self.start()

    def stop(self) -> None:
        try:
            self.zc.unregister_service(self.info)
        finally:
            self.zc.close()
