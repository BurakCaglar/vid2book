"""The interactive site: one self-contained page built on the Book model."""

from __future__ import annotations

import json
import os
import re
from dataclasses import replace
from datetime import UTC, date, datetime
from html import unescape
from pathlib import Path
from typing import Any

import pytest

from tests.fakes import FIXTURES
from vid2book.document import Book, Section, SourceVideo, TimestampRef
from vid2book.document.book import Term
from vid2book.document.site import InteractiveSiteBuilder
from vid2book.errors import WorkspaceError
from vid2book.i18n import load_strings
from vid2book.schemas import ConceptEdge, ConceptMap, ConceptNode

LONG_CODE = "\n".join(f"line_{n} = {n}" for n in range(1, 21))

BODY = f"""# State

State is data a component remembers. {{t}}`fake:a@5` <script>alert(1)</script>

## Updating state

Call the setter. {{t}}`fake:b@3725`

```py
{LONG_CODE}
```

```{{objectives}}
items:
  - Update state with the setter
```

```{{quiz}}
questions:
  - type: mcq
    prompt: "Which call updates `count`? <script>x</script>"
    options:
      - {{text: "setCount(1)", correct: true, why: "The setter schedules a render."}}
      - {{text: "count = 1", why: "Assignment changes nothing on screen."}}
  - type: code
    prompt: What is logged?
    language: js
    code: |
      console.log(1 + 1);
    options:
      - {{text: "2", correct: true, why: Addition.}}
      - {{text: "11", why: Not strings.}}
  - type: ordering
    prompt: Order the steps.
    items: [Install, Configure, Run]
  - type: matching
    prompt: Match.
    pairs:
      - {{left: GET, right: Read}}
      - {{left: POST, right: Create}}
  - type: cloze
    prompt: Fill the gap.
    text: "Call [[useState|React.useState]] at the top level."
  - type: open
    prompt: Explain state in your own words.
    answer: State is data a component remembers.
```

```{{diagram}}
type: flow
caption: "Render <cycle>"
nodes:
  - {{id: event, label: "Event <b>"}}
  - {{id: render, label: Render, shape: round}}
edges:
  - {{from: event, to: render, label: setState}}
```

````{{exercise}}
level: easy
title: Counter
task: |
  Write a counter.
hints: [Use the setter.]
solution: |
  ```js
  setCount(c => c + 1);
  ```
````

```{{correction}}
type: outdated
claim: Class components are the way to hold state.
correct: Function components with hooks are the current way.
refs: ["fake:b@30"]
confidence: high
as_of: "2026-06"
```

```{{objectives}}
title: Extra
origin: model
because: The video never states the goal.
items:
  - Know when to batch
```

### Details

```{{compare}}
columns: [Aspect, useState, useReducer]
rows:
{chr(10).join(f"  - [Row {n}, A{n}, B{n}]" for n in range(1, 10))}
```

```{{stepper}}
diagram:
  type: flow
  nodes:
    - {{id: a, label: A}}
    - {{id: b, label: B}}
  edges:
    - {{from: a, to: b}}
steps:
  - {{title: Start, focus: [a]}}
  - {{title: End, focus: [b], code: "x = 1", language: py}}
```

:::pitfall Mutating state
Assigning to `count` changes nothing on screen.
:::

:::deep-dive Batching
Updates in one handler are applied together.
:::

:::supplement Extra background
Added by the model.
:::

```{{summary}}
points: [State survives renders.]
```
"""

SECOND = "# Effects\n\nLater. {t}`fake:b@10`\n\n## Details\n\nSame heading as before.\n"


def link(ref: TimestampRef) -> str:
    return f"https://video.test/{ref.video_id.partition(':')[2]}?t={int(ref.seconds)}"


def embed(ref: TimestampRef) -> str | None:
    if ref.video_id != "fake:a":
        return None
    return f"https://player.test/embed/a?start={int(ref.seconds)}"


