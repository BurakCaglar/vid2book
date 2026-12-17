# The intermediate section format

Every section of a document is stored as one file, `sections/<language>/<section id>.md`.
The writing stage produces these files and every exporter reads them, so each output
format shows the same content. The single definition of the syntax is
`src/vid2book/document/format.py`.

The format is CommonMark with tables and strikethrough, plus the additions below. Raw
HTML is not part of the format: section text is derived from untrusted video material,
so HTML in it is escaped, never passed through.

Format version: **2** (the `format` field of the front matter). Version 2 added
learning blocks; every version-1 section is a valid version-2 section.

## File layout

```markdown
---
format: 2
id: 02-state-and-effects
title: State and effects
language: en
source: 3f9c2a1b7d4e5f60
---

# State and effects

...
```

| Field | Meaning |
|---|---|
| `format` | Version of this format |
| `id` | Section id from `synthesis/outline.yaml`; also the file name |
| `title` | Section title; equals the level-1 heading |
| `language` | Language of the section |
| `source` | Digest of the input the section was written from. A section is rewritten only when its outline entry, its units, the glossary terms it uses or the prompt change |
| `composed` | Digest of the text composed from the draft and the enrichment and fact-check results |
| `revised` | Digest of the text the validation stage rewrote, when it did |
| `validation` | Only when validation failed: `status: failed` and `problems`, each with `check`, `excerpt` and, for the model's findings, a `note` in the document language. The outputs show these as a warning above the section |

A text whose digest matches neither `composed` nor `revised` was edited by hand; it is
kept on rebuilds while its draft is unchanged, checked, and never rewritten.

The body starts with one level-1 heading (the section title). Subsections are level-2
headings; level-3 headings may be used inside them.

## Timestamp reference

Ties a statement to the moment of the video it comes from (quality principle 1).

```markdown
A tensor is an array with a shape. {t}`yt:dQw4w9WgXcQ@125`
```

The reference is `<video id>@<seconds>`: the prefixed video id used everywhere in the
project and whole seconds from the start of the video. It follows the paragraph, list
or code explanation it supports. A reference must point at a knowledge unit assigned to
the section; the writing stage checks this.

| Output | Rendering |
|---|---|
| site | A small link, `▶ 2:05`; the site opens the source's embedded player at that second when the source has one |
| md | `[▶ 2:05](<link from the source>)` |

Inside code spans and code blocks, `{t}` is literal text.

## Blocks

A block starts with a line `:::<kind> <optional title>` and ends with a line `:::`.
Blocks contain ordinary Markdown, including code blocks, and are not nested by the
writing stage.

```markdown
:::pitfall Mutating state directly
Assigning to `count` changes nothing on screen. Call the setter instead.
:::
```

| Kind | Purpose | site | md | Produced since |
|---|---|---|---|---|
| `prerequisites` | What the reader should know first; directly after the title | boxed aside | block quote with a bold label | phase 2 |
| `pitfall` | A common mistake and its fix | boxed aside, red accent | block quote with a bold label | phase 2 |
| `deep-dive` | Detail a first-time reader can skip | collapsed `<details>` | block quote with a bold label | phase 2 |
| `supplement` | Explanation added by the model that is not in the video (quality principle 2): boxes that fill gaps (stage 9) and the enrichment step's deeper explanations | boxed aside, collapsed | block quote with a bold label | phase 5 |
| `questions` | Superseded by the `quiz` learning block; kept so old sections still parse | boxed aside | block quote with a bold label | never |

The labels ("Common mistake", "Deep dive", ...) are interface strings and come from
`src/vid2book/i18n/<language>.yaml`, with English as the fallback.

A kind that the parser knows but the writing stage does not produce yet is rejected by
the writing stage's check, so it cannot appear before its phase.

## Code

Fenced code blocks with a language tag. The site highlights them with Pygments at
build time (no script runs in the browser); the Markdown export keeps them as they are.

