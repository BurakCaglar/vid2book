"""Learning blocks: syntax, schemas and validators, renderers, derived aids."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from vid2book.document import Book, Section, SourceVideo, TimestampRef, export_markdown
from vid2book.document.blocks import REGISTRY, Correction, Quiz, parse_block
from vid2book.document.book import Term
from vid2book.document.derived import corrections, mind_map, references
from vid2book.document.format import (
    LEARNING_KINDS,
    check_section,
    inspect_section,
    iter_learning_blocks,
    learning_kind,
)
from vid2book.document.render import to_html, to_portable_markdown
from vid2book.i18n import load_strings


def link(ref: TimestampRef) -> str:
    return f"https://video.test/{ref.video_id.split(':')[1]}?t={int(ref.seconds)}"


QUIZ = """questions:
  - type: mcq
    prompt: "Which call updates `count`? <script>x</script>"
    objective: 1
    options:
      - {text: "setCount(1)", correct: true, why: "The setter schedules a render. {t}`fake:a@12`"}
      - {text: "count = 1", why: "Assignment changes nothing on screen."}
  - type: code
    prompt: What is logged?
    language: js
    code: |
      console.log(1 + 1);
    options:
      - {text: "2", correct: true, why: Addition.}
      - {text: "11", why: Not strings.}
  - type: ordering
    prompt: Order the steps.
    items: [Install, Configure, Run]
  - type: matching
    prompt: Match.
    pairs:
      - {left: GET, right: Read}
      - {left: POST, right: Create}
  - type: cloze
    prompt: Fill the gap.
    text: "Call [[useState|React.useState]] at the top level."
    explanation: Hooks run in order.
"""

BODY = f"""# State

Intro. {{t}}`fake:a@5`

## Updating state

```{{objectives}}
items:
  - Update state with the setter
```

```{{quiz}}
{QUIZ}```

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

### Details

```{{compare}}
columns: [Aspect, useState, useReducer]
rows:
  - [Size, Small, Large]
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

```{{summary}}
points: [State survives renders.]
```

```{{docs}}
items:
  - {{name: "React docs", url: "https://react.dev/reference", note: "The API reference."}}
