import pytest

from deploy.proxy.proxy import Refused, Target, check_url, fetch_following, why_blocked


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