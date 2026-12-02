import socket
import ipaddress
import logging
from typing import Tuple
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

# Disallowed IP networks (RFC 1918, Loopback, Link-Local/AWS Metadata, Multicast)
BLOCKED_NETWORKS = [
    ipaddress.ip_network("127.0.0.0/8"),      # Loopback
    ipaddress.ip_network("10.0.0.0/8"),       # Private RFC 1918
    ipaddress.ip_network("172.16.0.0/12"),    # Private RFC 1918
    ipaddress.ip_network("192.168.0.0/16"),   # Private RFC 1918
    ipaddress.ip_network("169.254.0.0/16"),   # Link-Local & AWS/Cloud Metadata (169.254.169.254)
    ipaddress.ip_network("0.0.0.0/8"),        # This host on this network
    ipaddress.ip_network("224.0.0.0/4"),      # Multicast
    ipaddress.ip_network("240.0.0.0/4"),      # Reserved
    ipaddress.ip_network("::1/128"),          # IPv6 loopback
    ipaddress.ip_network("fe80::/10"),        # IPv6 link-local
    ipaddress.ip_network("fc00::/7")          # IPv6 unique local
]

class SSRFProtector:
    """Defensive DNS-resolving SSRF firewall protecting high-throughput crawlers
    from accessing internal services, loopback interfaces, or cloud metadata endpoints.
    """

    @classmethod
    def is_safe_url(cls, url: str) -> Tuple[bool, str]:
        """Resolves the hostname of a URL to verify it does not point to internal or private IP space."""
        if not url:
            return False, "Empty URL provided"

        try:
            parsed = urlparse(url)
            if parsed.scheme not in ("http", "https"):
                return False, f"Unsupported URL scheme: {parsed.scheme}"

            hostname = parsed.hostname
            if not hostname:
                return False, "URL missing hostname"

            # Check for direct localhost / metadata strings
            if hostname.lower() in ("localhost", "127.0.0.1", "::1", "metadata.google.internal"):
                return False, f"Direct loopback/metadata host blocked: {hostname}"

            # Resolve DNS to all associated IP addresses
            try:
                addr_info = socket.getaddrinfo(hostname, None)
            except socket.gaierror as e:
                return False, f"DNS resolution failed for {hostname}: {e}"

            for info in addr_info:
                ip_str = info[4][0]
                ip_obj = ipaddress.ip_address(ip_str)

                # Check if IP falls within any blocked network
                for net in BLOCKED_NETWORKS:
                    if ip_obj in net:
                        logger.warning(f"SSRF Shield Blocked {url} -> Resolved to {ip_str} in {net}")
                        return False, f"URL resolves to disallowed private/internal IP: {ip_str}"

            return True, "Safe public URL"

        except Exception as e:
            logger.error(f"SSRF evaluation error on {url}: {e}")
            return False, f"SSRF evaluation error: {str(e)}"
