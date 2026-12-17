# vid2book

Turn videos into an interactive book you can learn from.

Give it a YouTube video, a playlist or a folder of videos on your computer. You get one
structured book, organized by concept, with diagrams, quizzes and links back to the
exact second of the video.

![A section of a book on LLM tool calling, with objectives, timestamp links and a sequence diagram](docs/images/section.png)

*Made from [How LLM Tool Calling Works](https://www.youtube.com/watch?v=QiRdYCNXAxk) by
Tommy Eberle ([CC BY](https://creativecommons.org/licenses/by/3.0/)), adapted into a book
with vid2book.*

## Install

You need [Git](https://git-scm.com/), [uv](https://docs.astral.sh/uv/) and
[ffmpeg](https://ffmpeg.org/) (for videos without subtitles).

```bash
git clone https://github.com/BurakCaglar/vid2book.git
cd vid2book
uv sync --extra asr --extra syntax
```

## Make a book with Claude Code, Codex or a similar tool

No API key needed. Open the `vid2book` folder in the tool and tell it what to use:

```text
Follow docs/writing-with-an-assistant.md and make a book from this playlist:
https://www.youtube.com/playlist?list=...
```

```text
Follow docs/writing-with-an-assistant.md and make a book from the videos in
~/Courses/my-course. Write it for a beginner.
```

Then ask for changes in your own words, such as "section 3 is too dense, make it simpler
and add a diagram". The tool must be able to read files and run commands; a plain chat
window is not enough.

## Or with your own API key

Works with Anthropic, OpenAI, Gemini or a local OpenAI-compatible server. You pay your
provider for what it uses, so start with one short video.

```bash
uv run vid2book init                              # choose a provider, enter your key
uv run vid2book build "<video or playlist link>"  # or the path of a folder
```

This way has not been tried with a real key yet; the first one has been used end to end.

## Read it

```bash
uv run vid2book serve        # the latest book
uv run vid2book serve --all  # all your books
```

Books are saved in `workspace/`. There is also a Markdown version in
`workspace/<project>/out/md/`.

## Good to know

- The book is in the language of the videos. For another one, tell the assistant or add
  `--lang en`.
- It works best with videos that explain things in words, and is tuned for software
  topics. It does not read code or slides off the screen.
- Generated text can be wrong; use the timestamp links to check it.
- Transcripts go only to the tool or provider you choose. Your own videos are never
  copied or changed.
- Books are for personal use. Ask for permission before you publish one made from
  someone else's videos.
- Something not working? Run `uv run vid2book doctor` or see
  [troubleshooting](docs/troubleshooting.md).

## Development

See [CLAUDE.md](CLAUDE.md) for the rules and commands, and the
[architecture](docs/architecture.md). Licensed under [MIT](LICENSE).
