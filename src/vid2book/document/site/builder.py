"""Builds the interactive site: a single offline ``index.html`` with the whole book.

Sections are rendered with the shared renderer; the page adds the sidebar, search,
progress, reading modes, interactive quizzes and the player. Everything that comes from
the book is untrusted: strings are escaped here, URLs are checked, and the JSON the
script reads is made safe to sit inside a ``<script>`` element. The script itself only
puts text into the page with ``textContent``.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from html import escape, unescape
from importlib import resources
from pathlib import Path
from urllib.parse import quote, urlsplit

from pygments.formatters import HtmlFormatter

from vid2book.document.blocks import Correction
from vid2book.document.blocks.simple import is_web_url
from vid2book.document.book import Book, Section, SourceVideo, Term
from vid2book.document.derived import MindNode, mind_map, references
from vid2book.document.derived import corrections as find_corrections
from vid2book.document.exporters import (
    CONCEPT_MAP_PAGE,
    CORRECTIONS_PAGE,
    GLOSSARY_PAGE,
    MOVED_KINDS,
    REFERENCES_PAGE,
    _footer,
    _reset,
    concept_rows,
)
from vid2book.document.format import TimestampRef, strip_learning_blocks
from vid2book.document.frames import copy_frames, frame_images
from vid2book.document.render import Image, block_to_html, section_headings, to_html
from vid2book.errors import Vid2BookError, WorkspaceError
from vid2book.i18n import load_strings, text_direction
from vid2book.workspace.io import atomic_write_text

# Pages are routed as ``#/~name``; section ids never contain "~".
_SAFE_ID = re.compile(r"^\w[\w.-]*$")
_H1 = re.compile(r"\A\s*# [^\n]*\n")
_TS = re.compile(r'data-video="([^"]*)" data-t="(\d+)"')
_SUPPLEMENT = re.compile(r'block-supplement|data-kind="(?!correction)[\w-]+" data-origin="model"')
_PLACEHOLDER = re.compile(r"@@([A-Z]+)@@")

# The interface strings the script needs (everything else is rendered here).
_UI_KEYS = (
    "local_video_blocked",
    "local_video_missing",
    "local_video_unplayable",
    "subs_off",
    "progress_text",
    "theme_dark",
    "theme_light",
    "search_found",
    "search_matches",
    "search_none",
    "search",
    "glossary",
    "copy",
    "copied",
    "code_expand",
    "code_collapse",
    "code_fullscreen",
    "close",
    "expand",
    "collapse",
    "quiz_check",
    "quiz_correct",
    "quiz_wrong",
    "quiz_wrong_multi",
    "quiz_partial",
    "quiz_score",
    "quiz_count_one",
    "quiz_count_many",
    "mm_go",
    "mm_sub_one",
    "mm_sub_many",
    "mm_term_one",
    "mm_term_many",
    "mm_hidden",
    "move_up",
    "move_down",
    "match_choose",
    "step_of",
    "step_prev",
    "step_next",
    "steps_show_all",
    "steps_show_one",
    "supplement_note",
    "table_summary",
    "open_write",
    "open_assess",
    "open_knew",
    "open_not_yet",
    "show_answer",
    "reading_time",
    "on_this_page",
    "page_of",
    "resume",
    "bookmark_add",
    "bookmark_remove",
    "bookmarks",
    "font_size",
    "line_width",
    "width_narrow",
    "width_normal",
    "width_wide",
    "layout_label",
    "layout_scroll",
    "layout_paged",
    "video_label",
    "video_dock",
    "video_window",
    "hl_yellow",
    "hl_green",
    "hl_blue",
    "hl_pink",
    "hl_strike",
    "hl_note",
    "hl_card",
    "hl_remove",
    "note_label",
    "save",
    "cancel",
    "delete",
    "notes_empty",
    "highlights",
    "export_json",
    "export_md",
    "import_json",
    "import_done",
    "import_bad",
    "cards",
    "card_new",
    "card_front",
    "card_back",
    "review_due",
    "review_empty",
    "review_show",
    "review_again",
    "review_good",
    "review_done",
    "review_later",
    "review_term",
    "review_question",
    "review_card",
    "shortcuts",
    "key_search",
    "key_prevnext",
    "key_bookmark",
    "key_help",
    "key_close",
    "code_tabs",
    "drag_reorder",
    "go_to_section",
    "section_n",
    "notes",
)

# Pages filled in by the script from what the reader keeps in the browser.
_TOOL_PAGES = (("review", "review", "review_intro"), ("notes", "notes", "notes_intro"))


def _json_for_script(data: object) -> str:
    """JSON that cannot close the surrounding ``<script>`` element or break its parser."""
    text = json.dumps(data, ensure_ascii=False)
    for char, code in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026")):
        text = text.replace(char, code)
    return text.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def _route(name: str) -> str:
    return f"#/~{name}"


def _section_route(section_id: str, element_id: str = "") -> str:
    tail = f"/{quote(element_id, safe='')}" if element_id else ""
    return f"#/{quote(section_id, safe='')}{tail}"


def _link(url: str, text: str, *, rel: str = "noopener noreferrer") -> str:
    if not is_web_url(url):
        return escape(text)
    return f'<a href="{escape(url)}" target="_blank" rel="{rel}">{escape(text)}</a>'


def _source_html(source: SourceVideo, strings: Mapping[str, str]) -> str:
    parts = [_link(source.url, source.title)]
    if source.channel:
        parts.append(escape(source.channel))
    if source.published_at:
        parts.append(escape(strings["published"].format(date=source.published_at.isoformat())))
    return ", ".join(parts)


def _asset(name: str) -> str:
    return resources.files("vid2book.document.site").joinpath(name).read_text(encoding="utf-8")


def _code_css() -> str:
    """Pygments rules for the two themes, switched by the page's own ``data-theme``."""

    def clean(css: str) -> str:
        return "\n".join(line for line in css.splitlines() if "pre.code {" not in line)

    light = clean(HtmlFormatter(style="default").get_style_defs("pre.code"))
    dark = clean(HtmlFormatter(style="monokai").get_style_defs('html[data-theme="dark"] pre.code'))
    return f"{light}\n{dark}"


