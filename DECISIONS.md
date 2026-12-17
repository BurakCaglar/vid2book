# Decisions

Significant decisions with their rationale, newest last. `PROJECT_SPEC.md` stays the source of truth; this file records choices the spec left open.

## 2026-11-11 — Pre-phase-1 decisions (approved)

### D1. Phase 1 makes no LLM calls
The transcript term-correction pass needs the LLM layer, which the spec does not assign to a phase. The LLM layer and term correction move to the start of phase 2. `init` records the provider and stores the key but performs no calls.

### D2. LLM layer: thin in-house layer over the official SDKs
Adapters over `anthropic`, `openai` (also used for OpenAI-compatible local endpoints) and `google-genai`, with our own Pydantic validation and bounded retries.
- LiteLLM was rejected: two PyPI supply-chain compromises in 2026 (March, October) and a heavy dependency tree.
- Pydantic AI was rejected: its direct API does not parse structured output into typed objects, so using it means adopting the agent machinery.
- Cost: we write and maintain one adapter per provider.
- Implemented in phase 2.

### D3. yt-dlp is a Python dependency; Deno comes from PyPI
`yt-dlp[default]` is a regular dependency used through its Python API with a minimum-version bound, so installation stays a single command. YouTube extraction now needs a JavaScript runtime; the official `deno` PyPI package is a dependency, with a fallback to a system Deno/Node where no wheel exists.
- Unverified: whether yt-dlp picks up the pip-installed Deno. To be tested in phase 1; if it does not work, Deno becomes an external tool checked by `doctor`.
- `ffmpeg` stays an external tool.

### D4. Speech recognition backends
Optional `asr` extra: `mlx-whisper` on Apple silicon, `faster-whisper` elsewhere (GPU when CUDA is available), both behind one interface. Default model `large-v3-turbo`, quality option `large-v3` (a judgment call, not backed by a primary-source comparison). Without the extra, the transcript stage falls back to auto captions and reports it.
- Risk: neither backend has released in about a year (`faster-whisper` Oct 2025, `mlx-whisper` Aug 2025). The interface keeps them replaceable.

### D5. Test data and smoke-test video
Recorded fixtures in the repository are synthetic (real yt-dlp output structure, invented content) because real transcripts are copyrighted. The manual smoke test uses a short CC-BY programming video; only its URL is committed.

### D6. First real provider
The Anthropic adapter is exercised with real calls first (phase 2). OpenAI and Gemini adapters ship with fake-provider and contract tests and are tried for real as keys become available.

### D7. Workspace root and project naming
The workspace root is `./workspace` in the current directory (overridable with `--workspace` or user config). The project name is a slug derived from the playlist/video title, overridable with `--name`. Commands without an explicit project target the most recently used one; `--project` selects another.

