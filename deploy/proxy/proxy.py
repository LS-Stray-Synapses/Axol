import ipaddress
from dataclasses import dataclass
from urllib.parse import urlparse, urljoin
import asyncio
import socket

MAX_HEAD = 8192
CHUNK = 65536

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


class BadRequest(ValueError):
    """The head is not a request we can read. Answer 400."""


class NotAllowed(ValueError):
    """A real request, but not CONNECT. Answer 405."""


async def read_head(reader: asyncio.StreamReader, limit: int = MAX_HEAD) -> bytes | None:
    head = b""
    while not head.endswith(b"\r\n\r\n"):
        try:
            line = await reader.readline()
        except ValueError:
            return None
        if not line:
            return None
        head += line
        if len(head) > limit:
            return None
    return head


async def reply(writer: asyncio.StreamWriter, status: str) -> None:
    writer.write(f"HTTP/1.1 {status}\r\n\r\n".encode())
    await writer.drain()


def parse_connect(head: bytes) -> tuple[str, int]:
    try:
        line = head.split(b"\r\n", 1)[0].decode("ascii")
    except UnicodeDecodeError:
        raise BadRequest("not ASCII")
    parts = line.split(" ")
    if len(parts) != 3 or not parts[2].startswith("HTTP/1."):
        raise BadRequest("not a request line")
    method, target, _version = parts
    if method != "CONNECT":
        raise NotAllowed(method)
    host, colon, port = target.rpartition(":")
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    if not colon or not host or not port.isdigit():
        raise BadRequest("the target must be host:port")
    number = int(port)
    if not 1 <= number <= 65535:
        raise BadRequest(f"no such port: {number}")
    return host, number


async def _pump(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
    try:
        while chunk := await src.read(CHUNK):
            dst.write(chunk)
            await dst.drain()
    finally:
        dst.close()


async def tunnel(client_reader, client_writer, target_reader, target_writer) -> None:
    copies = [
        asyncio.create_task(_pump(client_reader, target_writer)),
        asyncio.create_task(_pump(target_reader, client_writer)),
    ]
    try:
        await asyncio.wait(copies, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for copy in copies:
            copy.cancel()
        await asyncio.gather(*copies, return_exceptions=True)
        client_writer.close()
        target_writer.close()


async def handle(reader, writer, check, connect, head_seconds: float = 10) -> None:
    try:
        try:
            async with asyncio.timeout(head_seconds):
                head = await read_head(reader)
        except TimeoutError:
            return
        if head is None:
            return await reply(writer, "400 Bad Request")
        try:
            host, port = parse_connect(head)
        except NotAllowed:
            return await reply(writer, "405 Method Not Allowed")
        except BadRequest:
            return await reply(writer, "400 Bad Request")
        try:
            ip, connect_port = check(host, port)
        except Refused:
            return await reply(writer, "403 Forbidden")
        try:
            target_reader, target_writer = await connect(ip, connect_port)
        except OSError:
            return await reply(writer, "502 Bad Gateway")
        await reply(writer, "200 Connection Established")
        await tunnel(reader, writer, target_reader, target_writer)
    except ConnectionError:
        pass
    finally:
        writer.close()


def _addresses(host: str) -> list[str]:
    try:
        ipaddress.ip_address(host)
        return [host]
    except ValueError:
        found = []
        for info in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM):
            ip = info[4][0]
            if ip not in found:
                found.append(ip)
        return found


def live_check(host: str, port: int):
    if port not in (80, 443):
        print(f"job=- host={host} port={port} refused port", flush=True)
        raise Refused("port")
    try:
        addresses = _addresses(host)
    except OSError:
        print(f"job=- host={host} port={port} refused no address", flush=True)
        raise Refused("no address") from None
    if not addresses:
        raise Refused("no address")
    for address in addresses:
        if reason := why_blocked(address):
            print(f"job=- host={host} port={port} refused {reason}", flush=True)
            raise Refused(reason)
    print(f"job=- host={host} port={port} allowed", flush=True)
    return addresses[0], port


async def _main() -> None:
    async def on_client(reader, writer):
        await handle(reader, writer, live_check, asyncio.open_connection)

    server = await asyncio.start_server(on_client, "0.0.0.0", 3128)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(_main())