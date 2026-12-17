# Architecture

vid2book is a pipeline of stages. Each stage reads files from a project directory and
writes files back, so any stage can be re-run on its own. Every file has a versioned
Pydantic schema (`src/vid2book/schemas/`). The core is a library; the CLI is a thin
front end and a web UI can reuse the same core later.

This document describes what exists after phase 4. `PROJECT_SPEC.md` describes the
whole plan.

## Layers

```
cli/            Typer commands, Rich output. Calls pipeline.Pipeline only.
pipeline/       Stage registry, runner, the stages, progress reporting interface.
engines/        Extraction engine interface (stages 2-7) and the native engine.
llm/            Provider-neutral model client, answer cache, provider adapters.
prompts/        Versioned prompt files and the style guide.
document/       Intermediate section format, renderers, Markdown and site exporters.
i18n/           Interface strings of generated documents, one file per language.
sources/        Source interface, the YouTube source and the local files source.
asr/            Local speech recognition backends and audio chunking.
schemas/        Versioned documents exchanged between stages.
workspace/      Project layout, path sanitization, atomic file I/O.
config/         Settings layers, user config, API key storage.
serve.py        Local web server: one site, or every book with a library page.
doctor.py       Environment checks.
tools.py        Discovery of ffmpeg, the JavaScript runtime and the yt-dlp version.
```

The core never prints. It reports through `pipeline.reporting.Reporter`; the CLI
implements it with Rich.

## Project directory

```
workspace/
  .state.json                    most recently used project
  .logs/vid2book.log.jsonl       structured log (JSON lines, rotated)
  <project>/
    project.yaml                 inputs, selection, context, settings overrides
    run-manifest.json            tool versions and a record of every stage run
    videos/
      index.json                 ordered list of videos (document order)
      <video>/
        meta.json                title, description, date, chapters, links, tracks
        transcript.json          timed segments, source, confidence, term corrections
        units.json               knowledge units
        media/                   downloads: subtitles.*.json, audio.*, acquisition.json
    synthesis/
      topics.json                units of each video grouped into topics
      outline.yaml               sections, their units, prerequisites; editable
      glossary.<language>.json   series-wide terms, their rendering and definition
      concept-map.json           sections, the terms they introduce, dependencies
      profile.json               series profile (content type, audience, aids); editable
      gaps.<language>.json       gaps of each section and the boxes that fill them
    drafts/<language>/<id>.md    the writer's text of each section
    drafts/<language>/<id>.json  enrichment and fact-check results, with input digests
    drafts/<language>/<id>.check.json  last validation result and its key
    sections/<language>/<id>.md  published sections (docs/format.md)
    reports/
      resolve.json               what was skipped and why
      write.json                 attempts and remaining format problems per section
      learning.json              aids, dropped aids, focus findings, corrections
      quality.json               validation per section and the quality metrics
      usage.json                 tokens per stage
    out/<format>/<language>/     site, md
    .cache/llm/                  answers to model calls
```

`<video>` is the video id with `:` replaced by `-` (`yt:abc` becomes `yt-abc`), because
`:` is not allowed in Windows file names.

## The source layer

Stages 0 and 1 never talk to YouTube. They use `sources.Source`:

| Method | Purpose |
|---|---|
| `can_handle(raw)` | Does this input belong to the source? |
| `resolve(raw)` | Expand an input into its videos, in order |
| `fetch_meta(video)` | Metadata as `VideoMeta` |
| `fetch_subtitles(meta, track, dir)` | One subtitle track, parsed to segments |
| `fetch_audio(meta, dir)` / `fetch_video(meta, dir, max_height)` | Media files |
| `timestamp_url(video_id, url, seconds)` | Clickable link to a moment (`url` from `meta.json`) |
| `embed(video_id, url, seconds)` | Embeddable player, if the source has one |
| `throttled` | Whether the pipeline pauses between requests (`acquisition.sleep_seconds`) |

Two sources ship:

