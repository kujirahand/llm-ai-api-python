# llm-ai-api

[![PyPI](https://img.shields.io/pypi/v/llm-ai-api)](https://pypi.org/project/llm-ai-api/)

**Every LLM, one way to call it.**
A thin HTTP wrapper that calls the OpenAI, OpenRouter, Claude (Anthropic), and Google APIs — and local LLMs served by Ollama, LM Studio, and Strata — through the same `ask()` / `chat()` interface. It does not use the official SDKs; the only dependency is `httpx`.

[日本語版 (Japanese)](https://github.com/kujirahand/llm-ai-api-python/blob/main/README-ja.md) | [Tutorial](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/tutorial.md) | [All documents](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/README.md)

<p align="center">
  <img src="https://raw.githubusercontent.com/kujirahand/llm-ai-api-python/main/docs/images/how-it-works.png" width="720" alt="How it works: from your Python code, through llm-ai-api, to OpenAI / OpenRouter / Claude / Google / local LLMs">
</p>

## Features

- **Switch with just the model name**: OpenAI, Claude, Gemini, OpenRouter, and local LLMs — all called the same way
- **Model quirks handled**: Parameters a model would reject are left out automatically. No workaround code needed
- **Caching and logging built in**: A cache that keeps you from paying twice for the same question, plus request and response logging
- **Minimal dependencies**: No official SDKs. httpx is the only dependency, so installs stay light

## Installation

Requires Python 3.10 or later.

```sh
pip install llm-ai-api
```

## Quick start

```python
from llm_ai_api import llm

luna = llm("openai:gpt-6-luna")
print(luna.ask("Come up with a cute name for a dog"))
```

Set the API key via an environment variable (`OPENAI_API_KEY` for OpenAI). The model is always `"<provider>:<model>"`. See [Specifying a model](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/models.md) for examples and environment variables for each provider, and [Getting an API key](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/api-keys.md) for how to get a key.

An OpenAI-compatible or Anthropic-compatible service that is not built in can be added with `register_provider()` ([Adding a provider](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/providers.md)).

For step-by-step setup, see the [Tutorial](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/tutorial.md).

## Usage

### Main methods

| Method | Method (async) | Description |
|---|---|---|
| `ask(prompt)` | `aask(prompt)` | Get a text response from the LLM |
| `ask_stream(prompt)` | `aask_stream(prompt)` | Get the LLM response as a stream |
| `chat(messages)` | `achat(messages)` | Give the LLM a conversation and get a response |
| `chat_stream(messages)` | `achat_stream(messages)` | Give the LLM a conversation and get the response as a stream |
| `embed(text)` | `aembed(text)` | Convert text into embedding vectors |
| `transcribe(audio)` | `atranscribe(audio)` | Transcribe audio to text (OpenAI only) |
| `models()` | `amodels()` | List available model IDs |

For the full list of methods, see the [API Reference](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/api.md).

### Streaming and chat

```python
from llm_ai_api import llm

luna = llm("openai:gpt-6-luna")

# Streaming
for piece in luna.ask_stream("Write a short story"):
    print(piece, end="", flush=True)

# Pass a chat history
result = luna.chat([{"role": "user", "content": "Hello"}])
print(result.text)
```

For a chat with history, see [`examples/chat_history.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/chat_history.py).

- `ask()` and `ask_stream()` also accept a non-empty list of message dictionaries instead of a prompt string. The async `aask()` and `aask_stream()` accept the same inputs. The caller owns the history; a `system=` argument is prepended just as in `chat()`. The stream iterator also has a `request_id`
- Once a stream has been read to the end, `stream.result` is a `ChatResult` for the whole response (`text`, `usage`, `stop_reason`, `raw["events"]`, ...). It is `None` before that, after an error, and after an early `close()`
- The old name `stream()` (`astream()` in async code) is deprecated. It remains as an alias of `ask_stream()` (`aask_stream()` in async code)
- A stream closes its connection by itself when it is read to the end or dropped (for async streams, only while the event loop that created the stream is still running). To stop early, call `close()` (`await stream.aclose()` in async code) to release the connection right away

### Tool calls and thinking

Pass `tools=` to `chat()` / `achat()` to use tools in the same format with every provider. The calls are in `ChatResult.tool_calls` and the reasoning text is in `ChatResult.thinking`. Running the tools and looping is up to the caller. See [Tool calls and thinking](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/tools.md) for examples.

### How parameters are handled

- Parameters you do not pass are never sent (newer models reject even default values such as `temperature`)
- Parameters the official docs say a model rejects are omitted even when you pass them, including through `extra` (for example `temperature`, `top_p`, and `top_k` on Claude API version `2026-10-21`, and `temperature` on some OpenAI models such as `gpt-6-astra`). Models and parameters that are not in that list, and OpenRouter, Google, Grok, and Muse, are sent as given
- To send a dropped key unchanged, use the raw layer `luna.client.request(path, body)` (it does not rewrite the body). Anything else can go through `extra={...}`

### Timeouts and retries

```python
m = llm("openai:gpt-6-luna", timeout=60, max_retries=2)
text = m.ask("A short question", timeout=30)  # change it for this call only
```

- The default timeout is 600 seconds. It applies per operation and is not a total deadline
- To avoid double billing, only connection-stage failures and HTTP 408 / 409 / 429 / 5xx are retried (2 times by default; insufficient credits are excluded)

See the [configuration reference](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/config.md) for details.

### Call results and events

`ChatResult` from `chat()` / `achat()` carries `request_id`, `latency` (seconds), and `retries` in addition to the response body (`raw`). `ask()` still returns only the text. Retries and failures are not written to the I/O log. Observe them with `add_event_listener`.

```python
luna.add_event_listener("retry", lambda event, payload: print(event, payload.get("request_id")))
result = luna.chat([{"role": "user", "content": "hi"}])
print(result.request_id, result.retries, result.latency)
```

The event list, payload keys, and where to read `request_id` (`ChatResult`, `ChatChunk`, stream iterators, exceptions, and `request()`) are in the [events reference](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/events.md).

### Async

The same `llm()` works with asyncio: add an `a` to the method name (`aask()`, `achat()`, `aask_stream()`, `achat_stream()`).

```python
import asyncio
from llm_ai_api import llm

async def main():
    async with llm("openai:gpt-6-luna") as m:
        print(await m.aask("Come up with a cute name for a dog"))

        async for piece in m.aask_stream("Write a short story"):  # no await here
            print(piece, end="", flush=True)

        # One LLM can be shared by concurrent calls
        answers = await asyncio.gather(m.aask("One dog name"), m.aask("One cat name"))
        print(answers)

asyncio.run(main())
```

- `aask_stream()` / `achat_stream()` start the request at the first iteration, so connection and HTTP errors are raised there (when `async for` starts), not when the method is called (the sync `ask_stream()` / `chat_stream()` raise on the call). To stop early, call `await stream.aclose()`
- Close it with `async with` (or `await m.aclose()`). A closed `LLM` cannot be reused
- Do not carry one across event loops: create a new `llm()` for each `asyncio.run()`
- Do not call the sync `ask()` / `chat()` / `ask_stream()` / `chat_stream()` from async code (for example, a FastAPI handler running in the event loop): they block the whole loop until the request finishes. Use `aask()` / `achat()` / `aask_stream()` / `achat_stream()` instead
- `close()` closes only the sync client, not the async one. If you used the async API, call `await m.aclose()` (or use `async with`), which closes both

The cache and the log work the same way as in the sync API. Only the common interface (`llm()`) is async; there are no async provider clients or raw layer (`request()`).

For reusing and closing the client, see ["Reuse and cleanup" in the tutorial](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/tutorial.md#9-reuse-and-cleanup).

## Caching and logging

Both are off by default.

```python
from llm_ai_api import set_cache, set_log

set_cache("cache.db")     # return the stored response for a repeated request (SQLite, encrypted)
set_log("llm_log.jsonl")  # append each input and output as one line (JSON Lines, plain text)
```

- They apply to each `llm()` created afterwards. To change them per instance, pass `cache=` / `log=` (`False` turns it off)
- The log contains your prompts and the answers in plain text, so protect it (the API key is never recorded)

See [Response cache](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/io_cache.md) and [I/O log](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/io_logs.md) for details. For provider-side caching, see [Prompt caching](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/cache.md).

## Connection settings

The number of concurrent connections, a proxy, and TLS can be set process-wide with `set_connection()`, or per instance with `connection=`. See ["Connection settings" in the configuration reference](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/config.md#connection-settings) for details.

## Error messages

Error messages are available in English and Japanese. The language is chosen from `LLM_AI_API_LANG`, then `LANGUAGE` / `LC_ALL` / `LC_MESSAGES` / `LANG`, and falls back to English. You can also set it explicitly:

```python
from llm_ai_api import llm, set_language

set_language("ja")                       # for the whole process
m = llm("openai:gpt-6-luna", lang="en")  # or per model
```

`set_language()` is process-global: it changes the language of error messages for the whole process, including other threads and instances created earlier when they raise (unlike `set_cache()` / `set_log()`, which are resolved when an instance is created). For a per-instance language, use the `lang=` option.

Every exception has a language-independent `code` (e.g. `"missing_api_key"`) you can check instead of the message. Messages returned by the API itself are never translated.

## Examples

See [`examples/`](https://github.com/kujirahand/llm-ai-api-python/tree/main/examples). Most scripts take a `provider:model` argument (or the `LLM_MODEL` env var). The `local-llm-*.py` scripts take a model name only (or `LMSTUDIO_MODEL` / `OLLAMA_MODEL` / `STRATA_MODEL`) and expect the matching local server to be running.

| Script | What it shows |
|---|---|
| [`hello.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/hello.py) | Ask for a greeting |
| [`hello_stream.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/hello_stream.py) | Print the reply as it streams |
| [`hello_async.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/hello_async.py) | `aask()` and `aask_stream()` with `asyncio.run` and `async with` |
| [`ask.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/ask.py) | Try `ask()` and `ask_stream()` with any model you pass as an argument |
| [`chat_history.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/chat_history.py) | Reply based on a chat history |
| [`ocr_test.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/ocr_test.py) | Read the text in an image |
| [`image_desc.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/image_desc.py) | Describe an image |
| [`models_test.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/models_test.py) | Two models (GPT-6 Luna and Claude Haiku) discuss the breakfast menu, using the `models` constants (needs both API keys) |
| [`cache_demo.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/cache_demo.py) | Ask the same question twice and see the second answer come from the cache |
| [`embeddings.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/embeddings.py) | Find the text closest in meaning with `embed()` (pass an embedding model; [docs/embeddings.md](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/embeddings.md)) |
| [`local-llm-lmstudio.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/local-llm-lmstudio.py) | Try `ask()` / `chat()` / `ask_stream()` against a local LM Studio server ([docs/local_llm-lmstudio.md](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/local_llm-lmstudio.md)) |
| [`local-llm-ollama.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/local-llm-ollama.py) | Try `ask()` / `chat()` / `ask_stream()` against a local Ollama server ([docs/local_llm-ollama.md](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/local_llm-ollama.md)) |
| [`local-llm-strata.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/local-llm-strata.py) | Try `ask()` / `chat()` / `ask_stream()` against a local Strata server ([docs/local_llm-strata.md](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/local_llm-strata.md)) |
| [`register_provider.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/register_provider.py) | Register your own server with `register_provider()` and try `ask()` / `ask_stream()` ([docs/providers.md](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/providers.md)) |

`ask(prompt, images=[...])` builds each provider's image format from file paths, bytes, or http(s) URLs ([docs/multimodal.md](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/multimodal.md)). Native `content` dicts passed to `chat()` are not converted between providers.

## Used by

Applications built with `llm-ai-api`.

- [ai-editor-python](https://github.com/kujirahand/ai-editor-python): a minimal text editor with AI rewriting, built with pywebview

## Documents

- [Tutorial](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/tutorial.md): step-by-step setup
- [API Reference](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/api.md): the full list of methods
- [Configuration reference](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/config.md): all settings and production recommendations
- [Security notes](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/security.md): what to watch for to use the library safely
- [All documents](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/README.md): links to every document

## License

MIT