### Tooling and conventions
- Typer for the CLI, ruff for lint/format, mypy for type checking (Astral's `ty` is still beta), pytest.
- CI: GitHub Actions on Linux, macOS and Windows (removed on 2026-12-17: the checks run
  locally before each commit). No remote repository is created without asking.
- Development Python pinned to 3.12 through `uv` (newer interpreters risk missing ML wheels).
- API keys: `keyring`, with environment variables as the alternative (headless Linux has no keyring backend).
- Acquisition is lazy: `build` downloads only what the active stages need (audio only when speech recognition runs, video from phase 4 on).
- Site generator and PDF method are chosen in the phase 2 and phase 7 plans, based on their status at that time.

## 2026-11-11 — Phase 1 decisions

### D3 follow-up: the bundled Deno works
Verified in a project environment and in a `uv tool install` environment: the `deno`
PyPI package is found with `deno.find_deno_bin()` and its path is passed to yt-dlp
explicitly (`js_runtimes`), so it does not need to be on `PATH`. Wheels exist for Linux
x86-64/ARM64, macOS x86-64/ARM64 and Windows x86-64.
- Open risk: on a platform without a wheel (for example Windows ARM64) installation
  falls back to the sdist, which was not tested.

### D8. A watch URL with a `list=` parameter means one video
`watch?v=...&list=...` is treated as that single video; a playlist needs its own URL.
Processing one video by mistake is cheap to correct, while processing a whole playlist
(or an auto-generated mix) by mistake is not.

### D9. Files added to the spec's project layout
- `videos/index.json`: the ordered video list. Later stages need the document order,
  and `project.yaml` holds what the user asked for, not what was resolved.
- `videos/<video>/media/`: downloaded subtitles and audio plus `acquisition.json`.
- `<workspace>/.logs/vid2book.log.jsonl`: the structured log lives at workspace level
  because a build starts logging before its project directory exists.
- Video directories are named `yt-<id>`: `:` is invalid in Windows file names.

### D10. Environment-wide failures abort the run
A rate limit, a network outage or an outdated extractor stops the run with a hint.
Skipping would mark every remaining video as unavailable and produce a document with
silently missing chapters. Per-video problems (private, deleted, age-restricted,
members-only, region-blocked, unfinished live stream) are skipped and reported.

### D11. Translated subtitles do not count as a transcript source
Only a manual track in the spoken language outranks speech recognition. A manual track
in another language is a translation and is used only when nothing else exists
(`translated_subtitle`, with a warning).

### D12. Auto captions on dubbed videos
yt-dlp marks one auto caption track per audio track as `-orig`. The track whose
language matches the video's language is the spoken one; the others belong to dubs.
Found with the smoke-test video, which has 20 audio tracks.

### D13. Transcript confidence is a heuristic
Fixed priors for subtitle sources (0.95 manual, 0.6 auto, 0.5 translated) and the mean
token probability for speech recognition. It ranks sources and drives warnings; it is
not a measured error rate. Revisit when the evaluation set exists (phase 5).

### D14. `doctor` treats a missing ffmpeg as a warning for now
Subtitle-only builds work without it. It becomes a hard requirement when frame
extraction lands (phase 4).

### D15. Smoke-test video
`https://www.youtube.com/watch?v=qJGSjAldocE` (Creative Commons Attribution, about
8 minutes, auto captions only, 20 dubbed audio tracks). Only the URL is committed.

## 2026-11-11 — Phase 2 plan decisions (approved)

### D16. LLM SDK ranges and call paths
D2 stands. All three SDKs shipped a major version within three weeks of this decision,
so every range has an upper bound: `anthropic>=2.8,<3`, `openai>=3.49,<4`,
`google-genai>=3.1,<4`.
- Anthropic: `messages.parse(output_format=Model)`. The current API version rejects
  `temperature`, `top_p` and `top_k`, so the interface exposes no sampling parameters.
- OpenAI: `responses.parse(text_format=Model)`.
- Gemini: `response_json_schema` plus our own validation (`response.parsed` is only
  filled for `response_schema`).
- OpenAI-compatible endpoints: Chat Completions with `response_format` json_schema,
  falling back to JSON mode with the schema in the prompt; always validated by us.
- Schemas sent to a model are separate, flat "wire" models (no recursion, no numeric
  constraints, few optional fields) because the providers' JSON-schema subsets differ.

### D17. Provider SDKs are regular dependencies
The provider is chosen in `init`, after installation; per-provider extras would force
a reinstall. Cost: a larger default install.

### D18. Site generator: a small in-house renderer
`markdown-it-py` + `mdit-py-plugins` + Jinja2 + Pygments behind a `SiteBuilder`
interface.
- Zensical 0.1.1 (beta since 2026-11-05) builds one language per site and its language
  selector is a list of manual links; no documented API for custom extensions.
- Astro Starlight covers every requirement but needs Node >= 22 and npm, which fails
  the "easy install for a Python user" criterion.
- Cost: theme, navigation and accessibility are ours to build. Search arrives in
  phase 8 with Pagefind, which has official wheels and needs no Node.
- The spec's note on Material for MkDocs is outdated: maintenance was extended to
  2027-05-05. It does not change the choice.

### D19. A minimal LLM response cache ships in phase 2
`.cache/llm/<key>.json`, keyed by prompt version + model + input digest (spec
section 9). It avoids paying twice for identical calls during development and
re-runs. Incremental invalidation, `estimate` and `--budget` stay in phase 9.

### D20. Default role models live in a packaged data file
`llm/defaults.yaml` maps provider and role to a model id; code never names a model.
Only the Anthropic defaults are exercised with real calls (D6). The OpenAI and Gemini
ids come from one documentation page each and are re-checked when a key is available.
`openai-compatible` has no defaults; the user sets the roles.

### D21. The core stays synchronous
LLM calls fan out through a bounded thread pool over the SDKs' sync clients. Async
would spread through the pipeline and the CLI for no gain at this scale.

### D22. Phase 2 scope
Blocks the writer may use now: timestamp reference, pitfall, deep dive, prerequisites.
The full syntax is defined once in `docs/format.md`. Deferred: outline pause, glossary,
concept map, `per-video` mode (phase 3); image input exercised for real, screenshots,
code diffs (phase 4); supplement boxes, gap filling, Mermaid, full validation
(phase 5); embedded player, search, questions (phase 8); cost in currency (phase 9).

## 2026-11-11 — Phase 2 decisions

### D23. Structured output is validated by our client, not by the SDK helpers
Changes the Anthropic call path named in D16. The adapter sends the schema itself
(`output_config.format`, built with the SDK's public `transform_schema`) on a streamed
request instead of calling `messages.parse`. An adapter returns JSON text; `LlmClient`
validates it for every provider.
- A refusal or an answer cut off at the output limit is reported as such before any
  validation, instead of surfacing as a parse error that would be retried for nothing.
- Retries with the validation errors work the same for all providers.
- Streaming keeps long answers clear of HTTP timeouts.
- OpenAI still uses `responses.parse`; its validation error becomes `LlmOutputError`.

### D24. Effort is the only quality control, and only Anthropic receives it
Stages pass a hint: `low` for term correction, `medium` for units, `high` for the
outline and writing. The Anthropic adapter sends it as `output_config.effort`. The other
adapters ignore it until their equivalents have been checked against real models.

### D25. A refusal stops the run; no automatic fallback model
Anthropic offers a server-side fallback for refused requests, but it is a beta
parameter tied to specific models, and the model behind a role is the user's choice.
Enabling it is a possible later option, not a default.

### D26. Term correction returns replacements, never rewritten text
The model answers with (segment, wrong, right) triples. A fix is applied only if
`wrong` occurs in that segment, is at most 60 characters, and `right` adds at most two
words and stays under twice the length plus ten characters. Applied fixes are stored in
`transcript.json`. This is what makes "spelling only, adds no content" enforceable.

### D27. Evidence quotes are checked against the transcript
A unit whose quote is not found (ignoring case and punctuation) in the window it came
from is kept, marked `evidence_verified: false`, and its confidence is capped at 0.4.
Dropping it would lose real content when the model merely tidied the quote.

### D28. Units are written in the source language; the outline in the document language
The spec calls both language-independent. Unit contents stay in the transcript's
language, next to their evidence. Section ids are stable ASCII slugs; titles and
summaries are in the document language and will be localized in phase 6.

### D29. Outline: nothing drops out silently, and an existing outline wins
A unit the model neither places nor excludes is recorded as excluded with the reason
"not placed by the outline stage", and a warning is shown. A unit may appear in more
than one section, as the spec allows. `build` never replaces an existing
`outline.yaml`; `run outline` does.

### D30. Sections are reused by a digest of their input
Each section file carries a digest of the prompt it was written from. A section is
rewritten when its outline entry, its units, the titles or summaries of its neighbours,
the settings or the prompt version change, and only then.

### D31. Format syntax
Timestamp reference: the inline role ``{t}`<video id>@<seconds>` ``. Blocks: `:::kind
title` ... `:::`. A reference must equal the `ref` of a unit of its section exactly;
the model is given the refs and copies them. Details in `docs/format.md`.

### D32. Without a provider, `build` stops after the transcripts
Stages 0 to 3 need no model and are worth keeping. Term correction is skipped with a
warning and catches up on the next build, since it runs on every transcript not yet
marked `term_corrected`.

### D33. Gemini has no default `strong` model
The documentation lists two Gemini 4 models and did not make clear which one fits. A
wrong default would fail on the user's first build, so the role is left unset and the
error names the setting.

### D34. The Markdown export transforms section text line by line
It shares the syntax definition with the site renderer (`document/format.py`) but does
not go through a parsed tree. The complete tree shared by all exporters is phase 7.

### D35. Open: no real API call has been made
No API key was available in the development environment, so D6 ("the Anthropic adapter
is exercised with real calls first") is not fulfilled yet. Everything else in this
phase was verified against the installed SDKs and stand-in clients.

## 2026-11-12 — Phase 3 decisions

### D36. The outline is synthesized from topics, in two steps
One call per video groups its units into topics; one call over all topics builds the
outline. A single call over every unit (phase 2) does not fit a real playlist: 30
videos with about 80 units each is too much input, and the answer would have to list
thousands of unit numbers. The two-step path is used for a single video too, so there
is one code path; the extra cost is one small call. Topics are stored per video with a
digest of their input (`synthesis/topics.json`), so adding a video redoes only that
video's topics. The stored outline still lists unit ids, so hand edits and the writing
stage are unchanged.
- Cross-video duplicates are not excluded at the topic level (a topic only sees its own
  video). They meet in the same subsection, and the writing prompt says to explain a
  repeated point once and cite all its units.

### D37. `per-video` mode uses the same outline call with its own rules
One section per video, in video order, made only from that video's topics; code checks
this and sends the answer back otherwise. The model still writes the titles, summaries
and prerequisites. An outline made for one mode is not replaced when the mode changes:
the build stops with a hint to run `vid2book run outline`, because the file may carry
the user's edits.

### D38. The outline pause lives in the front end
The core never prompts. `Pipeline` takes an `OutlineReview` callback; the CLI shows the
outline as a tree and offers continue, edit (`$EDITOR`) or stop. An outline is saved
with `approved: false` when the pause is on and becomes `approved: true` once accepted,
so later builds (and phase 6's `add-lang`) do not pause again. Outlines written before
this field existed count as approved.
- Stopping, or running without an interactive terminal, ends the build with a hint;
  the same `build` command continues. `resume` stays with phase 9.
- An edited outline is checked before writing (unknown units, duplicate or malformed
  section ids, prerequisites that are not earlier sections). Units the edit no longer
  accounts for are a warning, not an error.
- `run outline` with the pause on leaves the new outline unapproved; the next `build`
  shows it.

### D39. The glossary depends on the units, not on the outline order
It is made after the pause, from the definition and concept units the outline keeps,
and reused while that set of units is unchanged. The section that introduces a term is
computed from the outline when needed (the first section holding one of the term's
units, else the first whose units mention it). Renaming or reordering sections thus
does not remake the glossary; sections whose glossary terms change are rewritten
through the existing input digest (D30). The glossary call uses the `strong` role: term
renderings decide how every section names things.
- Large projects are split into calls of 300 units; entries are merged by term, the
  first definition wins.
- The glossary is in the document language only. Language-pair term mappings and
  hand corrections under `overrides/` arrive with localization (phase 6).

### D40. The concept map is derived, and drawn as a list for now
`synthesis/concept-map.json` needs no model call: nodes are sections with the terms
they introduce, edges are prerequisites and "a term introduced in A is used in B"
(only from earlier to later sections). The site shows it as a linked list (builds on,
introduces, needed for); the Markdown output adds Mermaid source, which GitHub and
Obsidian draw. A drawn diagram on the site waits for an offline Mermaid bundle
(phases 5 and 8), so the site stays free of scripts.

## 2026-11-16 — Learning layer decisions (spec revision)

The user asked for material that teaches, not only prose: diagrams, quizzes, exercises,
interactive parts, adapted to the kind of source, with a lean default and nothing
padded. The spec was revised (sections 2, 3, 5, 7, 8, 14, 15, 18). The decisions:

### D41. Learning aids are fenced blocks with a YAML body, in a registry
Every aid (`objectives`, `quiz`, `exercise`, `compare`, `diagram`, `stepper`, `summary`,
`correction`) is a fenced block whose body is YAML. `document/blocks/` holds one entry
per kind: a Pydantic schema, a validator, a site and an md renderer and a source label
(from the video with timestamp refs, or added by the model). New kinds need no pipeline
change. The section body stays a Markdown string (no AST); existing `:::` prose blocks
stay. The intermediate format moves to `FORMAT_VERSION` 2. YAML validates with
Pydantic, so the model's output can be checked before it is published.

### D42. Diagrams are drawn by an in-house SVG renderer, not Mermaid
Diagrams are structured YAML (flow, sequence, state, timeline, tree; about 12 nodes at
most) rendered to SVG by our own code. Research on 2026-11-16: mermaid 12.3.0's
`mermaid.min.js` is 5.28 MB, which every offline HTML file would have to embed, and it
bundles elkjs 0.12 (EPL-2.0 OR GPL-3.0), awkward for an MIT project; Mermaid source
cannot be validated from Python without a browser. SVG needs no JavaScript in the site
or the PDF. The md output still gets Mermaid source, which GitHub and Obsidian draw.
This supersedes the "offline Mermaid bundle" note in D40.

### D43. Phase order: the learning layer comes before the visual phase
New order: 4 block model + interactive site, 5 context profile + enrichment +
corrections, 6 reader experience, 7 visual (old 4), 8 gaps and validation, 9
multilingual, 10 export and PDF, 11 resilience, 12 optional. Validation, localization
and the visual aids (step-by-step code diff) all build on the block model, so it comes
first. Old phase 8 (site interaction) is absorbed into 4 and 6.

### D44. Default `pedagogy: lean`; aids are grouped by token cost
Aids fall in three classes: derived (0 tokens), piggyback (more output in the existing
write call) and one optional enrichment call per section. `lean` keeps the first two;
`standard` and `full` turn on the enrichment call (the exact split is decided in phase
5). No separate planner and generator calls. Reason: the user's principle that the
default is lean and every extra call is opt-in and priced by `estimate`.

### D45. Default `fact_check: verify`; errors in the source are shown, not hidden
New quality principle 8 ("do not teach wrong things"). The write call flags suspects at
no extra cost; only flagged items get one independent verification call. Confirmed
items become a `correction` block (kinds `error`, `outdated`, `caution`, `conflict`);
unconfirmed ones are dropped or shown as "not verified". `audit` checks every unit and
is opt-in because it is expensive. Phase 4 renders corrections, phase 5 detects them.

### D46. The interactive page becomes the site output
The single-file offline page built by hand for the test book (sidebar, search, hash
routing, theme, player modal, quiz answers behind buttons, mobile layout) moves into
`src/` on top of `Book` and `i18n`, replacing `NativeSiteBuilder`'s plain output. D18
(in-house renderer) still holds; this is its new form.

### D47. Anki export is a TSV file
genanki 0.13.1 has not changed since 2023-11. Anki imports TSV natively, so no
dependency is needed.

### D48. The PDF method is chosen in the export phase
Because diagrams are SVG, both WeasyPrint and a headless browser (Playwright) remain
possible; the choice waits for phase 10 and the criteria in spec section 7.

### D49. The mind map maps the subject's concepts, not the section's headings
A map built from the headings repeats the speaker's structure and wording; the reader
needs the concepts of the subject and how they relate. The `mindmap` learning block
holds that concept tree (each node with a short note and, optionally, the heading that
explains it); the write call produces it in phase 5 at no extra call, and it is
fact-checked like the rest of the section. Without the block the map is still derived
from the headings and glossary (0 tokens), so older sections keep a map. Outputs show
the map at the end of the section, not where the block stands. Clicking a node opens
its note and a "go to topic" link instead of jumping into the text (user request,
2026-11-16).


## 2026-11-16 — Phase 5 decisions (context and enrichment)

### D50. Drafts are kept apart from the published sections
The writer's text goes to `drafts/<language>/<section>.md`; the enrichment and
fact-check results go next to it as JSON, each with the digest of its input. The
section in `sections/` is composed from these without a model call. Reason: changing
`pedagogy` or `fact_check` must not need a new write call, and flags that `off`
removed must come back when the mode changes. The section file records the digest of
the composed text and is rewritten only when that changes, so a hand edit survives a
rebuild in which nothing upstream changed (locking and `overrides/` stay in phase 11).

### D51. The pedagogy split
`lean`: no enrichment call. `standard`: diagram, compare table, stepper, exercise.
`full`: also pretest, deeper explanation, focus check. Per-aid switches under `aids`
override the level. The series profile narrows the aids to those that suit the series
(exercises rarely suit a talk); an aid the user switched on explicitly is requested
even when the profile leaves it out. The focus check is always allowed when enabled.

### D52. The writer always flags; `fact_check` is applied afterwards
The write call marks suspect statements as `correction` blocks with `verified: false`
whatever the mode, so its prompt and cache do not depend on `fact_check`. `off` drops
the flags, `flag` shows them as not verified, `verify` makes one independent call per
flag (confirmed: the verifier's wording with `verified: true`; rejected or unsure:
dropped, so nothing unverified reaches the reader), `audit` also checks all of a
section's units in one call per section rather than one call per unit (same
coverage, far fewer calls). Verdicts are kept per flag text.

### D53. An aid that fails its checks is left out and reported
Spec stage 10b says an aid with no gap, prerequisite or correction behind it is
"marked". With no gap analysis yet (phase 8), the enrichment check asks for a retry
when a model-added aid has no `because`, names an unknown heading or cites a
reference outside the section; what still fails is left out and listed under
`dropped` in `reports/learning.json`, and the CLI warns. Published model-added aids
are always marked as supplements (dashed box, label).

### D54. Named documentation is a `docs` learning block
The writer lists documentation the speaker names in a `docs` block (no extra call).
Outputs do not show it in place: the references page lists it by section, and every
link is marked "not verified" because the model cannot open the web. Only http(s)
links pass the validator.

### D55. Pretest and the deep layer reuse existing forms
The pretest is a `quiz` block with `pretest: true`, placed after the objectives; it
does not count towards objective coverage. The enrichment step's deeper explanations
are `:::supplement` blocks (collapsed, marked as added by the AI). Reading modes need
no change: Short hides supplements and exercises, as before.

### D56. The series profile is never overwritten once edited
`synthesis/profile.json` stores the digest of its editable fields as the model wrote
them; when the file no longer matches, the user has edited it and it is kept (also by
`run write`). A profile that cannot be read stops the run with the file named instead
of being replaced, since it may hold the user's edits. It is made from metadata and
topics, not the outline, so editing the outline does not redo it.

### D57. Mind map anchors name the heading text
The writer cannot know the ids the renderer gives headings, so a `mindmap` node's
`anchor` may be the heading's text; it is resolved to the heading id when the map is
drawn. Heading ids still work.

### D58. Reader data stays in the browser, per book
Highlights, notes, cards, bookmarks, review state, quiz progress and the reading
position are kept in `localStorage` under keys with the book key, as reading progress
already was. There is no account or server; JSON export/import moves them between
browsers. A highlight is anchored by its text plus 32 characters of context on each
side and an offset hint, so it survives small changes to the page around it; one that
can no longer be found stays listed on the notes page.

### D59. Review queue: Leitner boxes, filled by reading
Items enter the queue when their section is marked as read (questions and terms), when
a question is answered wrong, or when the reader makes a card. "I knew it" moves an
item up a box (1, 3, 7, 16, 35 days); "Again" puts it back to the start and asks again
in the same session. No daily cap: marking a section as read is the reader's choice of
how much to add.

### D60. Pages by heading are opt-in
The spec asks for pagination; the compact layout already folds subsections, so one
page remains the default and "pages by heading" is a display setting. A page is a `##`
subsection; the text before the first one joins page 1 and the mind map sits on the
last page. Page changes are hash routes to the heading, so back/forward and bookmarks
work.

### D61. Lazy rendering without `content-visibility`
Only the current view is laid out (others are `display: none`), mind maps are drawn on
first display and highlights are placed when a section is first opened.
`content-visibility: auto` was left out: jumping to anchors and returning to a scroll
position become jumpy with estimated sizes, for little gain on a page this size.

### D62. Wide diagrams get a second, top-down drawing
A left-to-right diagram shrinks to unreadable at phone width. The renderer also draws
it top-down (except sequence diagrams, which have no direction) and the site shows
that copy below 600 px. The Markdown export is unchanged.

### D63. The gap call writes the boxes that fill its gaps
Spec stage 9 finds gaps and proposes content; stage 10 writes from units and gaps.
The writer may not add facts beyond the units, so a gap it was told about would either
stay unanswered or tempt it to break that rule. The gap call therefore writes the
supplement box for each gap it fills, and composition places the box under the
heading the gap names. Every box the model adds is tied to a gap by construction
(quality principle 9), and the writer's grounding rule stays as it is. The writer still
gets the gaps: it must not explain a filled one again, and it flags outdated ones.

### D64. `gap_filling` levels and severities
`light` fills high-severity gaps, `thorough` high and medium ones, `none` skips the
stage and its call. Low gaps are recorded, never filled. At most five gaps per section,
the most important first; an empty list is a valid answer. Changing the level changes
the gap prompt and therefore redoes the gaps and the drafts of every section.

### D65. Outdated gaps go through the fact check
A gap of kind `outdated` gets no box. It is passed to the writer, which keeps what the
video says and raises a `correction` flag when it agrees; the independent check of
`fact_check: verify` then confirms or drops the flag. A second, unverified route to the
same claim would bypass that check.

### D66. Phase 8 in two parts
Phase 8 is built in two sessions: 8a (gaps and supplement boxes) and 8b (validation,
quality report, evaluation set). The stage registry lists delivered phases explicitly
and marked `gaps` as delivered ahead of the rest of phase 8 until 8b was done.


### D67. No Pagefind: the site keeps its own search
D18 planned Pagefind for search in phase 8. The site has since become one offline
`index.html` (D46) with its own full-text search over sections and glossary. Pagefind
indexes multi-page sites and loads its index with `fetch`, which does not work when the
page is opened from disk, and it would add a dependency for no gain. Decided with the
user on 2026-11-16.

### D68. C# syntax check through an optional tree-sitter extra
Python, JSON and YAML are parsed with the standard library and PyYAML. C# needs a real
parser; `tree-sitter` 0.26 and `tree-sitter-c-sharp` 0.23 ship wheels for macOS, Linux
and Windows (checked 2026-11-16), so they form the optional `syntax` extra. Without it,
C# blocks count as unchecked and `doctor` warns. Tutorial code is mostly fragments, so a
block that fails as written is tried again as class members, as attributes before a
member, and as the tail of a method chain; a block that fails only where it elides code
(`...`) is unchecked, not an error. On the .NET book this leaves 3 of 359 C# and JSON
blocks failing, all of them real (two documents in one block, a type before top-level
statements).

### D69. Errors fail a section, warnings are reported
Errors: format problems, broken links and mind-map anchors, timestamps past the end of
the video, forbidden phrases, misrecognized spellings, focus findings, and the model's
contradictions and false attributions. Warnings: syntax errors (the code comes from the
video, and a rewrite must not complete it), paragraphs that cite no unit (a ratio, not a
verdict), and a glossary term written without its rendering (a heuristic). Only errors
start the rewrite and the visible warning.

### D70. The rewrite works on the published section and is kept
The rewrite (`revise` prompt) gets the published section, its units and the list of
errors, and must return the whole section passing the format check, at least 60 % of
the original length. The result replaces the published file and its digest is stored as
`revised` in the front matter, so the writing stage keeps it while the draft and extras
are unchanged. The rewritten text is checked again (deterministic checks and one more
model call). A section whose text matches neither the composed nor the revised digest
was edited by hand: it is checked and reported, never rewritten.

### D71. Unlinked paragraphs are counted, not removed
The spec asks that every claim attributed to the video is tied to a unit. In the
section format every top-level paragraph speaks for the videos (the style guide forbids
mentioning them; additions go into marked boxes), so a paragraph without a timestamp
reference counts as unlinked. A paragraph that ends with a colon only introduces what
follows and is not counted. Whether an unlinked sentence is actually unsupported is the
model check's `attribution` finding; that one is an error and is moved into a
supplement box or deleted by the rewrite.

### D72. The validation result lives next to the draft
`drafts/<language>/<section>.check.json` keeps the last result with a key over the
checked text, the review prompt, the check version and the book-level inputs (durations,
section ids, glossary, misrecognized spellings, focus findings). An unchanged section is
not checked again; `vid2book run validate` checks everything again (identical prompts
still come from the answer cache). The quality report is rebuilt from these files on
every run.

### D73. The evaluation set
The synthetic set (two fake videos, the fake provider) runs with the unit tests and
compares the quality metrics and the judge's grades with
`tests/fixtures/evaluation/baseline.json`; a metric may improve, never get worse.
The real set (`docs/evaluation/set.yaml`) runs by hand with `pytest -m eval` and stores
metrics and grades only in `docs/evaluation/results/`. It holds one video for now (the
smoke test's CC BY lesson); the spec asks for two or three, to be added by hand once
suitable reuse-friendly videos are chosen.

### D74. Local files are a source of their own
The spec planned a `local` source for a later release (section "Kaynak katmanı"); it
is added now as an optional phase, because downloaded courses are a common input.
- Files stay where they are. Media the pipeline needs is linked with a symbolic link,
  never copied (courses are gigabytes) and never deleted: removing a link or a project
  leaves the original alone. A later frame stage must delete only the link.
- Transcripts come from sidecar subtitle files, read with the existing WebVTT reader
  (SubRip differs only in its header and cue numbers). The file name gives the
  language. A course often ships machine translations next to the original, and the
  names do not say which is which, so the spoken language is a setting
  (`transcript.source_language`, `--source-lang`) instead of a guess; without it every
  track is marked "unknown original" and a note says how to choose.
- Ids are readable and stable (folder numbers plus the file name, a short hash on a
  clash), so `--only` positions and section references stay meaningful.
- Natural sort, hidden files skipped, symbolic links followed only inside the folder.
  Course archives (`.zip`, `.rar`) are ignored; reading them is deferred, since
  unpacking untrusted archives needs its own safety design.
- Sources say whether they are `throttled`; the pause between requests exists for
  YouTube's rate limits and would add minutes to a local course for nothing.

### D75. Links get the stored video address
`Source.timestamp_url` and `Source.embed` now receive the `url` from the video's
`meta.json`. A YouTube link can be rebuilt from the id, a local file's cannot, and
keeping a path table inside the source would make it stateful across runs. The site
accepts `file:` addresses for the player (a `<video>` element; still no raw HTML from
source data), and the Markdown export links them like any other address.

### D76. `serve` streams local videos
A page served over http may not open `file:` addresses, and some viewers (embedded
previews) block them even for a page opened from disk. `vid2book serve` therefore
serves a project's local videos under `/_media/<video id>` with byte ranges, so the
player can seek; the site switches to that address when it is served over http.
Only files named in the project's metadata can be requested, by id, so no path from
the request reaches the filesystem. When a video still fails to load, the player shows
a short note instead of an empty frame.

### D77. Screenshots before the visual stage
The reader asked for pictures where the videos show something words cannot. The syntax
was reserved for phase 7 (spec section 15); only its output side is built now: a
writer (person or model) picks the moment, the export stage cuts that frame with ffmpeg
and the outputs show it with its description and a link. Frame selection, frame
understanding and code reconstruction from frames stay in phase 7. Frames are cut at
export rather than at acquisition because only written sections know which moments
they need; they are cached per video so exports stay fast. A missing frame (no ffmpeg,
YouTube video not downloaded) degrades to the description and the link, never to a
broken image. External images stay forbidden to keep outputs offline.

### D78. Subtitles in the player, and a library
Local courses usually ship subtitle files, and the player showed none. `serve` looks
them up for each video on every request (the same rules as the transcript stage: next
to the video, or in a `subs/`, `subtitles/` or `captions/` folder beside it, the file
next to it winning) and serves them as WebVTT, converting SubRip on the fly, so a file
added later appears without exporting again; nothing is copied into the site.
The browser parses the files (`<track>`, mode `hidden`) but the page draws the active
cues in its own layer. Native rendering was tried first: Chrome stops wrapping lines
once `::cue` changes the font size, and setting track modes while tracks load showed
two tracks at once. Drawing them ourselves gives the same wrapping, size and height in
every browser, which is what readers need when slides carry text at the bottom: a
language menu (last choice, then the book's language, then the spoken one), A−/A+ and
up/down, all remembered. Cue text goes through `getCueAsHTML`, which yields only
WebVTT nodes. The frame rather than the video goes full screen so the layer stays
visible; the browser's own captions menu still works and is taken over. A page opened
from disk gets none (browsers refuse
`<track>` from `file:`). YouTube embeds ask for captions in the reader's language.
Media addresses became relative (`../_media/`) so a site works both at the server root
and mounted under a project name. `serve --all` mounts every project with a site under
its name and lists them at `/`; only `out/site` folders are reachable, directory
listings are off, and the list is read at start (restart to see a new book).

### D79. Books can be written by a coding assistant, outside the pipeline
Many users have a coding assistant but no API key. The parts they need already exist:
`build` keeps the transcripts when no provider is set, sections are plain files in a
documented format, and `export` and `serve` call no model. What was missing is a guide
and two small helpers, kept in `scripts/` rather than in the CLI because they add no
pipeline stage and the spec has no such command.
