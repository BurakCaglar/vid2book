"""The intermediate format, its renderers and the two exporters."""

from __future__ import annotations

import os
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from tests.fakes import FIXTURES
from vid2book.document import (
    Book,
    Section,
    SourceVideo,
    TimestampRef,
    check_section,
    export_markdown,
    inspect_section,
    join_front_matter,
    make_ref,
    parse_ref,
    split_front_matter,
    tidy_section,
    to_html,
    to_portable_markdown,
)
from vid2book.document.book import Term
from vid2book.document.format import clock, iter_lines
from vid2book.document.site import InteractiveSiteBuilder
from vid2book.i18n import language_name, load_strings, text_direction
from vid2book.schemas import ConceptEdge, ConceptMap, ConceptNode

BODY = """# State

State is data a component remembers. {t}`fake:a@125`

## Updating state

Call the setter; never assign. <script>alert(1)</script> {t}`fake:b@3725`

```js
setCount(count + 1); // {t}`not a reference`
:::pitfall not a block
```

:::pitfall Mutating state
Assigning to `count` changes nothing on screen.

```js
count = count + 1;
```
:::

:::deep-dive Batching
Updates in one handler are applied together.
:::
"""


def link(ref: TimestampRef) -> str:
    return f"https://video.test/{ref.video_id.partition(':')[2]}?t={int(ref.seconds)}"


