import pytest

from deploy.proxy.proxy import why_blocked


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