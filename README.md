# vid2book

Turn programming videos into an interactive book you can learn from.

Give vid2book a YouTube video, a playlist or a folder of local videos. You get one
structured document: explanations organized by concept rather than by video, with
diagrams, quizzes and summaries, and links back to the exact second of the video. It
works offline and can be in a different language than the videos.

![A section of a generated book: objectives, text with timestamp links, and a diagram](docs/images/section.png)

> **Status: early (pre-alpha).** See [Current limits](#current-limits) before you rely
> on it.

## Two ways to use it

| | With a coding assistant | With an API key |
|---|---|---|
| Who writes the book | Claude Code, OpenAI Codex or a similar tool, in this folder | vid2book calls the model itself |
| What you need | The assistant you already use | A key for Anthropic, OpenAI or Gemini, or a local OpenAI-compatible server |
| How it runs | You talk to it, review and ask for changes | One command, with a pause to review the outline |
| State | Tried end to end | Tested with stand-in models only, not yet with a real key |

Both produce the same kind of book.

## Install

You need [Git](https://git-scm.com/), [uv](https://docs.astral.sh/uv/) (it installs
Python if needed) and, for videos without subtitles and for screenshots,
[ffmpeg](https://ffmpeg.org/).

```bash
git clone https://github.com/BurakCaglar/vid2book.git
cd vid2book
uv sync --extra asr --extra syntax
uv run vid2book doctor
```

`doctor` checks your setup and says what is missing. Without an API key it reports that
no provider is configured; that is fine for the first way. The `asr` extra adds local
speech recognition and `syntax` adds a syntax check for C# code; both are optional.

## Way 1: with a coding assistant

Open the `vid2book` folder in your assistant and tell it what you want:

> Read docs/writing-with-an-assistant.md and make a book from
> https://www.youtube.com/playlist?list=... in English, for an intermediate developer.
> Show me the outline before you write the sections.

It fetches the transcripts, proposes an outline, writes and checks the sections, and
builds the site. Then keep going in the same way:

> Section 3 is too dense. Rewrite it more simply and add a diagram.

> Add an exercise to the section on caching, then export again.

The assistant must be able to read files and run commands on your computer; a plain
chat window is not enough. The steps and rules it follows are in
[docs/writing-with-an-assistant.md](docs/writing-with-an-assistant.md).

## Way 2: with an API key

```bash
uv run vid2book init
uv run vid2book build "https://www.youtube.com/playlist?list=..." --lang en
uv run vid2book serve
```

`init` asks for the provider and the key and stores the key in your system keyring. You
can set `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` or `GEMINI_API_KEY` instead. `build` shows
the outline and waits for your approval before it writes the sections.

**This costs money**, and there is no cost estimate yet. Start with one short video.
Token use is recorded in `workspace/<project>/reports/usage.json`. Running the same
command again reuses finished work.

For a local server such as Ollama:

```bash
uv run vid2book init --provider openai-compatible --base-url http://localhost:11434/v1 --model <model>
```

## Examples

```bash
# Part of a playlist, with a hint about the topic
uv run vid2book build "<playlist url>" --only 1-5,8 --context "Form handling in React"

# A folder of local videos spoken in English, written in Turkish
uv run vid2book build ~/Courses/my-course --source-lang en --lang tr

# Short and senior, with more learning aids
uv run vid2book build "<url>" --level advanced --depth concise --pedagogy full

# Every book you have made, on one page
uv run vid2book serve --all
```

| Option of `build` | Meaning |
|---|---|
| `--lang en` | Language of the book (default: the video's language) |
| `--name my-book` | Project name (default: from the title) |
| `--only 1-5,8`, `--exclude 3` | Pick or leave out playlist positions |
| `--context "..."` | Topic hint |
| `--level` | `beginner`, `intermediate` or `advanced` |
| `--depth` | `concise`, `standard` or `deep` |
| `--pedagogy` | `lean`, `standard` or `full`: how many learning aids |
| `--mode per-video` | One page per video instead of one book by concept |
| `--format site,md` | Output formats (default: both) |
| `--source-lang en` | Language spoken in local videos |
| `--cookies-from-browser chrome` | Use your browser's cookies for restricted videos |
| `--yes` | Do not pause at the outline |

`uv run vid2book --help` lists every command.

### Local videos

Subfolders become groups, in natural order. Subtitles (`.srt` or `.vtt`) next to a video
or in a `subs/`, `subtitles/` or `captions/` folder are used as its transcript; videos
without them go through speech recognition on your computer. Your files are read in
place, never copied, moved or deleted. Open the book with `vid2book serve` so the player
can stream them and show subtitles.

## Where things are

Everything you make is in `workspace/<project>/`, which Git ignores:

| Path | Content |
|---|---|
| `synthesis/outline.yaml` | The structure of the book; you can edit it |
| `sections/<language>/` | The sections, as Markdown; you can edit them |
| `out/site/<language>/index.html` | The interactive site |
| `out/md/<language>/` | The Markdown version |

After editing a section, run `uv run vid2book export`.

## Current limits

- The built-in pipeline (way 2) has not been run with a real API key yet. Reports are
  welcome.
- One language per build. The interface of the book is available in English and Turkish;
  other languages fall back to English.
- vid2book works from speech. It does not read code or slides off the screen.
- No PDF export and no cost estimate yet. The commands `estimate`, `resume`, `regen` and
  `add-lang` only say that they are planned.
- YouTube sometimes refuses requests ("HTTP 429"). Wait and run the command again, or
  see [troubleshooting](docs/troubleshooting.md).
- Generated text can be wrong. The timestamp links are there so you can check it.

## Privacy and copyright

- There is no telemetry. Transcripts go only to the model provider or the assistant you
  choose.
- API keys are read from an environment variable or the system keyring, and never
  written to project files, logs or output.
- Books are meant for personal use. Before you publish one made from someone else's
  videos, check that you have permission.

## Development

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run mypy
```

[CLAUDE.md](CLAUDE.md) holds the development rules, for people and assistants alike.
More: [architecture](docs/architecture.md), [section format](docs/format.md),
[adding a provider](docs/adding-a-provider.md), [decisions](DECISIONS.md),
[changelog](CHANGELOG.md), [specification](PROJECT_SPEC.md) (in Turkish).

## License

[MIT](LICENSE)