def snapshot(name: str, text: str) -> None:
    """Compare with a stored file; VID2BOOK_UPDATE_SNAPSHOTS=1 rewrites the files."""
    path = FIXTURES / "export" / name
    if os.environ.get("VID2BOOK_UPDATE_SNAPSHOTS"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    assert text == path.read_text(encoding="utf-8"), f"{name} differs from its snapshot"


# --- format ------------------------------------------------------------------------


def test_references_round_trip_and_reject_garbage() -> None:
    assert make_ref("yt:a-b_C", 125.9) == "yt:a-b_C@125"
    assert parse_ref("yt:a-b_C@125") == TimestampRef("yt:a-b_C", 125.0)
    for bad in ("yt:abc", "abc@12", "yt:a b@1", "yt:abc@1m", "../x@1", ""):
        assert parse_ref(bad) is None
    assert (clock(5), clock(125), clock(3725)) == ("0:05", "2:05", "1:02:05")


def test_code_fences_hide_markers_and_references() -> None:
    code = [line for line, is_code in iter_lines(BODY) if is_code]
    assert code[0] == "```js" and ":::pitfall not a block" in code
    facts = inspect_section(BODY)
    assert facts.title == "State"
    assert facts.headings == [(1, "State"), (2, "Updating state")]
    assert [str(ref) for ref in facts.refs] == ["fake:a@125", "fake:b@3725"]
    assert facts.blocks == ["pitfall", "deep-dive"] and facts.unclosed_blocks == 0
    assert facts.bad_refs == []


def test_check_section_reports_what_must_be_fixed() -> None:
    allowed = {"fake:a@125", "fake:b@3725"}
    assert check_section(BODY, allowed_refs=allowed) == []

    problems = check_section(BODY, allowed_refs={"fake:a@125"})
    assert len(problems) == 1 and "fake:b@3725" in problems[0]

    broken = "# T\n\nText {t}`nonsense` here.\n\n:::questions\nWhy?\n\n:::pitfall Open\n"
    problems = check_section(broken, allowed_refs=allowed)
    assert any("malformed" in problem for problem in problems)
    assert any("no timestamp references" in problem for problem in problems)
    assert any(":::questions" in problem for problem in problems)
    assert any("not closed" in problem for problem in problems)

    # A section without units has nothing to cite.
    assert check_section("# T\n\nText.\n", allowed_refs=set()) == []


def test_tidy_section_fixes_the_title_and_a_wrapping_fence() -> None:
    assert tidy_section("## Sub\ntext", "Title") == "# Title\n\n## Sub\ntext\n"
    assert tidy_section("# Other\n\ntext", "Title") == "# Title\n\ntext\n"
    assert tidy_section("```markdown\n# Title\n\ntext\n```", "Title") == "# Title\n\ntext\n"
    # A section that merely starts and ends with code keeps its fences.
    kept = tidy_section("```py\nx = 1\n```\n\nmiddle\n\n```py\ny = 2\n```", "Title")
    assert kept.count("```") == 4


def test_front_matter_round_trip() -> None:
    meta = {"format": 1, "id": "01-state", "title": "Durum: giriş", "language": "tr"}
    text = join_front_matter(meta, "# Durum\n\nMetin.\n")
    assert split_front_matter(text) == (meta, "# Durum\n\nMetin.\n")
    assert split_front_matter("# No front matter\n") == ({}, "# No front matter\n")
    assert split_front_matter("---\nnot: closed\n# Title\n")[0] == {}


# --- renderers ---------------------------------------------------------------------


def test_html_escapes_source_text_and_renders_blocks() -> None:
    html = to_html(BODY, link=link, strings=load_strings("en"))
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert 'href="https://video.test/a?t=125"' in html and "2:05</a>" in html
    assert 'title="Open the video at 1:02:05"' in html
    assert '<aside class="block block-pitfall">' in html and "Common mistake" in html
    assert '<details class="block block-deep-dive"><summary>' in html
    assert '<h2 id="updating-state">' in html
    # Inside code, block markers and references stay literal text.
    assert html.count("block-pitfall") == 1
    assert html.count('class="ts"') == 2


def test_portable_markdown_uses_only_standard_constructs() -> None:
    markdown = to_portable_markdown(BODY, link=link, strings=load_strings("tr"))
    assert "[▶ 2:05](https://video.test/a?t=125)" in markdown
    assert "> **Sık yapılan hata: Mutating state**" in markdown
    assert "> count = count + 1;" in markdown
    assert "> **Derinlemesine: Batching**" in markdown
    assert "\\<script>alert(1)\\</script>" in markdown
    # Untouched inside the code block, and no custom syntax left outside it.
    assert "setCount(count + 1); // {t}`not a reference`" in markdown
    outside = [line for line, is_code in iter_lines(markdown) if not is_code]
    assert not any(line.startswith(":::") or "{t}`" in line for line in outside)


def test_interface_strings_fall_back_to_english() -> None:
    assert load_strings("tr")["pitfall"] == "Sık yapılan hata"
    assert load_strings("tr-TR")["contents"] == "İçindekiler"
    assert load_strings("xx")["pitfall"] == "Common mistake"
    assert set(load_strings("tr")) == set(load_strings("en"))
    assert (text_direction("ar"), text_direction("fa-IR"), text_direction("tr")) == (
        "rtl",
        "rtl",
        "ltr",
    )
    assert language_name("tr") == "Turkish (tr)" and "'xx'" in language_name("xx")


# --- exporters ---------------------------------------------------------------------


@pytest.fixture
def book() -> Book:
    sources = (
        SourceVideo("fake:a", "Lesson A", "https://video.test/a", "Channel", date(2026, 1, 5)),
        SourceVideo("fake:b", "Lesson B <b>", "https://video.test/b"),
    )
    sections = (
        Section("01-state", 1, "State", "What state is.", BODY, ("fake:a", "fake:b")),
        Section(
            "02-effects", 2, "Effects", "", "# Effects\n\nLater. {t}`fake:b@10`\n", ("fake:b",)
        ),
    )
    return Book(
        title="Fake Book",
        language="en",
        sections=sections,
        sources=sources,
        generated_at=datetime(2026, 11, 11, 12, 0, tzinfo=UTC),
        tool_version="0.0.0",
        link=link,
    )


def test_markdown_export_snapshot(book: Book, tmp_path: Path) -> None:
    entry = export_markdown(book, tmp_path / "md")
    assert entry.name == "README.md"
    assert sorted(path.name for path in entry.parent.iterdir()) == [
        "01-state.md",
        "02-effects.md",
        "README.md",
        "references.md",
    ]
    snapshot("README.md", entry.read_text(encoding="utf-8"))
    snapshot("01-state.md", (entry.parent / "01-state.md").read_text(encoding="utf-8"))


def test_site_export_writes_one_page(book: Book, tmp_path: Path) -> None:
    out = tmp_path / "site"
    (out / "stale.html").parent.mkdir(parents=True)
    (out / "stale.html").write_text("old", encoding="utf-8")
    entry = InteractiveSiteBuilder().build(book, out)
    assert entry == out / "index.html"
    assert sorted(path.name for path in out.iterdir()) == ["index.html"]
    page = entry.read_text(encoding="utf-8")
    assert "Lesson B &lt;b&gt;" in page and "Lesson B <b>" not in page
    assert 'src="http' not in page and "@import" not in page


def test_site_marks_right_to_left_languages(book: Book, tmp_path: Path) -> None:
    arabic = Book(**{**book.__dict__, "language": "ar"})
    page = InteractiveSiteBuilder().build(arabic, tmp_path / "site").read_text(encoding="utf-8")
    assert 'lang="ar" dir="rtl"' in page


@pytest.fixture
def series_book(book: Book) -> Book:
    """The same book with a glossary, a concept map and per-video pages."""
    first, second = book.sections
    sections = (
        Section(**{**first.__dict__, "video": book.sources[0]}),
        Section(**{**second.__dict__, "video": book.sources[1]}),
    )
    concept_map = ConceptMap(
        language="en",
        nodes=[
            ConceptNode(section="01-state", title="State", terms=["state"]),
            ConceptNode(section="02-effects", title="Effects", terms=["<effect>"]),
        ],
        edges=[
            ConceptEdge(source="01-state", target="02-effects", kind="prerequisite"),
            ConceptEdge(source="01-state", target="02-effects", kind="uses", terms=["state"]),
        ],
        generated_at=datetime(2026, 11, 11, 12, 0, tzinfo=UTC),
    )
    glossary = (
        Term("<effect>", "side effect", "Work done after rendering.", "02-effects", "Effects"),
        Term("state", "state", "Data that changes over time.", "01-state", "State"),
    )
    return Book(
        **{
            **book.__dict__,
            "sections": sections,
            "mode": "per-video",
            "glossary": glossary,
            "concept_map": concept_map,
        }
    )


def test_glossary_and_concept_map_markdown_snapshot(series_book: Book, tmp_path: Path) -> None:
    entry = export_markdown(series_book, tmp_path / "md")
    out = entry.parent
    assert {"glossary.md", "concept-map.md"} <= {path.name for path in out.iterdir()}
    assert "- [Glossary](glossary.md)" in entry.read_text(encoding="utf-8")
    assert "**Source video:** [Lesson A]" in (out / "01-state.md").read_text(encoding="utf-8")
    snapshot("glossary.md", (out / "glossary.md").read_text(encoding="utf-8"))
    snapshot("concept-map.md", (out / "concept-map.md").read_text(encoding="utf-8"))


def test_glossary_and_concept_map_in_the_site(series_book: Book, tmp_path: Path) -> None:
    page = (
        InteractiveSiteBuilder().build(series_book, tmp_path / "site").read_text(encoding="utf-8")
    )
    assert "&lt;effect&gt;" in page and "<effect>" not in page
    assert 'href="#/~glossary"' in page and 'href="#/~concept-map"' in page


def test_no_glossary_page_without_a_glossary(book: Book, tmp_path: Path) -> None:
    page = InteractiveSiteBuilder().build(book, tmp_path / "site").read_text(encoding="utf-8")
    assert 'href="#/~glossary"' not in page


def test_lexer_errors_are_not_shown_as_errors() -> None:
    body = "```http\nPUT http://localhost:5206/api/product/1\nContent-Type: application/json\n```\n"
    html = to_html(body, link=link, strings={})
    assert 'class="err"' not in html and "PUT http://localhost:5206/api/product/1" in html