A snippet may be named after the language: ```` ```csharp title=Program.cs ```` (quote
a name with spaces: `title="Order service.cs"`). Adjacent named snippets, with nothing
between them, are shown as tabs on the site; unnamed snippets are never grouped.

### Screenshots

`![description](frame:<video id>@<seconds>)` shows a frame of a source video: use it
where the screen carries what words cannot (a DevTools panel, a report, a design tool,
a rendered result). The export stage cuts the frame with ffmpeg (whole seconds, at most
1280 px wide), keeps it in `videos/<video>/frames/` and copies it next to each output
(`frames/`); the description becomes the alt text and the caption, followed by a link
to the moment. A screenshot counts as a citation of that moment. Frames are made from
local videos directly and from YouTube videos only once the visual stage has
downloaded them; until then the description and the link are shown. Any other image
(a web address, a file) is refused by the section check, so outputs never load
anything from the network.

Constructs reserved for later phases, defined here so the syntax is decided once:

| Construct | Syntax | Phase |
|---|---|---|
| Step-by-step code (diff against the previous state) | a fenced block with the info string `diff <language>` | 7 |

Diagrams are `{diagram}` learning blocks (below), not Mermaid source (DECISIONS.md, D42).

## Learning blocks

Aids that teach beyond prose: objectives, questions, exercises, tables, diagrams,
step-through processes, summaries and corrections (DECISIONS.md, D41). A learning block
is a fenced block whose info string is the kind in braces and whose body is YAML:

````markdown
```{quiz}
questions:
  - type: mcq
    prompt: Which call updates `count`?
    options:
      - {text: "setCount(1)", correct: true, why: "The setter schedules a render."}
      - {text: "count = 1", why: "Assignment changes nothing on screen."}
```
````

If the YAML holds a code fence (a solution with code), open and close the block with
four backticks so the inner fence does not close it, as in Markdown.

YAML is read without type guessing: every value is text (`no`, `1.10` and dates stay as
written) and the schema converts the few booleans and numbers. Text fields are inline
Markdown and may cite the video with `{t}` references; fields marked *Markdown* may hold
paragraphs and code. Each kind has a Pydantic schema and a validator in
`src/vid2book/document/blocks/`; unknown fields are errors. A block that fails is shown
as a visible warning with its raw text and reported by the writing stage's check.

Fields every kind accepts:

| Field | Meaning |
|---|---|
| `title` | Optional title shown after the label |
| `origin` | `source` (default: the content comes from the video) or `model` (added by the model; shown as a supplement) |
| `because` | Required when `origin: model`: the gap, unstated prerequisite or correction the block answers (quality principle 9) |
| `refs` | Timestamp references (`<video id>@<seconds>`) the block rests on |

| Kind | Fields | site | md |
|---|---|---|---|
| `objectives` | `items` | list | block quote with a list |
| `summary` | `points` (1-6); the section's cheat-sheet entry, at the end of the section | list | block quote with a list |
| `quiz` | optional `pretest: true` (a "do I know this already?" check after the objectives; does not count for coverage), `questions`, each with `type`, `prompt`, optional `explanation`, `refs`, `objective` (1-based number of the objective it tests), and by type: `mcq` `options` (`text`, `correct`, `why`); `code` `code`, `language`, `options`; `ordering` `items` (in the correct order); `matching` `pairs` (`left`, `right`); `cloze` `text` with gaps `[[answer]]` or `[[answer\|alternative]]`; `open` `answer` (*Markdown*: a self-check question answered in the reader's own words) | interactive, answers behind a control | numbered questions; answers after the section body |
| `exercise` | `level` (`easy`, `medium`, `hard`), `task` (*Markdown*), `hints`, `solution` (*Markdown*) | task, hints and solution collapsed | task and hints; solution after the section body |
| `compare` | `columns` (the first names what each row compares), `rows` | table | GFM table |
| `diagram` | `type` (`flow`, `state`, `sequence`, `timeline`, `tree`, `architecture`), `direction` (`down`, `right`), `nodes` (`id`, `label`, `detail`, `shape` `box`/`round`/`diamond`, `parent` for trees, `group` for architecture), `edges` (`from`, `to`, `label`, `reply` for sequence replies), `groups` (architecture layers in order: `id`, `label`; at most 6), `caption`; at most 12 nodes | SVG drawn at build time | Mermaid source |
| `stepper` | `steps` (`title`, `body` *Markdown*, `code`, `language`, `focus` node ids, `refs`), optional `diagram` (the diagram fields above) | one step at a time, highlighting the focused nodes | numbered steps |
| `correction` | `type` (`error`, `outdated`, `caution`, `conflict`), `claim` (what the video says), `correct` (*Markdown*), `explanation`, `confidence` (`high`, `medium`, `low`), `verified`, `as_of`; `refs` required (two for `conflict`); always `origin: model` | highlighted box; also on the Corrections page | block quote; also `corrections.md` |
| `docs` | `items` (`name`, `url`: an http(s) link or empty, `note`); `refs` required: where the speaker names the documents | not shown in place: listed on the references page, links marked "not verified" | listed in `references.md` |
| `mindmap` | `nodes` (`id`, `label`, `note` plain text, `parent` (empty for the one root), `anchor`: the id of the `##`/`###` heading that explains the concept); at most 30 nodes. The concepts of the subject, not the section's headings | drawn as the section's mind map at the end of the section (not where it stands); a node opens its note and a link to `anchor` | nested list after the section body |