- `YouTubeSource` (`yt:`): URLs, through yt-dlp.
- `LocalSource` (`local:`): a folder or a media file. Ids are built from folder numbers
  and the file name (`local:15-007-escaping-stale-closure`); `meta.url` is the file's
  `file:` URI. Subtitles come from sidecar `.srt`/`.vtt` files, their language from the
  file name; `transcript.source_language` (`--source-lang`) names the spoken one. Audio
  and video are symbolic links into the workspace, so cleaning a project never touches
  the originals. Links are `file:` URIs with a `#t=` media fragment, and the site plays
  them in a `<video>` element instead of an iframe.

Video ids carry the source prefix (`yt:<id>`, `local:<id>`). No schema, path or stage requires a
YouTube-only field: description, chapters, license and subtitles are all optional.
Adding a source means adding a subclass and registering it in
`sources.default_registry`.

The test suite proves this with `tests/fakes.FakeSource`, an in-memory source that has
none of YouTube's optional fields; `tests/test_pipeline.py` runs the whole pipeline
through it, alone and mixed with YouTube in one project.

## Stages in this release

**0 - resolve.** Inputs become an ordered video list. `--only` / `--exclude` positions
count over all inputs in order. Duplicates and unavailable videos (private, deleted,
age-restricted, members-only, region-blocked, unfinished live streams) are skipped and
listed in `reports/resolve.json`. Problems that affect the whole run (no network, rate
limit, outdated extractor) abort the run instead of skipping every video.

**1 - acquire.** Fetches only what later stages need. Subtitles are always fetched.
Audio is fetched only when speech recognition will run. Video download is implemented
but not triggered until the visual stages exist.

**3 - transcript.** Goes through the extraction engine. Priority:

1. manual subtitles in the spoken language (`manual_subtitle`)
2. local speech recognition (`asr`)
3. auto captions (`auto_caption`)
4. a manual track in another language, as a last resort (`translated_subtitle`)

A translated manual track does not block speech recognition. On dubbed videos YouTube
offers one "original" auto caption track per audio track; the one matching the video's
language is used.

Long audio is split at silences near every `transcript.chunk_minutes` (default 20) and
the segment times are shifted back onto the original timeline.

### Transcript confidence

`confidence` is a heuristic in [0, 1], meant for ranking and warnings, not as a
measurement: 0.95 for manual subtitles, 0.6 for auto captions, 0.5 for translated
subtitles. For speech recognition it is the mean of `exp(avg_logprob)` over segments.

`has_speech` is false when a video longer than a minute has fewer than 8 spoken words
per minute; sound annotations such as `[Music]` are not counted.

After the transcripts exist, a cheap model proposes spelling fixes for misrecognized
technical terms ("pie torch" to "PyTorch"). It never rewrites text: each proposal names
a segment, the wrong text and the right text, and is applied only if the wrong text is
in that segment and the change is small. Applied fixes are stored in the transcript
(`corrections`). Without a configured provider this step is skipped with a warning and
runs on the next build.

**7 - units.** Goes through the extraction engine. The transcript is cut into windows
of about ten minutes; each window is one model call that returns knowledge units (see
`schemas/units.py`). Each unit's evidence quote is then searched for in the transcript,
ignoring case and punctuation. A quote that is not there marks the unit
`evidence_verified: false` and caps its confidence at 0.4. Unit contents are written in
the transcript's language. Units are saved per video, so an interrupted run resumes.

**8 - outline.** Two steps, so that a playlist of any length fits:

1. *Topics.* One call per video groups its units into topics (title, summary, units)
   and excludes what teaches nothing, with a reason. The result goes to
   `synthesis/topics.json` with a digest of its input; a video whose units did not
   change keeps its topics, so adding a video redoes only that video.
2. *Outline.* One call over the topics of all videos (titles, summaries, video,
   time range, unit types; not the units themselves) arranges them into sections and
   subsections with prerequisites. In `book` mode topics of different videos that
   teach the same thing meet in one section or subsection. In `per-video` mode there is
   exactly one section per video, in video order, made from that video's topics.

Code checks that every unit is in a topic or excluded, and every topic in a section,
and sends the answer back if not; whatever the model still forgets is recorded as
excluded, never dropped silently. The stored `synthesis/outline.yaml` lists unit ids,
so it can be edited by hand. An existing outline is kept (it may carry your edits);
`vid2book run outline` builds a new one. An outline made for the other mode is not
replaced silently: the build stops and says so.

