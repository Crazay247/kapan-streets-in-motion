"""Safe markdown rendering for the private research workspace.

Thesis overviews and item descriptions are markdown written by the author,
but they are rendered into a page with a strict CSP, so the output is only
ever trusted markup:

- ``markdown.markdown`` turns the text into HTML (tables, fenced code and
  sane lists enabled);
- a small :class:`html.parser.HTMLParser` pass then re-emits *only* the tags
  in :data:`ALLOWED_TAGS`, keeps at most one ``href`` attribute on ``a``
  links (see :func:`_safe_href`), and escapes every piece of text with
  ``html.escape``.

Nothing else survives: raw HTML blocks, event attributes, ``style``,
``<img>``, ``<iframe>``, ``<script>``/``<style>`` contents, and links whose
scheme is not ``http:``, ``https:`` or ``mailto:`` (a relative or
``javascript:``/``data:`` link keeps its text but loses the ``href``).

The parser filters tags; it does not re-balance malformed nesting from raw
HTML. Browsers recover from that on their own, and it can never produce
markup outside the whitelist.
"""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser

import markdown

ALLOWED_TAGS = frozenset(
    {
        "p", "h1", "h2", "h3", "h4", "h5", "h6",
        "ul", "ol", "li", "strong", "em", "code", "pre",
        "blockquote", "a", "hr", "br",
        "table", "thead", "tbody", "tr", "th", "td",
    }
)

#: Tags that never take a closing tag.
VOID_TAGS = frozenset({"hr", "br"})

#: Tags whose contents are raw text: drop the text too, not just the tag.
SUPPRESSED_TAGS = frozenset({"script", "style"})

#: Attributes that may survive on an allowed tag, per tag.
ALLOWED_ATTRS = {"a": frozenset({"href"})}

SAFE_SCHEMES = frozenset({"http", "https", "mailto"})

_SCHEME_RE = re.compile(r"^([a-zA-Z][a-zA-Z0-9+.\-]*):")


def _safe_href(value: str) -> str | None:
    """Return ``value`` when its scheme is safe, else ``None``.

    Control characters and whitespace are stripped before the scheme is
    read, the same normalisation a browser applies, so tricks like
    ``java\\nscript:`` or entity-encoded colons cannot slip a scheme past
    the check. A URL with no scheme at all (relative) is refused too: the
    workspace only ever links out to absolute addresses.
    """
    cleaned = re.sub(r"[\x00-\x20\x7f]", "", value)
    match = _SCHEME_RE.match(cleaned)
    if match and match.group(1).lower() in SAFE_SCHEMES:
        return value
    return None


class _Sanitizer(HTMLParser):
    """Re-emit whitelisted tags and escape everything else."""

    #: ``script``/``style`` contents are parsed as ordinary markup instead of
    #: HTMLParser's RAWTEXT mode: RAWTEXT silently discards everything after
    #: an unclosed element, while here the text can be held, dropped when the
    #: element closes, or recovered when it never does. The whitelist keeps
    #: the result safe either way.
    CDATA_CONTENT_ELEMENTS: tuple[str, ...] = ()

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._suppressed = 0
        self._held: list[str] = []

    def output(self) -> str:
        return "".join(self._parts)

    # -- tags ---------------------------------------------------------
    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in SUPPRESSED_TAGS:
            self._suppressed += 1
            return
        if self._suppressed:
            self._held.append(f"<{tag}>")
            return
        if tag not in ALLOWED_TAGS:
            return
        if tag in VOID_TAGS:
            self._parts.append(f"<{tag}>")
            return
        kept = []
        allowed = ALLOWED_ATTRS.get(tag, frozenset())
        for name, value in attrs:
            name = name.lower()
            if name not in allowed or value is None:
                continue
            if name == "href":
                value = _safe_href(value)
                if value is None:
                    continue
            kept.append(f' {name}="{html.escape(value, quote=True)}"')
        self._parts.append(f"<{tag}{''.join(kept)}>")

    def handle_startendtag(self, tag, attrs):
        tag = tag.lower()
        if self._suppressed:
            if tag not in SUPPRESSED_TAGS:
                self._held.append(f"<{tag}>")
            return
        if tag in SUPPRESSED_TAGS:
            # ``<script/>``/``<style/>`` hold no content, so they must not
            # open suppression - otherwise every later text would vanish.
            return
        self.handle_starttag(tag, attrs)
        if tag not in VOID_TAGS and tag in ALLOWED_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in SUPPRESSED_TAGS:
            self._suppressed = max(0, self._suppressed - 1)
            if not self._suppressed:
                self._held.clear()
            return
        if self._suppressed:
            self._held.append(f"</{tag}>")
            return
        if tag in ALLOWED_TAGS and tag not in VOID_TAGS:
            self._parts.append(f"</{tag}>")

    # -- text ---------------------------------------------------------
    def handle_data(self, data):
        if self._suppressed:
            self._held.append(data)
            return
        self._parts.append(html.escape(data, quote=False))

    def handle_entityref(self, name):
        if not self._suppressed:
            self._parts.append(html.escape(f"&{name};", quote=False))

    def handle_charref(self, name):
        if not self._suppressed:
            self._parts.append(html.escape(f"&#{name};", quote=False))

    def finalize(self) -> None:
        """Recover text held by a suppressed element that never closed.

        An unclosed ``<script>`` (or ``<style>``) would otherwise swallow
        the rest of the document. The held text is re-fed through this same
        sanitizer, so it comes out escaped unless it is itself well-formed
        markup; a still-unclosed element inside it is recovered the same
        way, a few levels deep at most, and then dropped.
        """
        for _ in range(5):
            if not self._suppressed:
                return
            held = "".join(self._held)
            self._held.clear()
            self._suppressed = 0
            self.feed(held)
            self.close()


def render_markdown(text: str) -> str:
    """Render ``text`` as markdown and return sanitized HTML."""
    if not text:
        return ""
    rendered = markdown.markdown(
        text, extensions=["tables", "fenced_code", "sane_lists"]
    )
    sanitizer = _Sanitizer()
    sanitizer.feed(rendered)
    sanitizer.close()
    sanitizer.finalize()
    return sanitizer.output()
