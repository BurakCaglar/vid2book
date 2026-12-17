"""Renders a section body to HTML and to portable Markdown.

Raw HTML in a section is never passed through: section text is derived from untrusted
video material, so it is escaped.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, MutableMapping, Sequence
from functools import cache
from html import escape
from typing import Any, cast

from markdown_it import MarkdownIt
from markdown_it.renderer import RendererHTML, RendererProtocol
from markdown_it.token import Token
from markdown_it.utils import OptionsDict
from mdit_py_plugins.anchors import anchors_plugin
from mdit_py_plugins.container import container_plugin
from mdit_py_plugins.myst_role import myst_role_plugin
from pygments import format as format_tokens
from pygments.formatters import HtmlFormatter
from pygments.lexers import TextLexer, get_lexer_by_name
from pygments.token import Error as ErrorToken
from pygments.token import Text as TextToken
from pygments.util import ClassNotFound

from vid2book.document.blocks import (
    Block,
    HtmlContext,
    MarkdownContext,
    block_html,
    block_markdown,
    invalid_html,
    parse_block,
)
from vid2book.document.blocks.base import quote
from vid2book.document.format import (
    BLOCK_KINDS,
    FRAME_PREFIX,
    TIMESTAMP_ROLE,
    TimestampRef,
    clock,
    container_line,
    frame_target,
    iter_learning_blocks,
    iter_lines,
    learning_kind,
    parse_ref,
    replace_images,
    replace_refs,
)
from vid2book.workspace.paths import slugify

Link = Callable[[TimestampRef], str]
# The address of a screenshot's image file, or None when it could not be made.
Image = Callable[[TimestampRef], str | None]
_COLLAPSED = frozenset({"deep-dive"})
_PLAY = "▶"
_SAFE_LANG = re.compile(r"[^\w+#.-]")
_CODE_SPAN = re.compile(r"(`+[^`]*`+)")
_TAG_START = re.compile(r"<(?=[A-Za-z/!?])")
_HEADING_ID = re.compile(r'(<h[1-6] id=")')
_CODE_TITLE = re.compile(r'(?:^|\s)title=(?:"([^"]+)"|(\S+))')


def _highlight(code: str, name: str, attrs: str) -> str:
    try:
        lexer = get_lexer_by_name(name) if name else TextLexer()
    except ClassNotFound:
        lexer = TextLexer()
    # A lexer marks what it cannot parse as an error token (e.g. an HTTP request line
    # without a version). That is a limit of the lexer, not a fault in the code, so it
    # is shown as plain text instead of a red box.
    tokens = (
        (TextToken if ttype in ErrorToken else ttype, value)
        for ttype, value in lexer.get_tokens(code)
    )
    inner = format_tokens(tokens, HtmlFormatter(nowrap=True))
    label = _SAFE_LANG.sub("", name)
    # ``title=<name>`` after the language names the snippet (a file name); adjacent
    # titled snippets become tabs on the site.
    found = _CODE_TITLE.search(attrs)
    title = f' data-title="{escape(found[1] or found[2])}"' if found else ""
    return f'<pre class="code" data-lang="{label}"{title}><code>{inner}</code></pre>'


def _render_block(
    kind: str,
) -> Callable[[RendererProtocol, Sequence[Token], int, OptionsDict, MutableMapping[str, Any]], str]:
    tag = "details" if kind in _COLLAPSED else "aside"

    def render(
        _self: RendererProtocol,
        tokens: Sequence[Token],
        idx: int,
        _options: OptionsDict,
        env: MutableMapping[str, Any],
    ) -> str:
        token = tokens[idx]
        if token.nesting != 1:
            return f"</{tag}>\n"
        strings: Mapping[str, str] = env.get("strings", {})
        label = escape(strings.get(kind, kind))
        title = escape(token.info.strip()[len(kind) :].strip())
        heading = f'<span class="block-label">{label}</span>'
        if title:
            heading += f'<span class="block-title">{title}</span>'
        if tag == "details":
            return f'<details class="block block-{kind}"><summary>{heading}</summary>\n'
        return f'<aside class="block block-{kind}"><p class="block-head">{heading}</p>\n'

    return render


def _ref_html(text: str, env: Mapping[str, Any]) -> str:
    ref = parse_ref(text)
    if ref is None:
        return f"<code>{escape(text)}</code>"
    link: Link = env["link"]
    strings: Mapping[str, str] = env.get("strings", {})
    time = clock(ref.seconds)
    title = strings.get("open_at", "{time}").format(time=time)
    return (
        f'<a class="ts" href="{escape(link(ref))}" target="_blank" rel="noopener" '
        f'data-video="{escape(ref.video_id)}" data-t="{int(ref.seconds)}" '
        f'title="{escape(title)}">{_PLAY}&nbsp;{time}</a>'
    )


def _render_role(
    _self: RendererProtocol,
    tokens: Sequence[Token],
    idx: int,
    _options: OptionsDict,
    env: MutableMapping[str, Any],
) -> str:
    token = tokens[idx]
    if token.meta.get("name") != TIMESTAMP_ROLE:
        return f"<code>{escape(token.content)}</code>"
    return _ref_html(token.content, env)


def _render_image(
    self: RendererProtocol,
    tokens: Sequence[Token],
    idx: int,
    options: OptionsDict,
    env: MutableMapping[str, Any],
) -> str:
    """Screenshots only: a frame of a source video with its description and a link to
    the moment. Any other image is reduced to its description (the site stays offline)."""
    token = tokens[idx]
    alt = escape(cast(RendererHTML, self).renderInlineAsText(token.children or [], options, env))
    src = str(token.attrGet("src") or "")
    ref = frame_target(src)
    if ref is None:
        return alt
    image: Image | None = env.get("image")
    url = image(ref) if image is not None else None
    caption = f"{alt} {_ref_html(src[len(FRAME_PREFIX) :], env)}"
    if url is None:
        return f'<span class="shot-missing">{caption}</span>'
    return (
        f'<span class="shot"><a href="{escape(url)}" target="_blank" rel="noopener">'
        f'<img src="{escape(url)}" alt="{alt}" loading="lazy"></a>'
        f'<span class="shot-cap">{caption}</span></span>'
    )


def _render_fence(
    self: RendererProtocol,
    tokens: Sequence[Token],
    idx: int,
    options: OptionsDict,
    env: MutableMapping[str, Any],
) -> str:
    token = tokens[idx]
    kind = learning_kind(token.info)
    if kind is None or env.get("nested"):
        return RendererHTML.fence(cast(RendererHTML, self), tokens, idx, options, env)
    env["blocks"] = env.get("blocks", 0) + 1
    ctx = _html_context(env, f"{env.get('id_prefix', '')}b{env['blocks']}")
    block, problems = parse_block(kind, token.content)
    if block is None or problems:
        return invalid_html(kind, token.content, problems, ctx)
    return block_html(block, ctx)


def _html_context(env: Mapping[str, Any], element_id: str) -> HtmlContext:
    nested = {**env, "nested": True}
    md = _markdown()
    return HtmlContext(
        strings=env.get("strings", {}),
        inline=lambda text: str(md.renderInline(text, dict(nested))),
        markdown=lambda text: str(md.render(text, dict(nested))),
        code=lambda code, language: _highlight(code, language, ""),
        ref=lambda text: _ref_html(text, env),
        element_id=element_id,
    )


@cache
def _markdown() -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": False, "highlight": _highlight})
    md.enable(["table", "strikethrough"])
    md.use(myst_role_plugin)
    md.use(anchors_plugin, min_level=2, max_level=3, slug_func=slugify)
    for kind in BLOCK_KINDS:
        md.use(container_plugin, name=kind, render=_render_block(kind))
    md.add_render_rule("myst_role", _render_role)
    md.add_render_rule("fence", _render_fence)
    md.add_render_rule("image", _render_image)
    return md


def to_html(
    body: str,
    *,
    link: Link,
    strings: Mapping[str, str],
    id_prefix: str = "",
    image: Image | None = None,
) -> str:
    """Render a section body. ``id_prefix`` keeps element ids unique when several
    sections share one page; it is put in front of heading and block ids."""
    env = {"link": link, "strings": strings, "id_prefix": id_prefix, "image": image}
    html = str(_markdown().render(body, env))
    if id_prefix:
        html = _HEADING_ID.sub(lambda match: match[1] + id_prefix, html)
    return html


def block_to_html(block: Block, *, link: Link, strings: Mapping[str, str], element_id: str) -> str:
    """One parsed learning block on its own (e.g. on a page that collects them)."""
    return block_html(block, _html_context({"link": link, "strings": strings}, element_id))


def _ref_markdown(link: Link) -> Callable[[str], str]:
    def render_ref(text: str) -> str:
        ref = parse_ref(text)
        if ref is None:
            return f"`{text}`"
        return f"[{_PLAY} {clock(ref.seconds)}]({link(ref)})"

    return render_ref


def _image_markdown(link: Link, image: Image | None) -> Callable[[str, str], str]:
    render_ref = _ref_markdown(link)

    def render_image(alt: str, src: str) -> str:
        ref = frame_target(src)
        if ref is None:
            return alt
        caption = f"*{alt}* {render_ref(src[len(FRAME_PREFIX) :])}"
        url = image(ref) if image is not None else None
        return f"![{alt}]({url}) {caption}" if url else caption

    return render_image


def _markdown_context(
    link: Link, strings: Mapping[str, str], image: Image | None = None
) -> MarkdownContext:
    render_ref = _ref_markdown(link)
    render_image = _image_markdown(link, image)

    def convert(text: str) -> str:
        return "\n".join(
            line if is_code else _portable_line(line, render_ref, render_image)
            for line, is_code in iter_lines(text)
        )

    return MarkdownContext(strings=strings, inline=convert, ref=render_ref)


def _portable_line(
    line: str,
    render_ref: Callable[[str], str],
    render_image: Callable[[str, str], str] | None = None,
) -> str:
    """A prose line with timestamp links and screenshots, and nothing a Markdown viewer
    would treat as raw HTML outside code spans."""
    if render_image is not None:
        line = replace_images(line, render_image)
    parts = _CODE_SPAN.split(replace_refs(line, render_ref))
    return "".join(
        part if index % 2 else _TAG_START.sub(r"\\<", part) for index, part in enumerate(parts)
    )


def block_to_markdown(block: Block, *, link: Link, strings: Mapping[str, str]) -> str:
    """One parsed learning block on its own, as portable Markdown."""
    ctx = _markdown_context(link, strings)
    text = block_markdown(block, ctx)
    if ctx.endnotes:
        text += "\n\n" + "\n\n".join(ctx.endnotes)
    return text + "\n"


def to_portable_markdown(
    body: str, *, link: Link, strings: Mapping[str, str], image: Image | None = None
) -> str:
    """CommonMark/GFM only: blocks become block quotes, timestamps become links, quiz
    answers and exercise solutions follow the body."""
    ctx = _markdown_context(link, strings, image)
    render_image = _image_markdown(link, image)
    learning = {raw.line: raw for raw in iter_learning_blocks(body)}
    out: list[str] = []
    depth = 0
    skip_to = 0
    for number, (line, is_code) in enumerate(iter_lines(body), start=1):
        if number <= skip_to:
            continue
        prefix = "> " * depth
        raw = learning.get(number)
        if raw is not None:
            skip_to = raw.end
            block, problems = parse_block(raw.kind, raw.text)
            if block is None or problems:
                label = strings.get("invalid_block", "This block could not be shown")
                text = quote(f"**{label}**\n\n```yaml\n{raw.text}\n```")
            else:
                text = block_markdown(block, ctx)
            out += [f"{prefix}{item}".rstrip() for item in text.splitlines()]
            continue
        marker = None if is_code else container_line(line)
        if marker is None:
            text = line if is_code else _portable_line(line, ctx.ref, render_image)
            out.append(f"{prefix}{text}".rstrip())
            continue
        kind, title = marker
        if kind is None:
            if depth:
                depth -= 1
                out.append(("> " * depth).rstrip())
            continue
        label = strings.get(kind, kind)
        heading = f"{label}: {title}" if title else label
        out.append(f"{prefix}> **{heading}**")
        out.append(f"{prefix}>")
        depth += 1
    result = "\n".join(out).strip() + "\n"
    if ctx.endnotes:
        result += f"\n## {strings.get('answers', 'Answers')}\n\n" + "\n\n".join(ctx.endnotes) + "\n"
    return result


def section_headings(body: str) -> list[tuple[int, str, str, int]]:
    """``(level, plain text, id, line)`` of the ``##`` and ``###`` headings, with the ids
    ``to_html`` gives them (before any ``id_prefix``); ``line`` is 0-based."""
    tokens = _markdown().parse(body, {"link": lambda _ref: "", "strings": {}})
    found = []
    for index, token in enumerate(tokens):
        anchor = token.attrGet("id") if token.type == "heading_open" else None
        if anchor:
            inline = tokens[index + 1]
            text = "".join(child.content for child in inline.children or ())
            line = token.map[0] if token.map else 0
            found.append((int(token.tag[1]), text, str(anchor), line))
    return found


def heading_leads(body: str) -> dict[str, str]:
    """The plain text of the first top-level paragraph under each ``##``/``###``
    heading, keyed by heading id; ``""`` keys the text before the first heading.
    Timestamp references are left out."""
    tokens = _markdown().parse(body, {"link": lambda _ref: "", "strings": {}})
    leads: dict[str, str] = {}
    current = ""
    for index, token in enumerate(tokens):
        if token.type == "heading_open":
            anchor = token.attrGet("id")
            current = str(anchor) if anchor else current
            continue
        if token.type != "paragraph_open" or token.level != 0 or current in leads:
            continue
        inline = tokens[index + 1]
        text = "".join(
            " " if child.type in ("softbreak", "hardbreak") else child.content
            for child in inline.children or ()
            if child.type in ("text", "code_inline", "softbreak", "hardbreak")
        )
        leads[current] = " ".join(text.split())
    return leads
