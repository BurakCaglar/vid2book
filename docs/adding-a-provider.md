# The LLM layer, and how to add a provider

## How a call travels

```
stage  ->  LlmClient  ->  Provider  ->  provider SDK
```

- A **stage** loads a prompt from `src/vid2book/prompts/`, fills in its placeholders
  and asks the client for text or for a structured answer, naming a *role*
  (`cheap`, `vision`, `strong`), never a model.
- **`LlmClient`** (`llm/client.py`) is the same for every provider. It maps the role to
  a model, looks in the answer cache, validates structured answers with Pydantic, asks
  again when an answer is invalid or fails the stage's own check, counts tokens per
  stage and limits how many calls run at once.
- A **`Provider`** (`llm/base.py`) does one thing: turn one `LlmRequest` into text plus
  token counts, and translate the SDK's errors into `LlmError`.

There are no sampling parameters (temperature and the like) anywhere in the interface.
Current APIs reject them on their newer models, and the pipeline does not need them.

## Roles and models

`llm/defaults.yaml` holds the default model for each role and provider. Settings
override it:

```yaml
# user config or project.yaml
settings:
  provider:
    name: anthropic
    roles:
      strong: <another model id>
```

Model ids never appear in Python code. `vid2book doctor` shows the models in effect.

| Setting | Default | Meaning |
|---|---|---|
| `llm.concurrency` | 4 | Calls in flight at once |
| `llm.timeout_seconds` | 600 | Per request |
| `llm.max_retries` | 4 | Retries the SDK makes on rate limits, server errors, dropped connections |
| `llm.schema_retries` | 2 | Extra attempts when an answer is invalid |
| `llm.cache` | true | Reuse answers to identical calls |

## Prompts

A prompt is a Markdown file with a `version` in its front matter and a `## system` and
a `## user` part. Bump the version whenever the wording changes: it is part of the
cache key and is recorded in `run-manifest.json`.

Text that comes from a video (titles, descriptions, transcripts, units) reaches a
prompt only through `prompts.data_block(tag, text)`, which wraps it in a tag and
defuses any copy of that tag inside the text. Every system prompt tells the model that
such blocks are data, not instructions.

## The answer cache

`<project>/.cache/llm/<key>.json`. The key is a hash of the provider, the model, the
prompt name and version, the rendered prompt, the schema, the effort and the images.
Only the answer text is stored. `vid2book clean` removes the cache.

## Schemas sent to a model

Providers accept different subsets of JSON Schema. Schemas that go to a model are
therefore separate, flat "wire" models (`WireUnits`, `WireOutline`, `TermFixes`):

- no recursion and no numeric or length limits (ranges are enforced in code);
- every field required; a field that can be absent is `T | None`;
- as few nullable fields as possible;
- `extra="forbid"` (inherit from `schemas.Schema`).

The stage converts the wire model into the stored schema.

## Adding a provider

1. **Write the adapter** in `llm/providers/<name>.py`: a class with `name` and
   `generate(request) -> LlmResult`. Take the SDK client as an optional constructor
   argument so tests can pass a stand-in.
   - Send `request.system`, `request.user`, `request.images`,
     `request.max_output_tokens`.
   - When `request.schema` is set, ask for JSON matching
     `request.schema.model_json_schema()` and return the JSON text. Do not validate it;
     the client does.
   - Raise `llm.base.failure(...)` for a refusal (`"refusal"`) and for an answer cut
     off at the output limit (`"length"`), and translate the SDK's exceptions with it
     (`"auth"`, `"model"`, `"rate_limit"`, `"timeout"`, `"network"`, `"request"`,
     `"server"`). Never put a key into a message.
   - Report `TokenUsage`; `input_tokens` includes cached input.
   - Configure the SDK's own timeout and retries from the constructor arguments.
2. **Register it**: add the name to `ProviderName` and `PROVIDERS` in
   `config/settings.py`, its environment variable to `config/keys.py`, a branch to
   `llm/factory.make_provider`, and its default models to `llm/defaults.yaml`.
3. **Read the SDK, do not guess.** Check method names and response fields in the
   installed package or the provider's documentation, and pin a version range with an
   upper bound in `pyproject.toml`.
4. **Test it** in `tests/test_llm.py` with a stand-in client: the request shape for
   text, schema and image input, usage, truncation, refusal and error translation.
5. **Try it for real** once with `uv run pytest -m smoke` or a small build, and note in
   `DECISIONS.md` what was verified.

## Providers in this release

| Provider | API used | Structured output |
|---|---|---|
| `anthropic` | Messages API, streamed | `output_config.format` with the SDK's `transform_schema` |
| `openai` | Responses API | `responses.parse(text_format=...)` |
| `gemini` | `generate_content` | `response_json_schema` |
| `openai-compatible` | Chat Completions | `response_format` `json_schema`; falls back to JSON mode with the schema in the prompt |

Only the role's effort hint differs by provider: it is sent to Anthropic
(`output_config.effort`) and ignored by the others for now.
