"""Phase 8b: validation (stage 12), the rewrite of failing sections, the warning for
sections that stay wrong, and the quality report. Everything runs through the fakes."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from tests.fakes import CONTRADICTED, FOCUS_EXCERPT, FakeLlmProvider
from tests.test_text_pipeline import course, make
from vid2book import asr
from vid2book.document import split_front_matter
from vid2book.document import syntax as syntax_module
from vid2book.document.checks import CheckContext, check_body, excerpt_in
from vid2book.document.syntax import check_code, code_language
from vid2book.pipeline.validate import WireIssue, WireReview, is_generated, review_problems
from vid2book.schemas import GlossaryEntry
from vid2book.workspace import Project, Workspace


@pytest.fixture(autouse=True)
def no_ffmpeg(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(asr, "find_executable", lambda name: None)


# --- code syntax ------------------------------------------------------------------------
def test_code_language_comes_from_the_info_string() -> None:
    assert code_language("csharp title=Program.cs") == "csharp"
    assert code_language("C#") == "csharp" and code_language("py") == "python"
    assert code_language("") == ""


@pytest.mark.parametrize(
    ("info", "code", "status"),
    [
        ("python", "def f(x):\n    return x\n", "ok"),
        ("python", "    async_value = await fetch()\n", "ok"),  # indented, top-level await
        ("python", "def f(:\n", "error"),
        ("python", "def f():\n    ...\n", "ok"),
        ("python", "x = 1\n# ...\ny = 2\n", "ok"),
        ("json", '{\n  "a": 1,\n  ...\n}', "unchecked"),  # elided code is not judged
        ("json", '// appsettings.json\n{"a": 1, /* note */ "b": "x//y"}', "ok"),
        ("json", '"environment": {"NAME": "Development"}', "ok"),  # a single member
        ("json", '{"a": 1}\n{"b": 2}', "error"),
        ("yaml", "a: 1\nb: [1, 2]\n", "ok"),
        ("yaml", "a: [1, 2\n", "error"),
        ("bash", "dotnet run", "unchecked"),
        ("", "anything", "unchecked"),
    ],
)
def test_code_blocks_are_parsed_without_running_them(info: str, code: str, status: str) -> None:
    assert check_code(info, code).status == status


@pytest.mark.skipif(not syntax_module.csharp_available(), reason="the syntax extra is missing")
@pytest.mark.parametrize(
    ("code", "status"),
    [
        ('var app = builder.Build();\napp.MapGet("/", () => "Hi");\napp.Run();', "ok"),
        ("public IActionResult Get()\n{\n    return Ok();\n}", "ok"),  # a member
        ('[Authorize(Roles = "Admin")]', "ok"),  # an attribute alone
        (".AddJwtBearer(options =>\n{\n    options.MapInboundClaims = false;\n})", "ok"),
        ("public class A {\n    void B( {\n}", "error"),
    ],
)
def test_csharp_fragments_parse(code: str, status: str) -> None:
    assert check_code("csharp", code).status == status


def test_csharp_is_unchecked_without_the_parser(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(syntax_module, "_csharp_parser", lambda: None)
    assert check_code("csharp", "class {").status == "unchecked"
    assert "csharp" not in syntax_module.checkable_languages()


# --- deterministic checks ---------------------------------------------------------------
CONTEXT = CheckContext(
    language="tr",
    allowed_refs=frozenset({"yt:abc@10"}),
    durations={"yt:abc": 60.0},
    section_ids=frozenset({"01-a", "02-b"}),
    glossary=(GlossaryEntry(term="cache", rendering="önbellek", definition="Bir depo."),),
    misspellings={"pie torch": "PyTorch"},
)

BODY = """# Başlık

Bu videoda bir şey anlatılıyor. {t}`yt:abc@10`

Eğitmenin dediği gibi `bu videoda` yazan kod. {t}`yt:abc@10`

Kaynaksız paragraf: cache ve pie torch hakkında bir cümle.

Aşağıdaki liste:

- madde {t}`yt:abc@10`