def make_book(language: str = "en", **changes: Any) -> Book:
    sources = (
        SourceVideo(
            "fake:a",
            "Lesson A <script>",
            "https://video.test/a",
            "Channel <b>",
            date(2026, 1, 5),
            links=("https://docs.test/x", "javascript:alert(1)", "https://github.test/o/r"),
            repo_links=("https://github.test/o/r",),
        ),
        SourceVideo("fake:b", "Lesson B", "https://video.test/b"),
    )
    sections = (
        Section("01-state", 1, "State <script>", "What <state> is.", BODY, ("fake:a", "fake:b")),
        Section("02-effects", 2, "Effects", "", SECOND, ("fake:b",), sources[1]),
    )
    concept_map = ConceptMap(
        language=language,
        nodes=[
            ConceptNode(section="01-state", title="State", terms=["state"]),
            ConceptNode(section="02-effects", title="Effects", terms=["<effect>"]),
        ],
        edges=[ConceptEdge(source="01-state", target="02-effects", kind="prerequisite")],
        generated_at=datetime(2026, 11, 11, 12, 0, tzinfo=UTC),
    )
    glossary = (
        Term("<effect>", "side effect", "Work <i>after</i> rendering.", "02-effects", "Effects"),
        Term("state", "state", "Data that changes.", "01-state", "State <script>"),
    )
    book = Book(
        title="Fake <Book>",
        language=language,
        sections=sections,
        sources=sources,
        generated_at=datetime(2026, 11, 11, 12, 0, tzinfo=UTC),
        tool_version="0.0.0",
        link=link,
        glossary=glossary,
        concept_map=concept_map,
        embed=embed,
    )
    return replace(book, **changes) if changes else book


def build(book: Book, tmp_path: Path) -> str:
    entry = InteractiveSiteBuilder().build(book, tmp_path / "site")
    return entry.read_text(encoding="utf-8")


def stable(html: str) -> str:
    """The page without what changes for reasons unrelated to its structure: the SVG
    drawing, the stylesheet and the script."""
    html = re.sub(r"<svg\b.*?</svg>", "<!-- svg -->", html, flags=re.DOTALL)
    html = re.sub(r"<style>.*?</style>", "<style><!-- css --></style>", html, flags=re.DOTALL)
    start = html.rindex("<script>\n")
    return html[:start] + "<script><!-- js --></script>\n</body>\n</html>\n"


