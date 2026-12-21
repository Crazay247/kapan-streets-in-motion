import pytest

from library.render import render_markdown

def test_raw_html_is_removed():
    html = render_markdown("# Title\n\n<script>alert(1)</script>\n\nHello **world**")
    assert "<script" not in html.lower()
    assert "alert(1)" not in html
    assert "<h1>Title</h1>" in html and "<strong>world</strong>" in html

def test_dangerous_links_are_dropped():
    html = render_markdown("[x](javascript:alert(1)) [ok](https://example.org)")
    assert "javascript:" not in html
    assert 'href="https://example.org"' in html

def test_tables_and_code_survive():
    html = render_markdown("| a | b |\n|---|---|\n| 1 | 2 |\n\n```\ncode\n```")
    assert "<table>" in html and "<td>1</td>" in html
    assert "<pre><code>code" in html

def test_images_and_event_attributes_are_stripped():
    html = render_markdown('<img src=x onerror="alert(1)"> [t](https://e.org "x")')
    assert "onerror" not in html and "<img" not in html


def test_allowed_tags_keep_no_attributes_but_href():
    html = render_markdown('<p onclick="evil()" class="x" style="color:red">hi</p>')
    assert html == "<p>hi</p>"
    html = render_markdown('<a href="https://e.org" onclick="evil()" title="t">x</a>')
    assert '<a href="https://e.org">x</a>' in html
    assert "onclick" not in html and "title" not in html


def test_mailto_links_are_allowed():
    html = render_markdown("[m](mailto:a@b.org)")
    assert 'href="mailto:a@b.org"' in html


def test_relative_and_data_links_are_dropped_but_text_kept():
    html = render_markdown("[r](/library/item) [d](data:text/html,x)")
    assert "href=" not in html
    assert "<a>r</a>" in html and "<a>d</a>" in html


def test_text_is_escaped_and_entities_round_trip():
    html = render_markdown("5 < 6 & 7 > 2")
    assert "5 &lt; 6 &amp; 7 &gt; 2" in html


def test_script_and_style_contents_are_dropped():
    html = render_markdown("<style>body{display:none}</style><script>alert(1)</script>ok")
    assert "display:none" not in html and "alert(1)" not in html
    assert "ok" in html


def test_unlisted_tags_are_dropped_but_their_text_kept():
    html = render_markdown('<div><iframe src="https://e.org">inner</iframe></div>')
    assert "<div" not in html and "<iframe" not in html and "src=" not in html
    assert "inner" in html


def test_void_tags_are_not_closed():
    html = render_markdown("a  \nb")
    assert "<br" in html and "</br>" not in html


def test_self_closing_script_does_not_swallow_the_rest():
    html = render_markdown("a <script/>b")
    assert "<script" not in html.lower()
    assert "b" in html


def test_unclosed_script_does_not_truncate_the_document():
    html = render_markdown("a <script>b")
    assert "<script" not in html.lower()
    assert "b" in html


@pytest.mark.parametrize(
    "payload",
    [
        "javascript:alert(1)",
        "JaVaScRiPt:alert(1)",
        "java&#x73;cript:alert(1)",
        "&#106;avascript:alert(1)",
        " javascript:alert(1)",
        "\x01javascript:alert(1)",
        "java\tscript:alert(1)",
        "data:text/html;base64,PHNjcmlwdD4=",
        "vbscript:msgbox(1)",
    ],
)
def test_unsafe_href_payloads_are_refused(payload):
    html = render_markdown(f'<a href="{payload}">x</a>')
    assert "href=" not in html
    assert "javascript" not in html.lower()


@pytest.mark.parametrize(
    "raw",
    [
        "<!-- javascript:alert(1) -->",
        "<!DOCTYPE javascript>",
        "<![CDATA[javascript:alert(1)]]>",
    ],
)
def test_comments_doctypes_and_cdata_are_dropped(raw):
    html = render_markdown(raw)
    assert "javascript" not in html.lower()
    assert "<!" not in html