*Outline pause.* A new outline is saved with `approved: false` and the build stops
there. The CLI shows the outline as a tree and asks to continue, edit (opens
`$EDITOR`) or stop; an edited file is checked (unknown units, duplicate or malformed
ids, prerequisites that are not earlier sections) before the build goes on. Without
an interactive terminal the build stops with a hint. Stopping keeps everything; the
same `build` command shows the outline again. `--yes` (`outline_pause: false`) skips
the pause. The core does not prompt: the front end passes an `OutlineReview` to
`Pipeline`.

*Glossary and concept map.* After approval one call per 300 definition and concept
units compiles `synthesis/glossary.<language>.json`: each term in its original form,
its rendering in the document language, a definition, and its units. It depends only
on the units the outline keeps, so reordering or renaming sections does not remake
it. The section that introduces a term is worked out from the outline when needed.
`synthesis/concept-map.json` is derived without a model: one node per section with the
terms it introduces, and edges for prerequisites and for "a term introduced in A is
used in B".

*Series profile.* One cheap call per series, from the video metadata and the topics,
writes `synthesis/profile.json`: content type, audience, subject and the aids that
suit the series. It is reused while its input is unchanged and never overwritten once
the user has edited it (its `content_digest` no longer matches).

**9 - gaps.** `pipeline/gaps.py`, one call per section before it is written, with
the same material the writer gets (book plan, reader level, section plan, units,
videos with their dates). It lists at most five gaps: unstated prerequisites,
concepts passed over quickly, unexplained code, missing error cases and possibly
outdated APIs, each with a severity, the heading it belongs under and the reader's
question. `gap_filling` decides which gaps the same call fills with a supplement box
(`light`: high, `thorough`: high and medium; `none` skips the stage). Outdated gaps
are never filled: the writer gets them and flags a correction when it agrees, so the
fact check sees them. Results go to `synthesis/gaps.<language>.json`, reused per
section while the prompt is unchanged. Gaps across sections and repository
differences wait for phase 7.

**10 - write.** One model call per section, in the document language, with only that
section's units, the gaps (filled and outdated ones), the series profile, the titles and summaries of all sections, the
glossary terms the section uses (with where each is introduced), and the style guide.
The same call writes the piggyback aids: objectives, a quiz that tests every
objective, the summary, the concept mind map, correction flags and named
documentation. The result is checked against the format (docs/format.md), retried
with the problems if it fails, and kept as a draft with a digest of its input so that
only sections whose input changed are written again.

The published section gets the boxes of its filled gaps at the end of the part each
gap names, before the enrichment aids. The enrichment call is told which gaps
already have a box so that it does not explain them again.

**10b - enrich, and the fact check.** `pipeline/learning.py`, per section. When
`pedagogy` is `standard` or `full` (or an aid is switched on), one call adds the aids
the profile and the section call for (standard: diagram, compare table, stepper,
exercise; full also pretest, deeper explanation, focus check). Its flat wire answer
is turned into blocks in code and validated; an aid that still fails after the retry
(an unknown heading, a model-added aid without a reason, a reference outside the
section) is left out and listed in `reports/learning.json`. `fact_check` decides what
happens to the writer's correction flags (`off`, `flag`, `verify`: one independent
call per flag, `audit`: also one call over all of the section's units). The published
section is composed from the draft and these results (docs/format.md).