[ileri](#yok), [diğer](02-b.md), [kayıp](03-c.md) ve [dış](https://example.com).

Geç bir referans. {t}`yt:abc@75`

:::supplement Ek
Bir ek kutusu kaynak göstermez.
:::

## Alt başlık

```python
def f(:
```

```json
// yorum
{"a": 1}
```

```{mindmap}
nodes:
  - {id: root, label: Kök}
  - {id: a, label: A, parent: root, anchor: yok-baslik}
```

```{compare}
title: Ek tablo
origin: model
because: ""
columns: [A, B]
rows: [[x, y]]
```
"""


def test_the_deterministic_checks_find_each_kind_of_problem() -> None:
    findings, stats = check_body(BODY, CONTEXT)
    kinds = Counter((finding.check, finding.level) for finding in findings)
    # "Bu videoda" counts once although two phrases match it; `bu videoda` is code.
    assert kinds[("pattern", "error")] == 2 and stats.patterns == 2
    patterns = [f.message for f in findings if f.check == "pattern"]
    assert "'Bu videoda'" in patterns[0] and "'Eğitmen'" in patterns[1]
    # A missing anchor, a missing section, and a mind-map node pointing nowhere.
    links = [f.message for f in findings if f.check == "link"]
    assert len(links) == 3 and "`#yok`" in links[0] and "`03-c.md`" in links[1]
    assert "yok-baslik" in links[2]
    assert [f.message for f in findings if f.check == "timestamp"] == [
        "Reference `yt:abc@75` lies after the end of its video (60 s)."
    ]
    assert kinds[("glossary", "error")] == 1  # the misrecognized spelling
    assert kinds[("glossary", "warning")] == 1  # 'cache' without 'önbellek'
    assert kinds[("syntax", "warning")] == 1
    assert (stats.code.ok, stats.code.error, stats.code.unchecked) == (1, 1, 0)
    # The format check: a reference outside the section's units and the model block
    # without `because`.
    formats = " ".join(f.message for f in findings if f.check == "format")
    assert "yt:abc@75" in formats and "because" in formats
    assert stats.unjustified == 1
    # Six paragraphs (the one ending with a colon and the box do not count); two cite
    # no unit.
    assert (stats.paragraphs, stats.unlinked) == (6, 2)
    assert stats.cited_refs == ["yt:abc@10", "yt:abc@75"]


def test_a_clean_section_has_no_findings() -> None:
    body = "# T\n\nA fact. {t}`yt:abc@10`\n\n```{objectives}\nitems: [Do it]\n```\n\n"
    body += (
        "```{quiz}\nquestions:\n  - {type: open, prompt: 'Why?', answer: So., objective: 1}\n```\n"
    )
    findings, stats = check_body(body, CONTEXT)
    assert findings == []
    assert (stats.objectives, stats.objectives_tested) == (1, 1)


def test_excerpts_match_whatever_the_whitespace() -> None:
    assert excerpt_in("one  two\nthree", "Zero one two three four.")
    assert not excerpt_in("", "anything") and not excerpt_in("missing", "anything")


def test_the_review_must_quote_the_section_and_name_units() -> None:
    wire = WireReview(
        issues=[WireIssue(kind="contradiction", excerpt="Not there", refs=["x"], explanation="")]
    )
    problems = review_problems(wire, "# T\n\nSome text.", frozenset({"yt:a@1"}))
    assert len(problems) == 3
    assert "copied exactly" in problems[0] and "`x`" in problems[1] and "empty" in problems[2]


def test_generated_text_is_told_apart_from_a_hand_edit() -> None:
    from vid2book.schemas import digest_text

    body = "# T\n\nText.\n"
    assert is_generated({"composed": digest_text(body)}, body)
    assert is_generated({"revised": digest_text(body.strip())}, body)
    assert not is_generated({"composed": digest_text(body)}, body + "Mine.\n")
    assert not is_generated({}, body)


# --- the stage --------------------------------------------------------------------------
def _section(project: Project, section: str = "01-basics") -> tuple[dict[str, object], str]:
    path = project.section_path("en", section)
    return split_front_matter(path.read_text(encoding="utf-8"))


def _rewrites(provider: FakeLlmProvider) -> list[str]:
    return [r.user for r in provider.requests if r.schema is None and "<problems>" in r.user]


def test_a_contradiction_is_fixed_by_one_rewrite(workspace: Workspace) -> None:
    pipeline, provider = make(workspace, FakeLlmProvider(contradict=True))
    result = pipeline.build(course())
    project = result.project
    assert result.validate is not None
    assert (result.validate.fixed, result.validate.failed) == (2, 0)
    meta, body = _section(project)
    assert "The units agree." in body and CONTRADICTED not in body
    assert "revised" in meta and "validation" not in meta
    rewrites = _rewrites(provider)
    assert len(rewrites) == 2 and "contradiction: The units say otherwise." in rewrites[0]
    assert result.quality is not None
    quality = result.quality.sections[0]
    assert quality.status == "fixed" and quality.revised and quality.fixed == 1
    assert result.quality.metrics.fixed == 2
    # Nothing is asked again, and the rewrite survives the next build.
    calls = len(provider.requests)
    pipeline.build(course())
    assert len(provider.requests) == calls
    assert "The units agree." in _section(project)[1]


def test_a_section_that_stays_wrong_is_published_with_a_warning(workspace: Workspace) -> None:
    pipeline, provider = make(workspace, FakeLlmProvider(contradict=True, stubborn=True))
    result = pipeline.build(course())
    project = result.project
    assert result.validate is not None and result.validate.failed == 2
    meta, body = _section(project)
    assert CONTRADICTED in body
    validation = meta["validation"]
    assert isinstance(validation, dict) and validation["status"] == "failed"
    assert validation["problems"] == [
        {"check": "contradiction", "excerpt": CONTRADICTED, "note": "The units say otherwise."}
    ]
    page = (project.out_dir("site", "en") / "index.html").read_text(encoding="utf-8")
    assert page.count('class="vwarn"') == 2 and "Contradicts the source" in page
    markdown = (project.out_dir("md", "en") / "01-basics.md").read_text(encoding="utf-8")
    assert markdown.index("Not fully checked") < markdown.index(CONTRADICTED)
    assert result.quality is not None
    assert result.quality.metrics.failed_checks == {"contradiction": 2}

    # Fixed by hand: checked again, passes, and the warning goes.
    path = project.section_path("en", "01-basics")
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace(CONTRADICTED, "Fixed by hand."), encoding="utf-8")
    rewrites = len(_rewrites(provider))
    again = pipeline.build(course())
    meta, body = _section(project)
    assert "Fixed by hand." in body and "validation" not in meta
    check = project.load_check("en", "01-basics")
    assert check is not None and check.edited and check.status == "passed"
    assert again.validate is not None and again.validate.failed == 1
    assert len(_rewrites(provider)) == rewrites
    page = (project.out_dir("site", "en") / "index.html").read_text(encoding="utf-8")
    assert page.count('class="vwarn"') == 1


def test_a_hand_edited_section_is_checked_but_not_rewritten(workspace: Workspace) -> None:
    pipeline, provider = make(workspace)
    project = pipeline.build(course()).project
    path = project.section_path("en", "01-basics")
    text = path.read_text(encoding="utf-8")
    path.write_text(text + "\nIn this video we learn more.\n", encoding="utf-8")
    result = pipeline.build(course())
    assert "In this video we learn more." in path.read_text(encoding="utf-8")
    check = project.load_check("en", "01-basics")
    assert check is not None and check.edited and check.status == "failed"
    assert [f.check for f in check.findings if f.level == "error"] == ["pattern"]
    assert _rewrites(provider) == []
    assert result.validate is not None and result.validate.edited == 1


def test_a_paragraph_off_focus_is_cut_by_the_rewrite(workspace: Workspace) -> None:
    def wandering(title: str, refs: list[str]) -> str:
        cited = " ".join(f"{{t}}`{ref}`" for ref in refs)
        return f"# {title}\n\nThe units agree. {cited}\n\n{FOCUS_EXCERPT} {cited}\n"

    pipeline, provider = make(workspace, FakeLlmProvider(section=wandering), pedagogy="full")
    result = pipeline.build(course())
    assert result.validate is not None and result.validate.fixed == 2
    assert FOCUS_EXCERPT not in _section(result.project)[1]
    assert "focus: The paragraph repeats earlier text." in _rewrites(provider)[0]
    assert result.quality is not None
    assert result.quality.sections[0].focus_flagged == 1
    focus = result.quality.metrics.focus_ratio
    assert focus is not None and focus < 1


def test_the_quality_report_measures_the_document(workspace: Workspace) -> None:
    pipeline, _provider = make(workspace)
    result = pipeline.build(course())
    report = result.quality
    assert report is not None and report == result.project.load_quality_report()
    metrics = report.metrics
    assert (metrics.sections, metrics.passed, metrics.failed) == (2, 2, 0)
    assert metrics.units == 5 and metrics.units_left_out is not None
    assert metrics.units_left_out == round(1 - metrics.units_cited / metrics.units, 4)
    assert metrics.unlinked_ratio == 0.0 and metrics.focus_ratio == 1.0
    assert metrics.consensus_ratio is None and metrics.equivalence is None
    assert metrics.input_tokens > 0 and metrics.corrections_flagged == 0


def test_run_validate_checks_again(workspace: Workspace) -> None:
    pipeline, provider = make(workspace)
    project = pipeline.build(course()).project
    reviews = provider.kinds().count("WireReview")
    result = pipeline.run_stage(project, "validate")
    assert result.detail["checked"] == 2 and result.detail["passed"] == 2
    # Checked again, but the same prompts come from the answer cache.
    assert provider.kinds().count("WireReview") == reviews
    assert Path(project.reports_dir / "quality.json").is_file()