Rules beyond the schemas: an `mcq`/`code` question has a correct option; `ordering`
items and `matching` sides are unique; a `cloze` text has a gap; `compare` rows are as
wide as the columns; diagram node ids are simple names, unique, and edges join existing
nodes; trees have one root and no cycles; every node of an architecture diagram sits in
one of its `groups`; a stepper's `focus` names nodes of its
diagram.

Labels come from `i18n/<language>.yaml`, like the prose blocks. The writing stage may
produce `objectives`, `summary`, `quiz`, `mindmap`, `correction` (always
`verified: false`: a flag for the fact check) and `docs` (`format.WRITER_LEARNING`).
The other kinds come from the enrichment step (below).

## Drafts, enrichment and fact check

The writing stage keeps its own text as a draft in `drafts/<language>/<section>.md`.
The published section in `sections/<language>/` is composed from the draft
(`pipeline/learning.py`, `document/compose.py`):

- The corrections the writer flagged are handled as `fact_check` says: `off` removes
  them, `flag` keeps them marked not verified, `verify` keeps only those an independent
  call confirms (rewritten by that call, `verified: true`), `audit` also adds the
  corrections one call per section finds in all of its units.
- When `pedagogy` (or an aid switch) turns it on, the enrichment call's aids are
  inserted at the end of the part under the heading they name, above the section-end
  blocks (`quiz`, `summary`, `mindmap`, `docs`); a pretest goes after the objectives.
  Deeper explanations become `:::supplement` blocks. Focus findings go only to
  `reports/learning.json`.
- What the enrichment and fact-check calls returned is kept with the digest of their
  input in `drafts/<language>/<section>.json`, so an unchanged section costs no call.
  The section file records the digest of the composed text (`composed`) and is only
  rewritten when that changes, so hand edits survive an unchanged rebuild.

## Derived pages

Built from the document without a model call (`document/derived.py`): a mind map at
the end of each section — from the section's `mindmap` block when it has one, otherwise
derived (section → `##` and `###` headings → the glossary terms it
introduces, under the heading where they first appear; each node carries a short note:
the first sentences of its subsection, the term's definition or the section summary)), a references page (the videos,
the http(s) links of their descriptions and their repositories) and a corrections page
(every valid `correction` block, only when there is one).

## What the writing stage checks

After a section is written (`document.format.check_section`):

- every timestamp reference is well formed and belongs to a unit of the section;
- a section that has units cites at least one of them;
- only the block kinds available in this release are used, and every block is closed;
- every learning block passes its schema and validator;
- every objective of the first `objectives` block is tested by at least one quiz
  question (`objective`), and no question names an objective that does not exist.

A section that fails is sent back to the model once per `llm.schema_retries` with the
list of problems. If it still fails it is kept, and the problems are recorded in
`reports/write.json` and shown as a warning.

## What the validation stage checks

After composing, every published section goes through stage 12 (docs/architecture.md):
the checks above again (with every block kind allowed), internal links (`#anchor`,
`<section>.md`) and mind-map anchors, timestamps within the video, forbidden phrases,
glossary consistency, code syntax, paragraphs without a timestamp reference, the focus
findings and a model check against the units. A section that still fails after one
rewrite carries `validation` in its front matter.
