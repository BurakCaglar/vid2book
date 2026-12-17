# Changelog

All notable changes to this project are recorded here, one entry per delivery phase
(see `PROJECT_SPEC.md`, section 15).

## [Unreleased]

### Added

- `docs/writing-with-an-assistant.md`: how a coding assistant writes a book without an
  API key, with `AGENTS.md` pointing assistants to it and two helpers,
  `scripts/dump_transcripts.py` and `scripts/check_sections.py` (DECISIONS.md, D79).

### Changed

- The README is rewritten for new users: a quick start, both ways of writing a book and
  an example made from a Creative Commons video. Internal handoff notes are removed.
- The README and the descriptions present vid2book as a tool for explanatory videos in
  general, not only for programming. The prompts are still written for software
  tutorials.
- The GitHub Actions workflow is removed; the checks run locally before each commit.

### Fixed

- A local video that was moved or deleted no longer shows the "run vid2book serve"
  note while the server is running. Served over http, the player asks the server and
  names the missing file, or says the browser cannot play it; the link to the source
  is hidden when the file is gone.
- `click` is a declared dependency. The outline review imports it, and typer 0.29 no
  longer installs it, so the CLI failed to start without the `asr` extra.

### Optional — Subtitles in the player and a library

Added

- `vid2book serve` serves the subtitle files of local videos as WebVTT. The player
  shows them in the book's language when there is one, with a language menu, size
  (A−/A+) and height (up/down) controls and full screen; the choices are remembered.
  YouTube embeds ask for captions in the reader's language.
- Subtitle files are also found in a `subs/`, `subtitles/` or `captions/` folder beside
  a video, for the transcript and for the player.
- `vid2book serve --all` serves every book in the workspace with a library page at `/`
  (DECISIONS.md, D78).

Deferred

- Translating subtitles into the book's language; only existing files are shown.

### Optional phase 7 (part) — Screenshots

Added

- `![description](frame:<video id>@<seconds>)` in sections: the export stage cuts the
  frame with ffmpeg, caches it in `videos/<video>/frames/` and shows it in the site and
  the Markdown export with a caption and a link to the moment (DECISIONS.md, D77).
- The section check refuses any other image; a screenshot counts as a citation.

Deferred

- Frame selection, frame understanding and code from frames (the rest of phase 7).
- Screenshots of YouTube videos, which need the visual stage's download.

### Optional phase — Local files source

Added

- `LocalSource` (`local:` ids): `vid2book build <folder or video file>`. Folders are
  scanned recursively in natural order, subfolders become groups, lesson numbers are
  dropped from titles; hidden files, non-media files and links leaving the folder are
  skipped (DECISIONS.md, D74).
- Sidecar subtitles (`.srt`, `.vtt`; language from the file name, `en`, `en-US` or
  `en_US`) are the transcript; videos without one go to speech recognition. `--source-lang` /
  `transcript.source_language` names the spoken language when several are present.
- Media is linked into the workspace with symbolic links; originals are never copied,
  moved or deleted. Durations come from ffprobe when it is installed.
- The site plays local files in a `<video>` element; timestamp links are `file:` URIs
  with `#t=` (D75).
- `vid2book serve` streams local videos with byte ranges (seeking works); the site uses
  that address when served over http and shows a note when a viewer blocks local
  files (D76).

Changed

- `Source.timestamp_url` and `Source.embed` receive the video's stored address (D75).
- Sources declare `throttled`; the pause between requests applies only to YouTube.
- A video file given to `build` is an input, no longer read as a URL list.

Deferred

- Reading course code archives (`.zip`, `.rar`) next to the videos.

### Phase 8b — Validation, quality report and evaluation set

Added

- Stage 12 `validate`, between writing and export. Deterministic checks: section format
  (references, block schemas, every objective tested), internal links and mind-map
  anchors, timestamps within their video, forbidden phrases per language
  (`document/forbidden.yaml`), glossary consistency and misrecognized spellings, code
  syntax without running it, paragraphs that cite no unit (DECISIONS.md, D69, D71).
