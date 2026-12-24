import pytest
import asyncio

from deploy.proxy.proxy import (
    Refused, Target, check_url, fetch_following, handle, tunnel, why_blocked,
)

HEAD = "CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n"


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, timeout=5))


class Echo:
    async def __call__(self, reader, writer):
        writer.write(await reader.read(64))
        await writer.drain()
        writer.close()


async def serve(handler):
    server = await asyncio.start_server(handler, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


async def ask(port, raw: bytes):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(raw)
    await writer.drain()
    status = await asyncio.wait_for(reader.readline(), 3)
    if status:
        await reader.readline()
    return status.decode(), reader, writer


def test_connect_tunnels_to_the_pinned_address():
    async def go():
        echo_server, echo_port = await serve(Echo())
        seen = []

        async def connect(host, port):
            seen.append((host, port))
            return await asyncio.open_connection(host, port)

        def check(host, port):
            return ("127.0.0.1", echo_port)

        async def on_client(reader, writer):
            await handle(reader, writer, check, connect)

        proxy, proxy_port = await serve(on_client)
        try:
            status, reader, writer = await ask(
                proxy_port, HEAD.format(target="example.com:443").encode())
            writer.write(b"ping")
            await writer.drain()
            back = await asyncio.wait_for(reader.read(4), 3)
            writer.close()
            return status, back, seen, echo_port
        finally:
            proxy.close()
            echo_server.close()
            await proxy.wait_closed()
            await echo_server.wait_closed()

    status, back, seen, echo_port = run(go())
    assert status.startswith("HTTP/1.1 200")
    assert back == b"ping"
    assert seen == [("127.0.0.1", echo_port)]


def test_a_refusal_makes_no_connection():
    async def go():
        seen = []

        async def connect(host, port):
            seen.append((host, port))

        def check(host, port):
            raise Refused("loopback")

        async def on_client(reader, writer):
            await handle(reader, writer, check, connect)

        proxy, proxy_port = await serve(on_client)
        try:
            status, _, writer = await ask(
                proxy_port, HEAD.format(target="example.com:443").encode())
            writer.close()
            return status, seen
        finally:
            proxy.close()
            await proxy.wait_closed()

    status, seen = run(go())
    assert status.startswith("HTTP/1.1 403")
    assert seen == []


def test_a_plain_get_is_405():
    async def go():
        def check(host, port):
            raise AssertionError("check should not run")

        async def connect(host, port):
            raise AssertionError("connect should not run")

        async def on_client(reader, writer):
            await handle(reader, writer, check, connect)

        proxy, proxy_port = await serve(on_client)
        try:
            status, _, writer = await ask(
                proxy_port, b"GET http://example.com/ HTTP/1.1\r\nHost: example.com\r\n\r\n")
            writer.close()
            return status
        finally:
            proxy.close()
            await proxy.wait_closed()

    assert run(go()).startswith("HTTP/1.1 405")


def test_a_huge_head_is_400():
    async def go():
        def check(host, port):
            raise AssertionError("check should not run")

        async def connect(host, port):
            raise AssertionError("connect should not run")

        async def on_client(reader, writer):
            await handle(reader, writer, check, connect)

        proxy, proxy_port = await serve(on_client)
        raw = b"CONNECT example.com:443 HTTP/1.1\r\n" + (b"X-Padding: " + b"a" * 100 + b"\r\n") * 100
        try:
            status, _, writer = await ask(proxy_port, raw)
            writer.close()
            return status
        finally:
            proxy.close()
            await proxy.wait_closed()

    assert run(go()).startswith("HTTP/1.1 400")


def test_a_slow_head_hangs_up():
    async def go():
        def check(host, port):
            raise AssertionError("check should not run")

        async def connect(host, port):
            raise AssertionError("connect should not run")

        async def on_client(reader, writer):
            await handle(reader, writer, check, connect, head_seconds=0.2)

        proxy, proxy_port = await serve(on_client)
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", proxy_port)
            data = await asyncio.wait_for(reader.read(), 3)
            writer.close()
            return data
        finally:
            proxy.close()
            await proxy.wait_closed()

    assert run(go()) == b""


class _Reset:
    async def read(self, n=-1):
        raise ConnectionResetError("the other side hung up")


class _Silent:
    async def read(self, n=-1):
        await asyncio.Event().wait()


class _Writer:
    def __init__(self):
        self.closed = False

    def write(self, data):
        pass

    async def drain(self):
        pass

    def close(self):
        self.closed = True


def test_a_tunnel_reads_a_broken_pipe():
    async def go():
        unread = []
        asyncio.get_running_loop().set_exception_handler(
            lambda _loop, context: unread.append(context.get("message", "")))
        client, target = _Writer(), _Writer()
        await tunnel(_Reset(), target, _Silent(), client)
        still = asyncio.all_tasks() - {asyncio.current_task()}
        return unread, still, client.closed, target.closed

    unread, still, client_closed, target_closed = run(go())
    assert unread == []
    assert not still
    assert client_closed and target_closed

    
def test_a_public_address_is_allowed():
    assert why_blocked("1.1.1.1") is None
    assert why_blocked("2606:4700:4700::1111") is None


@pytest.mark.parametrize("address, reason", [
    ("127.0.0.1", "loopback"),
    ("0.0.0.0", "unspecified"),
    ("100.64.0.1", "VPN"),
    ("192.168.1.1", "LAN"),
    ("10.1.1.1", "LAN"),
    ("172.16.0.1", "LAN"),
    ("169.254.169.254", "link-local"),
    ("224.0.0.1", "multicast"),
    ("192.0.2.1", "not public"),
])
def test_private_ranges_name_their_reason(address, reason):
    assert why_blocked(address) == reason


def test_mapped_and_nat64_loopback_are_loopback():
    assert why_blocked("::ffff:127.0.0.1") == "loopback"
    assert why_blocked("64:ff9b::7f00:1") == "loopback"


def test_a_name_is_not_an_address():
    with pytest.raises(ValueError):
        why_blocked("localhost")


def resolver(table):
    def resolve(host):
        if host not in table:
            raise OSError(host)
        return table[host]
    return resolve


def test_a_public_name_is_pinned_to_its_address():
    target = check_url("https://example.com", resolver({"example.com": ["1.1.1.1"]}))
    assert target == Target("example.com", "1.1.1.1", 443)


def test_one_private_address_refuses_the_name():
    with pytest.raises(Refused, match="loopback"):
        check_url("https://example.com", resolver({"example.com": ["1.1.1.1", "127.0.0.1"]}))


def test_a_high_port_is_refused():
    with pytest.raises(Refused, match="port"):
        check_url("https://example.com:8443/", resolver({"example.com": ["1.1.1.1"]}))


def test_a_redirect_to_loopback_is_refused_on_the_second_hop():
    calls = []

    def fetch(target, url):
        calls.append(url)
        return (301, "https://127.0.0.1/", b"")

    with pytest.raises(Refused, match="loopback"):
        fetch_following("https://example.com/", fetch, resolver({"example.com": ["1.1.1.1"]}))
    assert calls == ["https://example.com/"]


def test_too_many_redirects_are_refused():
    def fetch(target, url):
        return (301, "https://example.com/next", b"")

    with pytest.raises(Refused, match="too many redirects"):
        fetch_following("https://example.com/", fetch, resolver({"example.com": ["1.1.1.1"]}))