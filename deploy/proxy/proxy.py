import ipaddress
from dataclasses import dataclass
from urllib.parse import urlparse, urljoin


_LAN4 = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
)
_VPN4 = ipaddress.ip_network("100.64.0.0/10")
_LAN6 = ipaddress.ip_network("fc00::/7")
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def _unwrap(ip: ipaddress.IPv4Address | ipaddress.IPv6Address):
    """IPv4 hidden inside IPv6 is checked as that IPv4 address."""
    if ip.version == 6 and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    if ip.version == 6 and ip in _NAT64:
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return ip


def why_blocked(address: str) -> str | None:
    """None when address is public. Otherwise the reason it is refused."""
    try:
        ip = _unwrap(ipaddress.ip_address(address))
    except ValueError:
        raise ValueError(f"not an address: {address!r}") from None
    if ip.is_loopback:
        return "loopback"
    if ip.is_unspecified:
        return "unspecified"
    if ip.version == 4 and ip in _VPN4:
        return "VPN"
    lan = _LAN4 if ip.version == 4 else (_LAN6,)
    if any(ip in net for net in lan):
        return "LAN"
    if ip.is_link_local:
        return "link-local"
    if ip.is_multicast:
        return "multicast"
    if not ip.is_global:
        return "not public"
    return None


@dataclass(frozen=True)
class Target:
    host: str
    ip: str
    port: int


class Refused(ValueError):
    """The URL is not one an internet job may open. The text is the reason."""


def check_url(url: str, resolve) -> Target:
    """Pin url to one checked address, or raise Refused."""
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise Refused("not a url")
    port = parts.port if parts.port is not None else (443 if parts.scheme == "https" else 80)
    if port not in (80, 443):
        raise Refused("port")
    host = parts.hostname
    try:
        ipaddress.ip_address(host)
        addresses = [host]
    except ValueError:
        try:
            addresses = list(resolve(host))
        except OSError:
            raise Refused("no address") from None
    if not addresses:
        raise Refused("no address")
    for address in addresses:
        if reason := why_blocked(address):
            raise Refused(reason)
    return Target(host, addresses[0], port)
_REDIRECTS = {301, 302, 303, 307, 308}


def fetch_following(url, fetch, resolve, max_hops=5):
    """Check every hop, then fetch it. A redirect is checked again before the next fetch."""
    for hop in range(max_hops + 1):
        target = check_url(url, resolve)
        status, location, body = fetch(target, url)
        if status not in _REDIRECTS:
            return url, status, body
        if hop == max_hops:
            raise Refused("too many redirects")
        url = urljoin(url, location)
    raise Refused("too many redirects")