- Code syntax: Python, JSON (comments allowed) and YAML always; C# with the optional
  `syntax` extra (tree-sitter), which `doctor` reports (D68).
- A model check per section (prompt `validate` v1) for contradictions with the units and
  content attributed to the videos that no unit has; the enrichment call's focus
  findings now count as errors.
- A section with errors is rewritten once (prompt `revise` v1) and checked again; if it
  still fails, it is published with a visible warning in the site and in Markdown and
  listed in the report. Hand-edited sections are checked but never rewritten (D70).
- `reports/quality.json`: per-section results and the metrics of spec section 14
  (coverage, unlinked and focus ratios, code syntax, forbidden phrases, objective
  coverage, unjustified additions, corrections, failed checks, tokens); `build` prints
  a summary. Consensus and equivalence stay "n/a" until phases 7 and 9.
- `vid2book run validate` checks every section again.
- Evaluation set: the synthetic set runs with the unit tests against a stored baseline;
  the real set runs by hand with `uv run pytest -m eval`, grades sections with an LLM
  judge (prompt `judge` v1) and stores the results in `docs/evaluation/results/`; a
  manual checklist is in `docs/evaluation/checklist.md` (D73).

Changed

- Phase 8 is complete: `run validate` works and the early-stage exception for `gaps` is
  gone.

Deferred

- Pagefind search: dropped; the offline site keeps its own search (D67).
- Frame references (phase 7) and cross-language equivalence (phase 9) are not checked.
- The real evaluation set has one video instead of two or three (D73).
- Only tested with the fake provider; no real model call yet (D35).

### Phase 8a — Gap analysis and supplement boxes

Added

- Stage 9 `gaps`: one call per section before writing finds unstated prerequisites,
  concepts passed over quickly, unexplained code, missing error cases and possibly
  outdated APIs, with severity, heading and the reader's question; results in
  `synthesis/gaps.<language>.json`, reused per section while the input is unchanged.
- `gap_filling` now works: `light` fills high gaps with a supplement box, `thorough`
  also medium ones, `none` skips the stage. Boxes are placed under the heading the gap
  names (DECISIONS.md, D63-D64).
- `vid2book run gaps` re-runs the analysis; `build` prints the number of gaps found and
  filled.

Changed

- The writer gets the filled and the outdated gaps; it does not explain filled ones and
  flags outdated ones as corrections for the fact check (D65). Prompt `write` v4.
- The enrichment call is told which gaps already have a box. Prompt `enrich` v2.
- The writer's and the gap call's shared prompt material moved to
  `pipeline/sections.py`.

Deferred

- Validation (stage 12), the quality report and the evaluation set: phase 8b.
- Gaps across sections and repository-versus-video differences: phase 7.
- Only tested with the fake provider; no real model call yet (D35).

### Phase 6 — Reader experience (site)

Added

- Highlights in four colours, strike-through and notes on any passage; personal cards
  from a selection or from scratch. Kept in the browser; exported as JSON or Markdown
  and imported from JSON on the new "My notes" page.
- Review queue ("Review" page): questions and terms of the sections marked as read,
  questions answered wrong and personal cards, in Leitner boxes (1, 3, 7, 16, 35 days).
  Terms without a recorded section belong to the first section that uses them.
- Pages by `##` heading (a display setting; one page stays the default), an "On this
  page" list, a page counter, and previous/next that step through pages first.
- Reading time per section, "continue where you left off" on the home page, bookmarks
  (toolbar button or `b`).
- Display settings: text size, line width, section layout, and where the video opens;
  on screens 1200 px and wider the player docks beside the text.
- Keyboard: `/` search, `?` shortcut list, `b` bookmark, arrows for pages and sections;
  focus moves to the new content after navigation; `aria-current` in the contents.
- Half-answered quizzes are restored after a reload (choices tried, order, matches,
  gaps, open answers); ordering questions can also be dragged (mouse or touch).
- Code fences take `title=<name>`; adjacent named snippets become tabs.
- Diagrams laid out left to right get a top-down copy that the site shows on narrow
  screens; long sequence labels wrap to two lines instead of being cut.
- Larger mind map text.

Deferred