refs: [fake:a@5]
```
"""


def test_fences_name_learning_blocks() -> None:
    assert learning_kind("{quiz}") == "quiz" and learning_kind(" {quiz} ") == "quiz"
    assert learning_kind("python") is None and learning_kind("{Quiz}") is None
    assert tuple(REGISTRY) == LEARNING_KINDS
    blocks = list(iter_learning_blocks(BODY))
    assert [raw.kind for raw in blocks] == [
        "objectives",
        "quiz",
        "diagram",
        "exercise",
        "correction",
        "compare",
        "stepper",
        "summary",
        "docs",
    ]
    lines = BODY.splitlines()
    assert all(lines[raw.line - 1].lstrip("`").startswith("{") for raw in blocks)
    assert all(lines[raw.end - 1] in ("```", "````") for raw in blocks)
    # The exercise's inner code fence belongs to the YAML text.
    assert "setCount(c => c + 1);" in blocks[3].text


def test_a_block_inside_a_code_fence_is_code() -> None:
    body = "````markdown\n```{quiz}\nquestions: []\n```\n````\n"
    assert list(iter_learning_blocks(body)) == []
    unclosed = list(iter_learning_blocks("```{summary}\npoints: [a]\n"))
    assert [(raw.kind, raw.line, raw.end) for raw in unclosed] == [("summary", 1, 2)]


def test_inspect_collects_references_inside_blocks() -> None:
    facts = inspect_section(BODY + '\n```{summary}\npoints: ["{t}`broken`"]\n```\n')
    assert {str(ref) for ref in facts.refs} == {"fake:a@5", "fake:a@12", "fake:b@30"}
    assert facts.bad_refs == ["broken"]
    assert len(facts.learning) == 10


def test_check_section_gates_and_validates_learning_blocks() -> None:
    allowed = {"fake:a@5", "fake:a@12", "fake:b@30"}
    problems = check_section(BODY, allowed_refs=allowed)
    assert "Block `{diagram}` is not available; use only the listed blocks." in problems
    assert check_section(BODY, allowed_refs=allowed, allowed_learning=LEARNING_KINDS) == []
    broken = "# T\n\n```{summary}\npoints: []\n```\n"
    problems = check_section(broken, allowed_refs=(), allowed_learning=LEARNING_KINDS)
    assert len(problems) == 1 and problems[0].startswith("Block `{summary}` on line 3: `points`")


@pytest.mark.parametrize(
    ("kind", "text", "expected"),
    [
        ("poll", "a: 1", "Unknown block kind `poll`."),
        ("summary", "points: [a", "The YAML body cannot be read (line 1)."),
        ("summary", "- a", "The body must be a YAML mapping (`key: value` lines)."),
        ("summary", "points: [a]\ncolor: red", "`color`: Extra inputs are not permitted"),
        ("summary", "points: [a]\norigin: model", "A block added by the model needs `because`"),
        ("summary", "points: [a, b, c, d, e, f, g]", "A summary has at most 6 points; it has 7."),
        ("compare", "columns: [a, b]\nrows: [[x]]", "Row 1 has 1 cells; the table has 2."),
        (
            "quiz",
            "questions:\n- {type: mcq, prompt: p, options: [{text: a, why: w}, {text: b, why: w}]}",
            "Question 1: No option is marked `correct: true`.",
        ),
        (
            "quiz",
            "questions:\n- {type: cloze, prompt: p, text: no gaps}",
            "Question 1: The text has no gap; mark each with `[[answer]]`.",
        ),
        ("quiz", "questions:\n- {type: ordering, prompt: p, items: [a, a]}", "Question 1: Item"),
        (
            "diagram",
            "type: tree\nnodes: [{id: a, label: A}, {id: b, label: B}]",
            "A tree has exactly one node without `parent`; it has 2.",
        ),
        (
            "diagram",
            "type: tree\nnodes: [{id: a, label: A, parent: b}, {id: b, label: B, parent: a}]",
            "A tree has exactly one node without `parent`; it has 0.",
        ),
        (
            "diagram",
            "type: flow\nnodes: [{id: a, label: A}]\nedges: [{from: a, to: z}]",
            "Edge end `z` is not a node.",
        ),
        ("diagram", "type: sequence\nnodes: [{id: a, label: A}]", "needs messages"),
        ("diagram", "type: flow\nnodes: [{id: 1a, label: A}]", "is not a simple name"),
        (
            "stepper",
            "steps: [{title: a, focus: [x]}, {title: b}]",
            "Step 1 has `focus` but the block has no `diagram`.",
        ),
        ("correction", "type: error\nclaim: c\ncorrect: d", "cites at least 1 timestamp"),
        (
            "correction",
            "type: conflict\nclaim: c\ncorrect: d\nrefs: ['fake:a@1']",
            "cites at least 2 timestamp",
        ),
    ],
)
def test_block_problems(kind: str, text: str, expected: str) -> None:
    _block, problems = parse_block(kind, text)
    assert any(problem.startswith(expected) or expected in problem for problem in problems), (
        problems
    )


def test_yaml_scalars_stay_text() -> None:
    block, problems = parse_block("compare", "columns: [Flag, Value]\nrows: [[no, 1.10]]")
    assert problems == [] and block is not None
    assert block.model_dump()["rows"] == [["no", "1.10"]]
    nodes = "nodes: [{id: a, label: on}, {id: b, label: B}]"
    sequence = f"type: sequence\n{nodes}\nedges: [{{from: a, to: b, reply: true}}]"
    block, problems = parse_block("diagram", sequence)
    assert problems == [] and block is not None


def test_html_renders_every_kind_and_escapes_source_text() -> None:
    strings = load_strings("en")
    html = to_html(BODY, link=link, strings=strings, id_prefix="s1--")
    for kind in set(LEARNING_KINDS) - {"mindmap"}:  # mindmap: see its own test
        assert f'class="lb lb-{kind}"' in html
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "Event &lt;b&gt;" in html and "Render &lt;cycle&gt;" in html
    assert 'id="s1--updating-state"' in html and 'id="s1--b2"' in html
    assert 'id="s1--b2-q1"' in html and 'data-correct="true"' in html
    assert 'data-answers="[&quot;useState&quot;, &quot;React.useState&quot;]"' in html
    assert 'data-variant="outdated"' in html and 'data-origin="model"' in html
    assert 'data-focus="a"' in html and 'data-node="event"' in html
    assert html.count('<details class="q-answer">') == 5
    assert 'href="https://video.test/a?t=12"' in html
    # Inside a learning block, a nested `{kind}` fence is plain code.
    nested = "```{exercise}\ntask: t\nsolution: |\n  ```{summary}\n  points: [a]\n  ```\n```\n"
    inner = to_html(nested, link=link, strings=strings)
    assert inner.count('class="lb ') == 1 and "points: [a]" in inner


def test_html_shows_invalid_blocks_as_a_warning() -> None:
    html = to_html("```{summary}\npoints: []\n```\n", link=link, strings=load_strings("en"))
    assert 'class="lb lb-invalid"' in html and "This block could not be shown" in html


def test_portable_markdown_puts_answers_after_the_body() -> None:
    md = to_portable_markdown(BODY, link=link, strings=load_strings("en"))
    body, _, answers = md.partition("\n## Answers\n")
    assert "> **Check yourself**" in md and "Which call updates" in body
    assert "\\<script>" in md and " <script>" not in md
    assert "```mermaid" in body and "*Render \\<cycle\\>*" in body
    assert "setCount(1)" in answers and "**Solution: Counter**" in answers
    assert "[▶ 0:12](https://video.test/a?t=12)" in answers
    assert "Use \\_\\_\\_\\_\\_ at the top level." not in body  # the gap text is replaced
    assert "Call \\_\\_\\_\\_\\_ at the top level." in body
    assert "*Out of date*" in body and "[▶ 0:30](https://video.test/b?t=30)" in body
    assert "| Aspect | useState | useReducer |" in body


@pytest.fixture
def book() -> Book:
    sources = (
        SourceVideo(
            "fake:a",
            "Lesson A",
            "https://video.test/a",
            "Channel",
            date(2026, 1, 5),
            links=("https://docs.test/state", "javascript:alert(1)", "https://git.test/repo"),
            repo_links=("https://git.test/repo",),
        ),
        SourceVideo(
            "fake:b", "Lesson B", "https://video.test/b", links=("https://docs.test/state",)
        ),
    )
    sections = (Section("01-state", 1, "State", "", BODY, ("fake:a", "fake:b")),)
    return Book(
        title="Book",
        language="en",
        sections=sections,
        sources=sources,
        generated_at=datetime(2026, 11, 16, tzinfo=UTC),
        tool_version="0.0.0",
        link=link,
        glossary=(Term("Setter", "setter", "Updates state.", "01-state", "State"),),
    )


def test_mind_map_hangs_terms_under_their_heading(book: Book) -> None:
    tree = mind_map(book.sections[0], book.glossary)
    assert tree.label == "State" and tree.anchor == ""
    [updating] = tree.children
    assert (updating.label, updating.anchor) == ("Updating state", "updating-state")
    assert [(child.label, child.is_term) for child in updating.children] == [
        ("Details", False),
        ("Setter", True),
    ]


def test_references_keep_web_links_only(book: Book) -> None:
    refs = references(book)
    assert refs.repositories == ("https://git.test/repo",)
    assert [(group.video.video_id, group.links) for group in refs.links] == [
        ("fake:a", ("https://docs.test/state",)),
        ("fake:b", ("https://docs.test/state",)),
    ]


def test_corrections_and_references_pages(book: Book, tmp_path: Path) -> None:
    [(section, correction)] = corrections(book)
    assert section.id == "01-state" and isinstance(correction, Correction)
    entry = export_markdown(book, tmp_path / "md")
    names = sorted(path.name for path in entry.parent.iterdir())
    assert names == ["01-state.md", "README.md", "corrections.md", "glossary.md", "references.md"]
    page = (entry.parent / "corrections.md").read_text(encoding="utf-8")
    assert "## [State](01-state.md)" in page and "Function components with hooks" in page
    refs = (entry.parent / "references.md").read_text(encoding="utf-8")
    assert "<https://docs.test/state>" in refs and "<https://git.test/repo>" in refs
    assert "javascript:" not in refs
    section_page = (entry.parent / "01-state.md").read_text(encoding="utf-8")
    assert "**Mind map**" in section_page and "    - *Setter*" in section_page
    plain = replace(book, sections=(replace(book.sections[0], body="# State\n"),))
    names = sorted(p.name for p in export_markdown(plain, tmp_path / "plain").parent.iterdir())
    assert "corrections.md" not in names


def test_quiz_order_is_shuffled_reproducibly() -> None:
    block, _ = parse_block("quiz", QUIZ)
    assert isinstance(block, Quiz)
    first = to_html(f"```{{quiz}}\n{QUIZ}```\n", link=link, strings={})
    second = to_html(f"```{{quiz}}\n{QUIZ}```\n", link=link, strings={})
    assert first == second
    positions = first.split('class="q-items"')[1].split("</ol>")[0]
    assert positions.index('data-position="0"') > 0  # not in the original order


def test_yaml_aliases_are_refused_and_null_means_none() -> None:
    _block, problems = parse_block("summary", "a: &x [1, 2]\npoints: *x")
    assert problems == ["YAML anchors and aliases (`&name`, `*name`) are not allowed."]
    text = "questions:\n- {type: ordering, prompt: p, items: [a, b], objective: null}"
    block, problems = parse_block("quiz", text)
    assert problems == [] and isinstance(block, Quiz)
    assert block.questions[0].objective is None


def test_markdown_diagram_caption_is_plain_text() -> None:
    body = "```{diagram}\ntype: timeline\ncaption: Use *args\nnodes: [{id: a, label: A}]\n```\n"
    assert "*Use \\*args*" in to_portable_markdown(body, link=link, strings={})


def test_open_questions_hide_the_model_answer() -> None:
    text = (
        "```{quiz}\nquestions:\n- type: open\n  prompt: Why order middleware?\n"
        "  answer: |\n    The first one sees the request first.\n\n    ```cs\n    app.Use(x);\n"
        "    ```\n```\n"
    )
    body = text.replace("```{quiz}", "````{quiz}").rsplit("```", 1)[0] + "````\n"
    html = to_html(body, link=link, strings=load_strings("en"))
    answer = html.split('<details class="q-answer">')[1]
    assert 'data-type="open"' in html and "q-model-answer" in answer
    assert "The first one sees" not in html.split('<details class="q-answer">')[0]
    md = to_portable_markdown(body, link=link, strings=load_strings("en"))
    prompt, _, answers = md.partition("## Answers")
    assert "The first one sees" not in prompt
    assert "1. The first one sees the request first.\n\n   ```cs\n   app.Use(x);" in answers


def test_mind_map_nodes_carry_short_notes() -> None:
    body = (
        "# T\n\nIntro text.\n\n## Part one\n\nFirst sentence here. "
        + "Long words " * 30
        + "{t}`fake:a@1`\n\n### Deeper\n\n:::pitfall X\nNot a lead.\n:::\n\nThe lead.\n"
    )
    section = Section("01", 1, "T", "Section summary.", body)
    tree = mind_map(section, (Term("Lead", "lead", "A definition.", "01", "T"),))
    assert tree.note == "Section summary."
    [part] = [child for child in tree.children if not child.is_term]
    assert part.note == "First sentence here."
    [deeper] = part.children
    assert deeper.note == "The lead." and deeper.children[0].note == "A definition."
    untitled = mind_map(replace(section, summary=""), ())
    assert untitled.note == "Intro text."


def test_architecture_diagrams_need_layers() -> None:
    good = (
        "type: architecture\ngroups: [{id: api, label: API}, {id: data, label: Data}]\n"
        "nodes: [{id: c, label: Controller, group: api}, {id: db, label: DB, group: data}]\n"
        "edges: [{from: c, to: db}]"
    )
    assert parse_block("diagram", good)[1] == []
    _b, problems = parse_block("diagram", good.replace("group: data}", "}"))
    assert problems == ["Node `db` needs a `group` of the diagram."]
    _b, problems = parse_block("diagram", "type: flow\nnodes: [{id: a, label: A, group: x}]")
    assert problems == ["Only architecture diagrams use `groups` and `group`."]


MIND_MAP = """```{mindmap}
nodes:
  - {id: efcore, label: EF Core, note: "An ORM: C# objects instead of SQL."}
  - {id: context, label: DbContext, parent: efcore, anchor: updating-state, note: The session.}
  - {id: dbset, label: "DbSet<T>", parent: context}
  - {id: migrations, label: Migrations, parent: efcore}
```
"""


def test_a_mindmap_block_replaces_the_derived_map(book: Book, tmp_path: Path) -> None:
    section = replace(book.sections[0], body=BODY + "\n" + MIND_MAP)
    tree = mind_map(section, book.glossary)
    assert tree.label == "EF Core" and tree.note == "An ORM: C# objects instead of SQL."
    context, migrations = tree.children
    assert (context.label, context.anchor, context.note) == (
        "DbContext",
        "updating-state",
        "The session.",
    )
    assert [child.label for child in context.children] == ["DbSet<T>"] and not migrations.children
    md_book = replace(book, sections=(section,))
    page = (export_markdown(md_book, tmp_path / "md").parent / "01-state.md").read_text("utf-8")
    assert page.count("DbSet\\<T\\>") == 1  # only in the mind map after the body
    assert page.index("**Mind map**") > page.index("## Answers")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "nodes: [{id: a, label: A}, {id: b, label: B}]",
            "exactly one node without `parent`; it has 2",
        ),
        ("nodes: [{id: a, label: A}, {id: b, label: B, parent: z}]", "Parent `z` is not a node."),
        ("nodes: [{id: a, label: A}, {id: a, label: B, parent: a}]", "Node id `a` is used twice."),
    ],
)
def test_mindmap_problems(text: str, expected: str) -> None:
    _block, problems = parse_block("mindmap", text)
    assert any(expected in problem for problem in problems), problems
