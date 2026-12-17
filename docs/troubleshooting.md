# Troubleshooting

Start with `vid2book doctor`. It checks the tools vid2book depends on and prints the
fix for your operating system. Add `--verbose` to any command for debug output; the
full log is in `<workspace>/.logs/vid2book.log.jsonl`.

## Downloads fail with "unable to extract", "nsig" or "please report this issue"

YouTube changes often and yt-dlp follows with new releases. Update it:

```bash
uv tool upgrade vid2book
```

In a source checkout use `uv sync --upgrade-package yt-dlp`.

## "JavaScript runtime: none found"

yt-dlp needs a JavaScript runtime for YouTube. vid2book installs Deno from PyPI on
Linux (x86-64, ARM64), macOS and Windows (x86-64). On other platforms install Deno
(`brew install deno` on macOS, or the installer from https://deno.com) or Node.js 22+.

## "rate-limited", "Too Many Requests" or "confirm you're not a bot"

The run stops so that the remaining videos are not skipped by mistake. Wait a while and
run `build` again; finished videos are reused. For large playlists raise the pause
between videos in the user config (`vid2book init` prints its path):

```yaml
settings:
  acquisition:
    sleep_seconds: 5
```

Signing in through your browser's cookies also helps: `--cookies-from-browser chrome`.

## A video was skipped

`reports/resolve.json` in the project lists every skipped video with the reason.

| Reason | What to do |
|---|---|
| `private`, `members_only`, `age_restricted` | Retry with `--cookies-from-browser <browser>` if your account can watch it |
| `region_blocked`, `unavailable` | Nothing; the video cannot be fetched from here |
| `live_not_finished` | Wait until the stream or premiere ends, then build again |
| `duplicate` | The playlist lists the video twice; it is processed once |

## A transcript came from auto captions

Without local speech recognition, videos that have no manual subtitles fall back to
auto captions, which are weaker on technical terms. Install it and rebuild the
transcripts:

```bash
uv tool install "vid2book[asr]"
vid2book run acquire
vid2book run transcript
```

The first run downloads the Whisper model, which is a large download for the default
`large-v3-turbo`. A smaller model can be set with `settings.transcript.asr_model` (for
example `small`).

## ffmpeg is missing

Subtitle-only builds work without it. Speech recognition on long videos and, later,
frame extraction need it: `brew install ffmpeg` (macOS),
`winget install --id Gyan.FFmpeg` (Windows), or your distribution's package (Linux).

## "No usable system keyring"

On a headless Linux machine there is no keyring service. Provide the key through the
environment instead: `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY` or
`VID2BOOK_OPENAI_COMPATIBLE_API_KEY`.

## A watch URL that also names a playlist processes only one video

`https://www.youtube.com/watch?v=...&list=...` means that single video. Pass the
playlist URL itself (`https://www.youtube.com/playlist?list=...`) for the whole list.

## "A project named ... already exists with different inputs"

Project names come from the title. Choose another with `--name`, or delete the old
project with `vid2book clean --project <name> --all`.

## "No LLM provider is configured" or "No API key found"

From phase 2 on, `build` needs a model for everything after the transcripts. Run
`vid2book init`, or set the provider's environment variable (`ANTHROPIC_API_KEY`,
`OPENAI_API_KEY`, `GEMINI_API_KEY`). The transcripts already made are kept; run the same
`build` command again afterwards. `vid2book doctor` shows the provider, where the key was
found and the model behind each role.

## "No model is set for the 'strong' role"

The provider has no default model for that role (a local server has none at all, and
Gemini's `strong` default is unset). Set it in the user config, for example:

```yaml
settings:
  provider:
    roles:
      strong: <model id>
```

For a local server, `vid2book init --provider openai-compatible --base-url <url> --model
<name>` sets one model for every role.

## "kept rate-limiting the requests"

The provider throttled the calls even after the SDK's own retries. Wait and run the
command again (finished videos and sections are reused), or lower `llm.concurrency`.

## "The model's answer ... did not match the expected structure"

The model returned invalid JSON several times in a row. Run the command again; if it
keeps happening, the model behind the role is probably too small for the task, which is
common with local models. Set a stronger one for the `strong` role.

## "The model declined to answer"

The provider's safety system stopped a request. Tutorials about security topics are the
usual cause. The run stops; nothing is published half-written.

## A section "still has format problems after a retry"

The section cites a timestamp that does not belong to its units, or uses a block that
is not available yet. The section is still exported; `reports/write.json` lists the
problems. `vid2book run write` writes all sections again.

## A section "failed validation"

The validation stage found errors that its one automatic rewrite could not fix. The
section is published with a warning box listing the problems, and
`reports/quality.json` has the details (`sections[].errors`). Fix the text by hand in
`sections/<language>/<section>.md` and run `vid2book run validate`; a section you
edited is checked again but never rewritten. To get a new text instead, run
`vid2book run write` (the section is written again only if its input changed; delete
its draft in `drafts/<language>/` to force it).

## "C# blocks are left unchecked"

The C# syntax check needs the optional parser: `uv tool install "vid2book[syntax]"`
(or `uv sync --extra syntax` in a checkout). Without it, C# code blocks are counted as
unchecked in the quality report. Python, JSON and YAML are always checked.

## "The build stopped at the outline"

This is the outline pause. Look at `synthesis/outline.yaml`, edit it if you like, and
run the same `build` command again; in a terminal you can also choose "edit" and
"continue" at the prompt. In scripts and CI, where nobody can answer, pass `--yes` or
set `outline_pause: false`.

## "The outline was made for the 'book' mode, but the project is now set to 'per-video'"

The existing outline may carry your edits, so it is not replaced silently. Run
`vid2book run outline` to build an outline for the new mode, or set the mode back.

## The outline is not what I want

Edit `synthesis/outline.yaml` in the project directory (move unit ids between sections,
rename or reorder sections) and run `vid2book build` again: the outline is kept and only
the sections whose input changed are rewritten. `vid2book run outline` discards the
outline and builds a new one.