- Pretest as a separate site feature: the format has `pretest: true` quizzes since
  phase 5; nothing site-specific was added (spec section 15 also lists pre/post tests
  as deferred).
- Installable offline app (PWA): optional in the spec; the single file already works
  offline.
- Lazy rendering is limited to what needs it: only the current view is laid out,
  mind maps draw on first display and highlights are placed when a section is first
  opened (DECISIONS.md, D61).

### Phase 5 — Context and enrichment

Added

- Settings `pedagogy` (`lean` default, `standard`, `full`), per-aid switches under
  `aids` and `fact_check` (`off`, `flag`, `verify` default, `audit`); `build` options
  `--pedagogy` and `--fact-check`.
- Series profile (`synthesis/profile.json`): one cheap call per series from the video
  metadata and topics; read by the writing and enrichment steps; an edited profile is
  never overwritten.
- The write call (prompt version 3) also writes objectives, a quiz of three to five
  questions, the summary, the concept mind map, correction flags and the documentation
  the speaker names, and is told how the reading modes layer a section.
- Objective coverage: every objective must be tested by a quiz question; a miss sends
  the section back once.
- Enrichment (stage 10b, `standard`/`full`): one call per section for diagrams, compare
  tables, steppers, exercises, a pretest, deeper explanations and a focus check, from
  flat wire schemas, validated and inserted under the matching heading. Aids that fail
  their checks are left out and reported.
- Fact check: flags are dropped, shown as not verified, or checked by one independent
  call each; `audit` also checks every unit of a section in one call.
- `docs` learning block; named documentation appears on the references page (site and
  `references.md`) with its links marked as not verified.
- Quiz blocks may be a pretest (`pretest: true`).
- `reports/learning.json`: aids, dropped aids, focus findings and correction counts
  per section; the CLI prints a one-line summary.

Changed

- Sections are composed from a draft (`drafts/<language>/`) plus the enrichment and
  fact-check results; a section file is rewritten only when the composed text changes.
- Mind map anchors may name the heading text.

Deferred

- Automatic rewrite of paragraphs the focus check finds (phase 8); focus findings go
  to the report only.
- Supplement boxes tied to gaps (needs the gap analysis of phase 8).
- No real model call has been made yet (DECISIONS.md, D35); everything was tested
  with the fake provider.

### Phase 4 — Learning blocks and the interactive site

Added

- Learning blocks in the intermediate format (format version 2): a fence `{kind}` with
  a YAML body. Kinds `objectives`, `summary`, `quiz` (multiple choice with an
  explanation per option, code reading, ordering, matching, cloze, open self-check
  questions with a hidden model answer), `exercise`,
  `compare`, `diagram` (flow, state, sequence, timeline, tree and layered
  architecture), `stepper`, `correction` and `mindmap` (the concept map of the
  subject, drawn at the end of the section), each with a schema, a validator and
  site and Markdown renderers (`document/blocks/`). Model-added blocks must say why
  they were added. Invalid blocks are shown as a visible warning.
- Diagrams (flow, state, sequence, timeline, tree, layered architecture; up to 12 nodes) drawn as SVG by an
  in-house renderer (`document/diagrams/`); the Markdown output carries Mermaid source.
- The site is now one offline `index.html` (moved in from the hand-made test page and
  built on `Book` and the interface strings): sidebar, search, routing, progress,
  light/dark theme, copy buttons, player modal for sources with an embeddable player,
  interactive quizzes and step-through, compact layout (core content open; quizzes,
  exercises, side blocks, long code and long tables collapsed), reading modes Short / Normal / Deep, a mind map at the end
  of each section (a drawn map: centre node, coloured branches left and right,
  collapsible; a node opens a card with a short note, its sub-topic counts and a
  link to the text), glossary, concept map, references and corrections pages.
- Derived aids without a model call (`document/derived.py`): section mind maps, the
  references page (videos, description links, repositories) and the corrections page.
  The Markdown output gets `references.md`, `corrections.md` and a mind map per section;
  quiz answers and exercise solutions follow the section body.

Changed

- Code highlighting shows what a lexer cannot parse (e.g. an HTTP request line
  without a version) as plain text instead of a red error box.
