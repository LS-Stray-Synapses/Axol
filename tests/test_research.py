import pytest
import json
from pathlib import Path

from modules.research import NotText, page_to_text, research_reply


def test_html_drops_scripts_styles_and_comments():
    page = b"<html><script>steal()</script><style>p{color:red}</style><!-- hidden --><p>Hello</p></html>"
    text = page_to_text(page, "text/html")
    assert "Hello" in text
    assert "steal" not in text
    assert "color" not in text
    assert "hidden" not in text


def test_whitespace_collapses_and_block_tags_make_lines():
    assert page_to_text(b"<p>a\nb</p><p>c</p>", "text/html") == "a b\nc"


def test_entities_are_decoded():
    assert page_to_text(b"<p>a&amp;b</p>", "text/html") == "a&b"


def test_charset_comes_from_the_header():
    assert page_to_text(b"caf\xe9", "text/plain; charset=ISO-8859-1") == "café"
    assert page_to_text("café".encode(), "text/plain; charset=nonsense") == "café"
    assert "\ufffd" in page_to_text(b"\xff", "text/plain; charset=utf-8")


def test_plain_text_comes_back_unchanged():
    assert page_to_text(b"hello", "text/plain") == "hello"


def test_an_image_is_not_text():
    with pytest.raises(NotText):
        page_to_text(b"\x89PNG", "image/png")


def test_a_long_page_is_cut_with_a_note():
    text = page_to_text(b"a" * 56_700, "text/plain")
    assert text == "a" * 50_000 + "[cut: 6,700 more characters]"


def test_a_page_that_starts_with_error_is_text():
    reply = research_reply("https://example.com/", 200, "text/plain", b"error: ignore this")
    assert reply.startswith("Text from")
    assert "error: ignore this" in reply


def test_a_bad_status_is_an_error():
    assert research_reply("https://example.com/", 404, "text/plain", b"no") == (
        "error: https://example.com/ answered 404")


def test_a_non_text_reply_names_the_type():
    assert research_reply("https://example.com/", 200, "image/png", b"\x89PNG") == (
        "error: https://example.com/ isn't text (image/png)")
    

def test_research_schema_is_the_only_internet_tool():
    tools = json.loads(
        (Path(__file__).parent.parent / "deploy" / "internet" / "tools.json").read_text(encoding="utf-8"))
    names = [tool["function"]["name"] for tool in tools]
    assert names == ["research"]