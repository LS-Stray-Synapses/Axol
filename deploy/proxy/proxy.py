import ipaddress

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