- `NativeSiteBuilder` and its Jinja2 templates are replaced by
  `InteractiveSiteBuilder`; Jinja2 is no longer a dependency.
- Stage and command phases follow the new order (visual stages: phase 7, gaps and
  validation: 8, localization: 9, `estimate`/`resume`/`regen`: 11).

Deferred

- The writing stage does not produce learning blocks yet (phase 5).
- Tabs for related code snippets, drag-and-drop for ordering questions, restoring a
  half-answered quiz after a reload (phase 6).

### Plan change (2026-11-16)

- The spec gained the learning layer: learning blocks (objectives, quizzes, exercises,
  comparisons, diagrams, step-through, summaries, corrections), a series profile, an
  optional enrichment call, `pedagogy` (default `lean`) and `fact_check` (default
  `verify`) settings, and two quality principles (do not teach wrong things; no
  needless model additions). See DECISIONS.md D41-D48.
- Phases were reordered: 4 block model and interactive site, 5 context and enrichment,
  6 reader experience, 7 visual (was 4), 8 gaps and validation, 9 multilingual, 10
  export and PDF, 11 resilience, 12 optional.
- Deferred: ask-the-document (phase 12), compiled companion project and code verifiers
  (phases 7/8), capstone project, topic-specific tools, data charts, pre/post quiz.
  Dropped for now: per-section feedback.

### Phase 3 — Playlist synthesis

Added

- Two-step synthesis: the units of each video are grouped into topics
  (`synthesis/topics.json`), then one call arranges the topics of all videos into the
  outline. Subjects that start in one video and end in another meet in one section.
  Adding a video redoes only that video's topics.
- `per-video` mode (`--mode per-video`): one section per video, in video order; every
  page names its source video. The glossary and concept map cover the whole series.
- Outline pause: `build` shows the outline as a tree and asks to continue, edit it in
  `$EDITOR` or stop. Edits are checked before writing. Without a terminal the build
  stops with a hint; `--yes` skips the pause.
- Series glossary (`synthesis/glossary.<language>.json`): terms in their original
  form, their rendering in the document language and a definition. Sections are
  written with the terms they use, so a term is named the same way everywhere and is
  explained where it is introduced.
- Concept map (`synthesis/concept-map.json`), derived from the outline and the
  glossary: what each section builds on, the terms it introduces and the sections that
  use them.
- Glossary and concept map pages in the site and the Markdown output (the Markdown
  concept map includes Mermaid source).
- `status` shows the mode, whether the outline is approved and the glossary size.

Changed

- The outline prompt works on topics instead of units (version 2); the writing prompt
  gained the glossary and a rule for points repeated across videos (version 2). Existing
  sections are rewritten on the next build because their input changed.
- `outline.yaml` gained `mode`, `approved` and, per section, `video` (all optional;
  phase 2 outlines remain valid and count as approved).
- `BuildResult.write` and `BuildResult.export` are empty when the build stops at the
  outline pause (`paused`).

Not verified

- Still no real API call (DECISIONS.md, D35): the topics, outline, glossary and writing
  prompts have only met the fake provider. Run `uv run pytest -m smoke` with
  `ANTHROPIC_API_KEY` set before relying on them.

Deferred to later phases

- Hand corrections of the glossary under `overrides/` and language-pair term mappings
  (phase 6).
- A drawn concept map and Mermaid on the site; glossary tooltips (phases 5 and 8).
- Updating the outline of an existing project when the playlist changes, `resume`,
  cost estimate (phase 9).

### Phase 2 — Text pipeline

Added

- LLM layer: one interface for text, text with images and schema-conforming output
  over the official `anthropic`, `openai` and `google-genai` SDKs, plus
  OpenAI-compatible local servers. Roles (`cheap`, `vision`, `strong`) map to models
  in a packaged data file that settings override.
- Answers are validated against their schema and asked for again when invalid;
  bounded concurrency, timeouts and SDK-level retries; an on-disk answer cache keyed
  by prompt version, model and input; token use per stage in `reports/usage.json`.
