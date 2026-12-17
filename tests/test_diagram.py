"""Diagram renderer: SVG structure, escaping, determinism, layouts and Mermaid source."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import pytest

from vid2book.document.blocks.diagram import DiagramSpec
from vid2book.document.diagrams import render_svg, to_mermaid
from vid2book.document.diagrams.text import wrap

FIXTURES = Path(__file__).parent / "fixtures" / "diagrams"


def snapshot(name: str, text: str) -> None:
    path = FIXTURES / name
    if os.environ.get("VID2BOOK_UPDATE_SNAPSHOTS"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    assert text == path.read_text(encoding="utf-8"), f"{name} differs from its snapshot"


def spec(data: dict[str, Any]) -> DiagramSpec:
    parsed = DiagramSpec.model_validate(data)
    assert parsed.spec_problems() == []
    return parsed


def node(i: str, label: str | None = None, **extra: Any) -> dict[str, Any]:
    return {"id": i, "label": label or i.upper(), **extra}


FLOW = {
    "type": "flow",
    "caption": "Request handling",
    "nodes": [
        node("start", "Request arrives", shape="round"),
        node("auth", "Signed in?", shape="diamond"),
        node("serve", "Serve the page", detail="from cache"),
        node("login", "Show login"),
    ],
    "edges": [
        {"from": "start", "to": "auth"},
        {"from": "auth", "to": "serve", "label": "yes"},
        {"from": "auth", "to": "login", "label": "no"},
        {"from": "login", "to": "start", "label": "retry"},
    ],
}
SEQUENCE = {
    "type": "sequence",
    "caption": "Login",
    "nodes": [node("browser", "Browser"), node("server", "Server"), node("db", "Database")],
    "edges": [
        {"from": "browser", "to": "server", "label": "POST /login"},
        {"from": "server", "to": "db", "label": "find user"},
        {"from": "db", "to": "server", "label": "row", "reply": True},
        {"from": "server", "to": "server", "label": "check hash"},
        {"from": "server", "to": "browser", "label": "cookie", "reply": True},
    ],
}
STATE = {
    "type": "state",
    "nodes": [node("idle", "Idle"), node("busy", "Busy", detail="working")],
    "edges": [
        {"from": "idle", "to": "busy", "label": "start"},
        {"from": "busy", "to": "idle", "label": "done"},
        {"from": "busy", "to": "busy", "label": "tick"},
    ],
}
TIMELINE = {
    "type": "timeline",
    "nodes": [
        node("a", "First", detail="1990"),
        node("b", "Second", detail="2000"),
        node("c", "Third"),
    ],
}
TREE = {
    "type": "tree",
    "nodes": [
        node("root", "Root"),
        node("l", "Left", parent="root"),
        node("r", "Right", parent="root"),
        node("ll", "Leaf", parent="l"),
    ],
}
ARCH = {
    "type": "architecture",
    "caption": "Layers",
    "groups": [
        {"id": "client", "label": "Client"},
        {"id": "api", "label": "API"},
        {"id": "biz", "label": "Business"},
        {"id": "data", "label": "Data <&>"},
    ],
    "nodes": [
        node("browser", "Browser", group="client"),
        node("ctrl", "Controller", group="api"),
        node("mw", "Middleware", group="api"),
        node("svc", "Service", group="biz"),
        node("repo", 'Repo "<b>"', group="data"),
    ],
    "edges": [
        {"from": "browser", "to": "ctrl", "label": "HTTP"},
        {"from": "mw", "to": "ctrl"},
        {"from": "ctrl", "to": "svc"},
        {"from": "svc", "to": "repo"},
        {"from": "browser", "to": "svc", "label": "cache"},
    ],
}
ALL = [FLOW, SEQUENCE, STATE, TIMELINE, TREE, ARCH]


@pytest.mark.parametrize("data", ALL, ids=lambda d: d["type"])
@pytest.mark.parametrize("direction", ["down", "right"])
def test_every_type_renders_with_title_and_nodes(data: dict[str, Any], direction: str) -> None:
    s = spec({**data, "direction": direction})
    svg = render_svg(s, element_id="d1")
    assert svg.startswith('<svg id="d1" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ')
    assert 'role="img" aria-labelledby="d1-title"' in svg
    assert '<title id="d1-title">' in svg
    assert 'width="100%"' in svg and "max-width:" in svg
    for n in s.nodes:
        assert f'<g class="dg-node" data-node="{n.id}">' in svg
    assert svg.endswith("</svg>")


def test_title_is_caption_or_generated_description() -> None:
    assert '<title id="d-title">Request handling</title>' in render_svg(spec(FLOW), element_id="d")
    generated = render_svg(spec(TREE), element_id="d")
    assert "Tree diagram with 4 nodes: Root, Left, Right, Leaf." in generated


def test_labels_are_escaped() -> None:
    data = {
        "type": "flow",
        "caption": "<b>cap</b>",
        "nodes": [node("a", "<script>alert(1)</script> & co", detail="a<b"), node("b", '"q"')],
        "edges": [{"from": "a", "to": "b", "label": "<i>&"}],
    }
    for kind in ("flow", "sequence", "state", "timeline"):
        d = {**data, "type": kind}
        if kind == "timeline":
            d = {**d, "edges": []}
        svg = render_svg(DiagramSpec.model_validate(d), element_id="x")
        assert "<script>" not in svg and "<b>" not in svg and "<i>" not in svg
        assert "&lt;script&gt;" in svg and "&amp;" in svg


def test_deterministic_and_ids_are_prefixed() -> None:
    first = render_svg(spec(FLOW), element_id="fig-1")
    assert first == render_svg(spec(FLOW), element_id="fig-1")
    assert 'id="fig-1-arrow"' in first and "url(#fig-1-arrow)" in first
    assert "url(#fig-1-arrow)" in render_svg(spec(SEQUENCE), element_id="fig-1")
    ids = re.findall(r' id="([^"]+)"', first)
    assert all(i.startswith("fig-1") for i in ids)
    other = render_svg(spec(FLOW), element_id="fig-2")
    assert "fig-1" not in other


def test_long_labels_wrap_and_truncate() -> None:
    assert wrap("one two three four five six seven eight", 10, 3)[-1].endswith("…")
    assert all(len(line) <= 22 for line in wrap("a verylongwordwithoutanyspaces" * 3))
    assert wrap("   ") == [""]
    assert len(wrap("日本語のとても長いラベルです" * 4, 22, 3)) == 3
    long = {"type": "flow", "nodes": [node("a", "word " * 40)]}
    svg = render_svg(spec(long), element_id="w")
    assert svg.count("<tspan") == 3 and "…" in svg


def test_odd_graphs_do_not_crash() -> None:
    nodes = [node(c) for c in "abcdefg"]
    cases = [
        [("a", "b"), ("b", "c"), ("c", "a")],  # cycle
        [("a", "a")],  # self loop
        [("a", "b"), ("a", "b"), ("b", "a")],  # duplicates and opposite
        [("a", "d"), ("a", "b"), ("b", "c"), ("c", "d")],  # long edge
        [],  # unconnected
    ]
    for edges in cases:
        for kind in ("flow", "state"):
            for direction in ("down", "right"):
                s = spec(
                    {
                        "type": kind,
                        "direction": direction,
                        "nodes": nodes,
                        "edges": [{"from": a, "to": b, "label": "x"} for a, b in edges],
                    }
                )
                svg = render_svg(s, element_id="o")
                assert svg.count('class="dg-node"') == len(nodes)
                assert "nan" not in svg and "inf" not in svg
                assert svg.count('<path class="dg-edge') == len(edges)


def test_back_edge_and_self_loop_are_drawn() -> None:
    svg = render_svg(spec(STATE), element_id="s")
    assert svg.count('class="dg-edge') >= 3 and "dg-loop" in svg


def test_sequence_replies_are_dashed_and_lifelines_present() -> None:
    svg = render_svg(spec(SEQUENCE), element_id="q")
    assert svg.count('class="dg-lifeline"') == 3
    assert svg.count("dg-reply") == 2 and 'stroke-dasharray="6 4"' in svg
    assert "check hash" in svg


def test_timeline_and_tree_shapes() -> None:
    t = render_svg(spec(TIMELINE), element_id="t")
    assert 'class="dg-axis"' in t and "1990" in t
    tree = render_svg(spec(TREE), element_id="t")
    assert "marker-end" not in tree and tree.count('class="dg-edge"') == 3
    assert "marker-end" not in render_svg(spec({**TIMELINE, "direction": "right"}), element_id="t")


def test_tree_survives_cycles_and_extra_roots() -> None:
    s = DiagramSpec.model_validate(
        {
            "type": "tree",
            "nodes": [
                node("a", parent="b"),
                node("b", parent="a"),
                node("c"),
                node("d", parent="zz"),
            ],
        }
    )
    assert render_svg(s, element_id="c").count('class="dg-node"') == 4


# --- Mermaid ------------------------------------------------------------------------


def test_mermaid_flow() -> None:
    out = to_mermaid(spec(FLOW)).splitlines()
    assert out[0] == "flowchart TD"
    assert '  n_start("Request arrives")' in out
    assert '  n_auth{"Signed in?"}' in out
    assert '  n_serve["Serve the page (from cache)"]' in out
    assert '  n_auth -->|"yes"| n_serve' in out
    assert '  n_login -->|"retry"| n_start' in out
    assert to_mermaid(spec({**FLOW, "direction": "right"})).startswith("flowchart LR")


def test_mermaid_escapes_and_prefixes_ids() -> None:
    s = spec(
        {
            "type": "flow",
            "nodes": [node("end", 'say "hi" <b> #1;\nx'), node("b-c")],
            "edges": [{"from": "end", "to": "b-c"}],
        }
    )
    out = to_mermaid(s)
    assert 'n_end["say #quot;hi#quot; #lt;b#gt; #35;1;' in out
    assert "n_end --> n_b_c" in out and "\n  end" not in out


def test_mermaid_sequence_state_timeline_tree() -> None:
    seq = to_mermaid(spec(SEQUENCE)).splitlines()
    assert seq[0] == "sequenceDiagram" and "  participant n_db as Database" in seq
    assert "  n_browser->>n_server: POST /login" in seq
    assert "  n_db-->>n_server: row" in seq
    assert "  n_server->>n_server: check hash" in seq
    esc = to_mermaid(
        spec({**SEQUENCE, "edges": [{"from": "browser", "to": "db", "label": "a: b; c"}]})
    )
    assert "a#58; b#59; c" in esc
    st = to_mermaid(spec(STATE)).splitlines()
    assert st[0] == "stateDiagram-v2"
    assert '  state "Busy (working)" as n_busy' in st
    assert "  n_idle --> n_busy : start" in st
    tl = to_mermaid(spec(TIMELINE)).splitlines()
    assert tl == ["timeline", "  1990 : First", "  2000 : Second", "  Third"]
    tr = to_mermaid(spec(TREE)).splitlines()
    assert tr[0] == "flowchart TD" and "  n_root --> n_l" in tr and "  n_l --> n_ll" in tr


# --- snapshots ----------------------------------------------------------------------


def test_snapshot_flow_svg() -> None:
    snapshot("flow.svg", render_svg(spec(FLOW), element_id="snap") + "\n")


def test_snapshot_sequence_svg() -> None:
    snapshot("sequence.svg", render_svg(spec(SEQUENCE), element_id="snap") + "\n")


def test_architecture_renders_bands_nodes_and_escapes() -> None:
    svg = render_svg(spec(ARCH), element_id="a1")
    assert svg.count('class="dg-group"') == 4
    assert svg.count('class="dg-group-label"') == 4
    for gid in ("client", "api", "biz", "data"):
        assert f'data-group="{gid}"' in svg
    for nid in ("browser", "ctrl", "mw", "svc", "repo"):
        assert f'data-node="{nid}"' in svg
    assert svg.count('class="dg-edge"') == 5
    assert "Data &lt;&amp;&gt;" in svg
    assert "<b>" not in svg
    assert "url(#a1-arrow)" in svg
    assert render_svg(spec(ARCH), element_id="a1") == svg


def test_architecture_wraps_wide_layer_and_supports_right() -> None:
    wide = {
        "type": "architecture",
        "groups": [{"id": "top", "label": "Top"}, {"id": "wide", "label": "Wide"}],
        "nodes": [node("t", "Top", group="top")]
        + [node(f"w{i}", f"Worker {i}", group="wide") for i in range(6)],
        "edges": [{"from": "t", "to": "w0"}],
    }
    svg = render_svg(spec(wide), element_id="w")
    ys = set(re.findall(r'<rect class="dg-shape" x="[-\d.]+" y="([\d.]+)"', svg))
    assert len(ys) == 3  # the top box plus two rows of workers
    for direction in ("down", "right"):
        out = render_svg(spec({**ARCH, "direction": direction}), element_id="d")
        assert out.count('class="dg-node"') == 5
    horizontal = render_svg(spec({**ARCH, "direction": "right"}), element_id="d")
    vertical = render_svg(spec(ARCH), element_id="d")
    assert horizontal != vertical


def test_mermaid_architecture_has_one_subgraph_per_layer() -> None:
    src = to_mermaid(spec(ARCH))
    assert src.startswith("flowchart TB")
    assert src.count("  subgraph g_") == 4
    assert src.count("\n  end") == 4
    assert 'subgraph g_data["Data #lt;&#35;gt;"]' not in src
    assert 'subgraph g_api["API"]' in src
    assert 'n_browser -->|"HTTP"| n_ctrl' in src
    assert to_mermaid(spec({**ARCH, "direction": "right"})).startswith("flowchart LR")


def test_snapshot_architecture_svg() -> None:
    snapshot("architecture.svg", render_svg(spec(ARCH), element_id="snap") + "\n")


def test_long_sequence_labels_wrap_instead_of_being_cut() -> None:
    long_label = "validate the signed token and load the user profile"
    data = {**SEQUENCE, "edges": [{"from": "browser", "to": "server", "label": long_label}]}
    svg = render_svg(spec(data), element_id="seq")
    label = re.search(r'<text class="dg-edge-label"[^>]*>(.*?)</text>', svg)
    assert label is not None
    spans = re.findall(r"<tspan[^>]*>([^<]*)</tspan>", label[1])
    assert len(spans) == 2 and " ".join(spans) == long_label