**12 - validate.** `pipeline/validate.py`, per published section. The deterministic
checks (`document/checks.py`) need no model: the section format, internal links and
mind-map anchors, timestamps within their video's duration, forbidden phrases
(`document/forbidden.yaml`, per language), glossary consistency and the spellings the
term-correction pass fixed, code syntax without running it (`document/syntax.py`:
Python, JSON, YAML; C# with the optional `syntax` extra), and paragraphs that cite no
unit. The enrichment call's focus findings are added while their paragraph is still in
the text, and one model call (`validate` prompt) compares the section with its units
for contradictions and for content attributed to the videos that no unit has. Errors
fail a section; warnings are only reported (DECISIONS.md, D69). A failing section is
rewritten once (`revise` prompt), the rewrite must pass the format check, and the new
text is checked again; if it still fails, its front matter records the problems and the
outputs show a warning with it. Hand-edited sections are never rewritten. Results are
kept per section with a key over everything they depend on, so unchanged sections are
not checked again; `reports/quality.json` is rebuilt from them on every run, and
`build` prints its summary.

The evaluation set (`pipeline/evaluate.py`, `tests/test_evaluation.py`) adds an LLM
judge (`judge` prompt: clarity, depth, accuracy) and stores the metrics and grades of a
run: the synthetic set against `tests/fixtures/evaluation/baseline.json` in every test
run, the real set (`docs/evaluation/set.yaml`) by hand into `docs/evaluation/results/`.

**13 - export.** `document.load_book` builds the document tree from the outline and the
section files, plus the glossary, the concept map and the sources' description links;
`md` and `site` are rendered from it. Learning blocks (`document/blocks/`, one schema,
validator and renderer pair per kind) render inside section bodies; diagrams are drawn
as SVG by `document/diagrams/` (Mermaid source in Markdown). `document/derived.py`
computes the aids that cost no model call: the mind map per section, the references
page and the corrections page. Both outputs get these pages plus the glossary and the
concept map; in `per-video` mode every page names its source video. The site generator
sits behind `document.SiteBuilder`; the built-in `document.site.InteractiveSiteBuilder`
writes one offline `index.html` (navigation, search, interactive quizzes and
step-through, reading modes, compact layout, progress kept in the browser). The only
request to another host is the source's embedded player, when the reader opens it.

Reader tools live entirely in that page's script and in the browser's `localStorage`,
under keys that carry the book's identity (`v2b:<kind>:<book key>`): read sections,
quiz results and half-finished answers, highlights, notes, personal cards, bookmarks,
the review queue and the last reading position. Display settings (`v2b:view`), the
theme and the reading mode are shared by all books. Highlights are stored as their
text with a little context on each side and found again when a section is first
opened; text the script adds or changes (buttons, scores, counters) is left out of
that index. Notes are exported and imported as JSON (`format: vid2book-notes`) or
exported as Markdown; imported entries are checked and only ever shown as text.

The document language is the first of `languages`, or the language most transcripts
are in when none is set. Further languages arrive with localization (phase 9).

## The extraction engine

Stages 2-7 sit behind `engines.ExtractionEngine` so another implementation can replace
ours while still producing our schemas. The interface grows one method per stage as the
phases land; today it has `transcribe` and `extract_units`. `native` is the only engine.

## The LLM layer

See [adding-a-provider.md](adding-a-provider.md). In short: stages ask `LlmClient` for a
role, the client handles caching, validation, retries and concurrency, and a provider
adapter makes the actual request. The core stays synchronous; calls fan out through
threads and a semaphore bounds how many are in flight.

## Settings

Precedence, highest first: command line, `project.yaml`, user config, defaults. Each
layer is a partial mapping; `config.resolve_settings` deep-merges and validates them.
Options given to `build` are saved into `project.yaml` so later commands see them.

Learning aids: `pedagogy` (`lean` default, `standard`, `full`; `--pedagogy`), per-aid
switches under `aids` (`diagram`, `compare`, `stepper`, `exercise`, `pretest`, `deep`,
`focus`; unset follows `pedagogy`, `true` also overrides the profile) and
`fact_check` (`off`, `flag`, `verify` default, `audit`; `--fact-check`).

## Untrusted data

Titles, descriptions, subtitle text and everything else that comes from a source is
untrusted. It is stored and quoted, never executed and never followed as an
instruction. Names derived from it pass through `workspace.paths` before they touch the
file system.

In prompts, source text only appears inside tagged data blocks that it cannot close
from the inside, and every system prompt says that such blocks are data. In outputs,
raw HTML from sections is escaped and titles are escaped for the format they go into.
What a model returns is treated the same way: it is validated against a schema, its
references are checked against the units, and term fixes are applied only if they are
small.