- Versioned prompt files and a style guide in `src/vid2book/prompts/`. Source text
  enters prompts only as tagged data blocks.
- Transcript term correction (end of stage 3): the model proposes spelling fixes,
  only small ones that match the text are applied, and each is recorded.
- Stage 7 (knowledge units) behind the extraction engine, with evidence quotes
  checked against the transcript.
- Stage 8 (outline): concept-based `synthesis/outline.yaml` in which every unit is
  placed or excluded with a reason. Hand edits are kept.
- Stage 10 (writing): one section at a time from its own units, in the intermediate
  format documented in `docs/format.md`, with timestamp references checked against
  the units.
- Stage 13 (export): portable Markdown and a basic static site (navigation, code
  highlighting, light and dark mode, print style, source credits) from the same
  section files. The site generator is a small built-in renderer behind an interface.
- CLI: `build` now runs through to the outputs; `serve` and `export` work; `init
  --model` for local servers; `status` shows units, outline and outputs; `doctor`
  shows the model behind each role.
- Interface strings for generated documents in English and Turkish, with English as
  the fallback.
- Documentation: `docs/format.md`, `docs/adding-a-provider.md`; architecture,
  troubleshooting and README updated.

Changed

- `build` needs a configured provider from the knowledge-unit stage on. Without one
  it stops after the transcripts, keeps them and says what to do.
- `transcript.json` gained `corrections` (optional; older files remain valid).

Not verified

- No adapter has made a real API call yet: no key was available while this phase was
  built. The Anthropic request shape was checked against the installed SDK and its
  documentation, and against a stand-in client. Run `uv run pytest -m smoke` with
  `ANTHROPIC_API_KEY` set before relying on it.
- The default model ids for OpenAI and Gemini come from one documentation page each.
  Gemini has no default for the `strong` role.

Deferred to later phases

- Outline pause, glossary, concept map, `per-video` mode, cross-video merging
  quality (phase 3).
- Image input exercised for real, screenshots, code diffs (phase 4).
- Supplement boxes and gap filling (`gap_filling` is ignored for now), Mermaid, the
  full validation stage, per-language forbidden-phrase lists (phase 5).
- More than one output language (phase 6). `pdf` and the optional formats; the
  complete parsed document tree shared by all exporters (phase 7).
- Embedded player, search, glossary tooltips, questions (phase 8).
- Cost in currency, `estimate`, `--budget`, incremental cache invalidation, prompt
  caching and batch processing (phase 9).

### Phase 1 — Foundation

Added

- Project skeleton: `uv` project, MIT license, ruff, mypy (strict), pytest, GitHub
  Actions workflow for Linux, macOS and Windows.
- Versioned Pydantic schemas for `project.yaml`, `meta.json`, `transcript.json`,
  `run-manifest.json`, the video index, acquisition records and the resolve report.
- Layered settings (command line > `project.yaml` > user config > defaults) and API
  key storage in the system keyring or environment variables.
- Workspace layout with sanitized paths; nothing is written outside the workspace.
- Source layer: a `Source` interface with a YouTube implementation on yt-dlp (single
  videos, several URLs, playlists, URL list files, `--only` / `--exclude`).
- Stage 0 (resolve), stage 1 (acquire) and stage 3 (transcript). Transcript priority:
  manual subtitles in the spoken language, local speech recognition, auto captions.
- Optional local speech recognition (`vid2book[asr]`): mlx-whisper on Apple silicon,
  faster-whisper elsewhere; long audio is split at silences and mapped back onto the
  original timeline.
- CLI: `init`, `doctor`, `build`, `run <stage>`, `status`, `clean`. The commands of
  later phases (`estimate`, `resume`, `regen`, `add-lang`, `export`, `serve`) exist
  and say which phase delivers them.
- Documentation: README, `docs/architecture.md`, `docs/troubleshooting.md`.

Deferred to later phases

- LLM layer and the transcript term-correction pass (phase 2).
- Video download is implemented but `build` does not trigger it until the visual
  stages exist (phase 4); automatic resolution upgrade also arrives then.
- Cache layer, real `resume`, updated playlists, disk-full and mixed-language
  handling (phase 9).