class InteractiveSiteBuilder:
    """Satisfies ``exporters.SiteBuilder``."""

    name = "native"

    def build(self, book: Book, out_dir: Path) -> Path:
        _Page(book, frame_images(book)).write(out_dir)
        return out_dir / "index.html"


class _Page:
    def __init__(self, book: Book, image: Image | None = None) -> None:
        self.book = book
        self.image = image
        self.strings = load_strings(book.language)
        self.by_id = {source.video_id: source for source in book.sources}
        self.player: dict[str, str] = {}
        self.footer = escape(_footer(book, self.strings))

    # --- helpers ---------------------------------------------------------------

    def _t(self, key: str, **values: object) -> str:
        text = self.strings[key]
        return escape(text.format(**values) if values else text)

    def _safe_link(self, ref: TimestampRef) -> str:
        # Links come from the source class, not from source data; local files use
        # file: links, so only script-capable schemes are refused.
        url = self.book.link(ref)
        scheme = urlsplit(url).scheme.lower()
        return "#" if scheme in ("javascript", "data", "vbscript") else url

    def _collect_players(self, html: str) -> None:
        for video, seconds in _TS.findall(html):
            ref = TimestampRef(unescape(video), float(seconds))
            key = f"{ref.video_id}@{int(ref.seconds)}"
            if key in self.player:
                continue
            try:
                url = self.book.embed(ref)
            except Vid2BookError:
                continue
            if url and (is_web_url(url) or urlsplit(url).scheme == "file"):
                self.player[key] = url

    def _foot(self, section: Section | None = None) -> str:
        parts = ['<footer class="page-foot">']
        if section is not None:
            if section.video is not None:
                parts.append(
                    f'<p class="foot-video"><strong>{self._t("source_video")}:</strong> '
                    f"{_source_html(section.video, self.strings)}</p>"
                )
            if section.cited:
                items = "".join(
                    f"<li>{_source_html(self.by_id[video], self.strings)}</li>"
                    for video in section.cited
                    if video in self.by_id
                )
                parts.append(f'<p class="foot-sources"><strong>{self._t("sources")}</strong></p>')
                parts.append(f"<ul>{items}</ul>")
        parts.append(f'<p class="note">{self.footer}</p></footer>')
        return "".join(parts)

    def _page_head(self, title: str, kicker: str | None = None) -> str:
        kicker = kicker if kicker is not None else self._t("appendix")
        return (
            f'<header class="sec-head"><p class="kicker">{kicker}</p>'
            f"<h1>{escape(title)}</h1></header>"
        )

    # --- sections --------------------------------------------------------------

    def _mind_map(self, section: Section, prefix: str) -> str:
        root = mind_map(section, self.book.glossary)
        if not root.children:
            return ""

        def href(item: MindNode) -> str:
            return _section_route(section.id, prefix + item.anchor if item.anchor else "")

        def node(item: MindNode) -> str:
            classes = "mm-node mm-term" if item.is_term else "mm-node"
            kids = ""
            if item.children:
                kids = "<ul>" + "".join(node(child) for child in item.children) + "</ul>"
            return (
                f'<li class="{classes}"><a class="mm-label" href="{escape(href(item))}">'
                f"{escape(item.label)}</a>{kids}</li>"
            )

        def data(item: MindNode) -> dict[str, object]:
            return {
                "l": item.label,
                "h": href(item),
                "t": item.is_term,
                "n": item.note,
                "c": [data(child) for child in item.children],
            }

        # The script draws the map from this attribute; the nested list is the fallback.
        tree = escape(json.dumps(data(root), ensure_ascii=False))
        return (
            f'<section class="mm" data-tree="{tree}">'
            f'<h2 class="mm-title">{self._t("mind_map")}</h2>'
            f'<ul class="mm-tree" data-root="1">{node(root)}</ul></section>'
        )

    def _warning(self, section: Section) -> str:
        """The notice of a section that failed validation (stage 12)."""
        if not section.warnings:
            return ""
        items = []
        for item in section.warnings:
            label = self.strings.get(f"check_{item.check}", item.check)
            parts = [f"<strong>{escape(label)}</strong>"]
            if item.excerpt:
                parts.append(f"<q>{escape(item.excerpt)}</q>")
            if item.note:
                parts.append(escape(item.note))
            items.append(f"<li>{' '.join(parts)}</li>")
        return (
            f'<aside class="vwarn" role="note"><p class="vwarn-title">'
            f"{self._t('validation_failed')}</p><p>{self._t('validation_text')}</p>"
            f"<ul>{''.join(items)}</ul></aside>"
        )

    def _section(self, section: Section) -> tuple[str, str, str, bool]:
        prefix = f"{section.id}--"
        body = _H1.sub("", strip_learning_blocks(section.body, MOVED_KINDS), count=1)
        html = to_html(
            body,
            link=self._safe_link,
            strings=self.strings,
            id_prefix=prefix,
            image=self.image,
        )
        self._collect_players(html)
        summary = f'<p class="lede">{escape(section.summary)}</p>' if section.summary else ""
        sid = escape(section.id)
        article = (
            f'<article class="view section" id="s-{sid}" data-id="{sid}">'
            f'<header class="sec-head"><p class="kicker">{self._t("section_n", n=section.number)}'
            f"</p><h1>{escape(section.title)}</h1>{summary}"
            f'<label class="read"><input type="checkbox" class="read-box" data-id="{sid}"> '
            f"<span>{self._t('mark_read')}</span></label></header>{self._warning(section)}"
            f'<div class="sec-body">{html}</div>{self._mind_map(section, prefix)}'
            f"{self._foot(section)}</article>"
        )
        toc_sub = ""
        heads = [h for h in section_headings(body) if h[0] == 2]
        if heads:
            links = "".join(
                f'<a href="{_section_route(section.id, prefix + anchor)}">{escape(text)}</a>'
                for _level, text, anchor, _line in heads
            )
            toc_sub = f'<div class="sub">{links}</div>'
        toc = (
            f'<li data-id="{sid}"><a class="toc-link" href="{_section_route(section.id)}" '
            f'data-route="{sid}">{section.number}. {escape(section.title)}</a>{toc_sub}</li>'
        )
        card = (
            f'<a class="card" href="{_section_route(section.id)}" data-id="{sid}">'
            f'<span class="card-n">{self._t("section_n", n=section.number)}</span>'
            f'<span class="card-t">{escape(section.title)}</span>'
            f'<span class="card-s">{escape(section.summary)}</span>'
            f'<span class="card-done">{self._t("read_done")}</span></a>'
        )
        return article, toc, card, bool(_SUPPLEMENT.search(html))

    # --- pages -----------------------------------------------------------------

    def _glossary(self, terms: tuple[Term, ...]) -> str:
        items = []
        for number, term in sorted(enumerate(terms), key=lambda x: x[1].rendering.casefold()):
            name = escape(term.rendering)
            if term.term.casefold() != term.rendering.casefold():
                name += f' <span class="alt">({escape(term.term)})</span>'
            where = ""
            if term.section_id and term.section_title:
                link = (
                    f'<a href="{_section_route(term.section_id)}">{escape(term.section_title)}</a>'
                )
                template = escape(self.strings["introduced_in"])
                where = f' <span class="where">{template.replace("{section}", link)}</span>'
            items.append(
                f'<dt id="~g{number}">{name}</dt><dd>{escape(term.definition)}{where}</dd>'
            )
        return (
            f'<article class="view page" id="v-{GLOSSARY_PAGE}" data-route="~{GLOSSARY_PAGE}">'
            f"{self._page_head(self.strings['glossary'])}"
            f'<div class="sec-body"><dl>{"".join(items)}</dl></div>{self._foot()}</article>'
        )

    def _concept_map(self) -> str:
        rows = []

        def links(sections: tuple[Section, ...]) -> str:
            return ", ".join(
                f'<a href="{_section_route(s.id)}">{escape(s.title)}</a>' for s in sections
            )

        for row in concept_rows(self.book):
            items = []
            if row.builds_on:
                items.append(
                    f"<li><strong>{self._t('builds_on')}:</strong> {links(row.builds_on)}</li>"
                )
            if row.introduces:
                terms = ", ".join(escape(term) for term in row.introduces)
                items.append(f"<li><strong>{self._t('introduces')}:</strong> {terms}</li>")
            if row.needed_for:
                items.append(
                    f"<li><strong>{self._t('needed_for')}:</strong> {links(row.needed_for)}</li>"
                )
            rows.append(
                f'<section class="cm-row"><h2><a href="{_section_route(row.section.id)}">'
                f"{escape(row.section.title)}</a></h2><ul>{''.join(items)}</ul></section>"
            )
        return (
            f'<article class="view page" id="v-{CONCEPT_MAP_PAGE}" '
            f'data-route="~{CONCEPT_MAP_PAGE}">'
            f'{self._page_head(self.strings["concept_map"])}<div class="sec-body">'
            f"<p>{self._t('concept_map_intro')}</p>{''.join(rows)}</div>{self._foot()}</article>"
        )

    def _references(self) -> str:
        refs = references(self.book)
        parts = [f"<h2>{self._t('sources')}</h2><ol>"]
        parts += [f"<li>{_source_html(video, self.strings)}</li>" for video in refs.videos]
        parts.append("</ol>")
        if refs.links:
            parts.append(f"<h2>{self._t('description_links')}</h2>")
            for entry in refs.links:
                items = "".join(
                    f"<li>{_link(url, url, rel='noopener nofollow noreferrer')}</li>"
                    for url in entry.links
                )
                parts.append(f"<h3>{escape(entry.video.title)}</h3><ul>{items}</ul>")
        if refs.repositories:
            items = "".join(
                f"<li>{_link(url, url, rel='noopener nofollow noreferrer')}</li>"
                for url in refs.repositories
            )
            parts.append(f"<h2>{self._t('repositories')}</h2><ul>{items}</ul>")
        if refs.documents:
            parts.append(f"<h2>{self._t('named_docs')}</h2><p>{self._t('named_docs_intro')}</p>")
            for number, (section, block) in enumerate(refs.documents, start=1):
                html = block_to_html(
                    block, link=self._safe_link, strings=self.strings, element_id=f"~docs-{number}"
                )
                self._collect_players(html)
                parts.append(
                    f'<h3><a href="{_section_route(section.id)}">{escape(section.title)}</a></h3>'
                    f"{html}"
                )
        return (
            f'<article class="view page" id="v-{REFERENCES_PAGE}" data-route="~{REFERENCES_PAGE}">'
            f"{self._page_head(self.strings['references'])}"
            f'<div class="sec-body">{"".join(parts)}</div>{self._foot()}</article>'
        )

    def _corrections(self, found: list[tuple[Section, Correction]]) -> str:
        items = []
        for number, (section, block) in enumerate(found, start=1):
            html = block_to_html(
                block,
                link=self._safe_link,
                strings=self.strings,
                element_id=f"~corr-{number}",
            )
            self._collect_players(html)
            items.append(
                f'<div class="corr-item"><p class="corr-where">{self._t("go_to_section")}: '
                f'<a href="{_section_route(section.id)}">{escape(section.title)}</a></p>'
                f"{html}</div>"
            )
        return (
            f'<article class="view page" id="v-{CORRECTIONS_PAGE}" '
            f'data-route="~{CORRECTIONS_PAGE}">'
            f'{self._page_head(self.strings["corrections"])}<div class="sec-body">'
            f"<p>{self._t('corrections_intro')}</p>{''.join(items)}</div>{self._foot()}</article>"
        )

    def _tool_page(self, name: str, title_key: str, intro_key: str) -> str:
        return (
            f'<article class="view page tool-page" id="v-{name}" data-route="~{name}">'
            f"{self._page_head(self.strings[title_key], self._t('site_kicker'))}"
            f'<p class="lede">{self._t(intro_key)}</p>'
            f'<div class="tool-body" id="{name}-body"></div>{self._foot()}</article>'
        )

    # --- assembly --------------------------------------------------------------

    def write(self, out_dir: Path) -> None:
        book, strings = self.book, self.strings
        for section in book.sections:
            if not _SAFE_ID.match(section.id):
                raise WorkspaceError(
                    f"Section id {section.id!r} is not usable in the site.",
                    hint="Section ids are file names; use letters, digits, '-', '_' and '.'.",
                )
        articles, tocs, cards = [], [], []
        any_supplement = False
        for section in book.sections:
            article, toc, card, supplement = self._section(section)
            articles.append(article)
            tocs.append(toc)
            cards.append(card)
            any_supplement = any_supplement or supplement

        pages: list[tuple[str, str]] = []
        if book.glossary:
            pages.append((GLOSSARY_PAGE, strings["glossary"]))
            articles.append(self._glossary(book.glossary))
        if concept_rows(book):
            pages.append((CONCEPT_MAP_PAGE, strings["concept_map"]))
            articles.append(self._concept_map())
        if references(book):
            pages.append((REFERENCES_PAGE, strings["references"]))
            articles.append(self._references())
        found = find_corrections(book)
        if found:
            pages.append((CORRECTIONS_PAGE, strings["corrections"]))
            articles.append(self._corrections(found))

        page_links = "".join(
            f'<li><a class="toc-link" href="{_route(name)}" data-route="~{name}">'
            f"{escape(title)}</a></li>"
            for name, title in pages
        )
        for name, title_key, intro_key in _TOOL_PAGES:
            articles.append(self._tool_page(name, title_key, intro_key))
        tool_links = "".join(
            f'<li><a class="toc-link" href="{_route(name)}" data-route="~{name}">'
            f'{self._t(title_key)}<span class="toc-badge" id="badge-{name}"></span></a></li>'
            for name, title_key, _intro in _TOOL_PAGES
        )
        legend = ""
        if any_supplement:
            legend = (
                f'<div class="legend"><strong>{self._t("legend_title")}.</strong><br>'
                f'<span class="sw ins"></span>{self._t("legend_source")}<br>'
                f'<span class="sw sup"></span>{self._t("legend_supplement")}</div>'
            )
        sources = "".join(f"<li>{_source_html(s, strings)}</li>" for s in book.sources)
        title = escape(book.title)
        # Storage key: the book's identity is its sources and sections, not only its title.
        identity = "\n".join(
            [
                book.title,
                book.language,
                *(s.video_id for s in book.sources),
                *(s.id for s in book.sections),
            ]
        )
        key = hashlib.sha256(identity.encode()).hexdigest()[:12]
        data = {
            "lang": book.language,
            "bookKey": key,
            "sections": [
                {"id": s.id, "title": s.title, "summary": s.summary} for s in book.sections
            ],
            "glossary": [
                {
                    "id": f"~g{number}",
                    "rendering": t.rendering,
                    "term": t.term,
                    "definition": t.definition,
                    "section": t.section_id or "",
                }
                for number, t in enumerate(book.glossary)
            ],
            "pages": [{"route": f"~{name}", "title": text} for name, text in pages],
            "player": self.player,
            "ui": {key_: strings[key_] for key_ in _UI_KEYS},
        }
        script = _asset("site.js")
        if "</script" in script.lower():
            raise RuntimeError("site.js must not contain '</script'; it is inlined in the page.")
        values = {
            "LANG": escape(book.language, quote=True),
            "DIR": text_direction(book.language),
            "TITLE": title,
            "CSS": _asset("site.css"),
            "CODECSS": _code_css(),
            "JS": script,
            "DATA": _json_for_script(data),
            "SKIP": self._t("skip_to_content"),
            "MENU": self._t("menu"),
            "PROGRESS": self._t("progress"),
            "SEARCHPH": escape(strings["search_placeholder"], quote=True),
            "SEARCHLABEL": escape(strings["search_label"], quote=True),
            "CONTENTS": escape(strings["contents"], quote=True),
            "TOC": "".join(tocs),
            "PAGES": page_links,
            "TOOLS": tool_links,
            "VIEW": self._t("view_settings"),
            "BOOKMARK": escape(strings["bookmark_add"], quote=True),
            "KEYS": escape(strings["shortcuts"], quote=True),
            "THEME": self._t("theme_dark"),
            "KICKER": self._t("site_kicker"),
            "CARDS": "".join(cards),
            "LEGEND": legend,
            "SOURCES": self._t("sources"),
            "NSOURCES": str(len(book.sources)),
            "SOURCELIST": sources,
            "HOMEFOOT": f'<p class="note">{self.footer}</p>',
            "ARTICLES": "\n".join(articles),
            "PREV": self._t("previous"),
            "NEXT": self._t("next"),
            "READ": self._t("mark_read"),
            "MODELABEL": escape(strings["mode_label"], quote=True),
            "MODES": "".join(
                f'<button type="button" class="btn mode-btn" data-mode="{mode}" '
                'aria-pressed="false">'
                f"{self._t('mode_' + mode)}</button>"
                for mode in ("short", "normal", "deep")
            ),
            "EXPAND": self._t("expand_all"),
            "COLLAPSE": self._t("collapse_all"),
            "PLAYER": escape(strings["player"], quote=True),
            "ORIGINAL": self._t("open_original"),
            "CLOSE": self._t("close"),
            **{
                key.replace("_", "").upper(): escape(strings[key], quote=True)
                for key in (
                    "subs",
                    "subs_smaller",
                    "subs_larger",
                    "subs_up",
                    "subs_down",
                    "fullscreen",
                )
            },
            "CODEVIEW": escape(strings["code_fullscreen"], quote=True),
        }
        template = _asset("template.html")
        html = _PLACEHOLDER.sub(lambda m: values[m[1]], template)
        _reset(out_dir)
        copy_frames(book, out_dir)
        atomic_write_text(out_dir / "index.html", html)