def snapshot(name: str, text: str) -> None:
    path = FIXTURES / "site" / name
    if os.environ.get("VID2BOOK_UPDATE_SNAPSHOTS"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    assert text == path.read_text(encoding="utf-8"), f"{name} differs from its snapshot"


def page_data(html: str) -> Any:
    match = re.search(r'<script type="application/json" id="data">(.*?)</script>', html, re.S)
    assert match is not None
    return json.loads(match[1])


def test_one_self_contained_file(tmp_path: Path) -> None:
    out = tmp_path / "site"
    out.mkdir()
    (out / "stale.html").write_text("old", encoding="utf-8")
    entry = InteractiveSiteBuilder().build(make_book(), out)
    assert entry == out / "index.html"
    assert [path.name for path in out.iterdir()] == ["index.html"]
    html = entry.read_text(encoding="utf-8")
    assert html.startswith("<!doctype html>") and '<html lang="en" dir="ltr"' in html
    assert "<style>" in html and "hashchange" in html and "pre.code" in html
    assert InteractiveSiteBuilder.name == "native"


def test_site_snapshot(tmp_path: Path) -> None:
    snapshot("index.html", stable(build(make_book(), tmp_path)))


def test_untrusted_strings_are_escaped(tmp_path: Path) -> None:
    html = build(make_book(), tmp_path)
    # Only our three scripts: theme, data, application.
    assert html.count("<script") == 3
    for raw in ("<script>alert", "Lesson A <script>", "Channel <b>", "Fake <Book>", "<effect>"):
        assert raw not in html
    assert "Lesson A &lt;script&gt;" in html and "State &lt;script&gt;" in html

    data_script = re.search(r'id="data">(.*?)</script>', html, re.S)
    assert data_script is not None and not set("<>&") & set(data_script[1])
    data = page_data(html)
    assert any(item["title"] == "State <script>" for item in data["sections"])
    assert any(item["rendering"] == "<effect>" for item in data["glossary"])


def test_json_cannot_break_out_of_script(tmp_path: Path) -> None:
    book = make_book(title="</script><img src=x onerror=alert(1)> \u2028 &")
    html = build(book, tmp_path)
    assert html.count("</script>") == 3 and "</script><img" not in html
    data_script = re.search(r'id="data">(.*?)</script>', html, re.S)
    assert data_script is not None and "\u2028" not in data_script[1]
    assert page_data(html)["bookKey"]


def test_urls_are_checked_and_nothing_is_fetched(tmp_path: Path) -> None:
    html = build(make_book(), tmp_path)
    urls = set(re.findall(r'(?:href|src)="(https?://[^"]+)"', html))
    allowed = ("https://video.test/", "https://docs.test/", "https://github.test/")
    assert urls and all(url.startswith(allowed) for url in urls)
    assert "javascript:" not in html
    assert not re.search(r"@import|url\(\s*['\"]?https?:|<link\b|<iframe\b", html)
    # The player URL lives in the data, never derived by the page.
    assert page_data(html)["player"] == {
        "fake:a@5": "https://player.test/embed/a?start=5",
    }

    unsafe = make_book(link=lambda _ref: "javascript:alert(1)", embed=lambda _ref: "ftp://x/y")
    html = build(unsafe, tmp_path)
    assert "javascript:" not in html and page_data(html)["player"] == {}


def test_learning_blocks_and_hooks_for_the_script(tmp_path: Path) -> None:
    html = build(make_book(), tmp_path)
    for needle in (
        'class="q" data-type="mcq"',
        'data-type="ordering"',
        'data-type="open"',
        'class="q-model-answer"',
        'data-type="matching"',
        'class="q-gap"',
        'class="lb-stepper"',
        'data-focus="a"',
        'class="lb lb-correction"',
        'class="block block-pitfall"',
        'class="block block-deep-dive"',
        'class="block block-supplement"',
        'class="table-wrap"',
        'class="ts"',
        'data-video="fake:a"',
        'data-mode="normal"',
    ):
        assert needle in html, needle
    # The legend appears because the book has a supplement.
    assert 'class="legend"' in html
    assert "Mind map" in html and 'class="mm-tree"' in html
    assert 'rel="noopener nofollow noreferrer"' in html


def test_mind_map_data_is_present_and_escaped(tmp_path: Path) -> None:
    html = build(make_book(), tmp_path)
    match = re.search(r'<section class="mm" data-tree="([^"]*)"', html)
    assert match is not None
    raw = match[1]
    assert "<" not in raw and ">" not in raw and "&lt;script&gt;" in raw
    tree = json.loads(unescape(raw))
    assert tree["l"] == "State <script>" and tree["h"] == "#/01-state"
    labels: list[str] = []
    notes: list[str] = []

    def walk(node: dict[str, Any]) -> None:
        labels.append(node["l"])
        assert node["h"].startswith("#/01-state") and isinstance(node["t"], bool)
        assert isinstance(node["n"], str)
        notes.append(node["n"])
        for child in node["c"]:
            walk(child)

    walk(tree)
    assert "Updating state" in labels and len(labels) > 2
    assert "What <state> is." in notes  # plain text in the data, escaped in the attribute
    assert "What &lt;state&gt; is." in raw
    # The fallback list stays escaped too.
    assert "State &lt;script&gt;</a>" in html


def test_pages_only_when_they_have_content(tmp_path: Path) -> None:
    full = build(make_book(), tmp_path)
    for route in ("glossary", "concept-map", "references", "corrections"):
        assert f'data-route="~{route}"' in full
    assert "Class components are the way" in full and "Go to section" in full

    bare = replace(
        make_book(),
        glossary=(),
        concept_map=None,
        sources=(),
        sections=(Section("only", 1, "Only", "", "# Only\n\nPlain text.\n"),),
    )
    html = build(bare, tmp_path)
    # The reader's own pages (review, notes) are always there; nothing else is.
    assert set(re.findall(r'data-route="([^"]*)"', html)) == {"only", "~review", "~notes"}
    assert 'class="mm-tree"' not in html and 'class="legend"' not in html
    assert page_data(html)["pages"] == []


def test_ids_are_unique_across_sections(tmp_path: Path) -> None:
    html = build(make_book(), tmp_path)
    ids = re.findall(r'\sid="([^"]*)"', html)
    doubles = sorted({value for value in ids if ids.count(value) > 1})
    assert doubles == []
    assert "01-state--details" in ids and "02-effects--details" in ids


def test_unsafe_section_ids_are_refused(tmp_path: Path) -> None:
    book = make_book()
    bad = replace(book, sections=(Section("~glossary", 1, "X", "", "# X\n\ntext\n"),))
    with pytest.raises(WorkspaceError):
        InteractiveSiteBuilder().build(bad, tmp_path / "site")


def test_english_and_turkish_use_their_own_strings(tmp_path: Path) -> None:
    english = build(make_book("en"), tmp_path / "en")
    turkish = build(make_book("tr"), tmp_path / "tr")
    en, tr = load_strings("en"), load_strings("tr")
    own = [value for key, value in tr.items() if value != en[key] and len(value) > 5]
    assert own
    assert not [value for value in own if value in english]
    for expected in (
        "Kısa",
        "Derin",
        "Kavram haritası",
        "Kaynakça",
        "Düzeltmeler",
        "Zihin haritası",
    ):
        assert expected in turkish
    assert '<html lang="tr" dir="ltr"' in turkish
    for turkish_only in ("Kısa", "Okuma modu", "Bölüm", "Sözlük"):
        assert turkish_only not in english
    # The script's own strings come from the language file, not from code.
    ui = page_data(turkish)["ui"]
    assert ui["copy"] == tr["copy"]


def test_right_to_left_language(tmp_path: Path) -> None:
    html = build(make_book("ar"), tmp_path)
    assert '<html lang="ar" dir="rtl"' in html
    assert "html[dir=rtl] #prev::before" in html


def test_script_has_policy_table_and_popover_strings(tmp_path: Path) -> None:
    html = build(make_book(), tmp_path)
    assert "var POLICY = {" in html and "role', 'dialog'" in html
    for key in ("mm_go", "mm_sub_one", "mm_sub_many", "quiz_count_one", "quiz_count_many"):
        assert f'"{key}"' in html, key


def bare_book(body: str) -> Book:
    return replace(
        make_book(),
        glossary=(),
        concept_map=None,
        sources=(),
        sections=(Section("t", 1, "T", "", body),),
    )


def test_reader_tool_pages_and_strings(tmp_path: Path) -> None:
    html = build(make_book("tr"), tmp_path)
    for name in ("review", "notes"):
        assert f'id="v-{name}" data-route="~{name}"' in html
        assert f'id="{name}-body"' in html and f'id="badge-{name}"' in html
    assert 'id="hl-pop"' in html and '<dialog id="dlg">' in html and 'id="view-pop"' in html
    data, tr = page_data(html), load_strings("tr")
    for key in ("review_good", "hl_strike", "page_of", "export_json", "resume", "drag_reorder"):
        assert data["ui"][key] == tr[key]
    # Terms carry their section so the review queue can add them once it is read.
    assert data["glossary"] and all("section" in g for g in data["glossary"])
    # Display settings are applied before the page is drawn.
    assert "data-layout" in html.split("</script>", 1)[0]


def test_titled_code_snippets_carry_their_name(tmp_path: Path) -> None:
    body = (
        '# T\n\n```python title="app.py"\nprint(1)\n```\n\n'
        "```json title=<b>x\n{}\n```\n\n```python\nplain()\n```\n"
    )
    html = build(bare_book(body), tmp_path)
    assert 'data-title="app.py"' in html
    assert 'data-title="&lt;b&gt;x"' in html and "<b>x" not in html
    assert html.count("data-title=") == 2


def test_wide_diagrams_get_a_top_down_copy_for_phones(tmp_path: Path) -> None:
    diagram = (
        "```{diagram}\ntype: flow\ndirection: right\ncaption: C\nnodes:\n"
        "  - {id: a, label: A}\n  - {id: b, label: B}\nedges:\n  - {from: a, to: b}\n```\n"
    )
    html = build(bare_book(f"# T\n\n{diagram}"), tmp_path)
    ids = re.findall(r'<svg id="([^"]+)" class="(dg-wide|dg-narrow)"', html)
    assert [cls for _id, cls in ids] == ["dg-wide", "dg-narrow"]
    assert len({svg_id for svg_id, _cls in ids}) == 2
    down_body = "# T\n\n" + diagram.replace("direction: right", "direction: down")
    down = build(bare_book(down_body), tmp_path)
    assert 'class="dg-narrow"' not in down
