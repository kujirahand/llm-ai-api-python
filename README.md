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

Set the API key via an environment variable. The model is always `"<provider>:<model>"`.

| Provider | Example | API key environment variable |
|---|---|---|
| `openai` | `openai:gpt-6-luna` | `OPENAI_API_KEY` |
| `openrouter` | `openrouter:anthropic/claude-sonnet-5.5` | `OPENROUTER_API_KEY` |
| `grok` | `grok:grok-4.7` | `XAI_API_KEY` |
| `anthropic` (alias `claude`) | `claude:claude-sonnet-5-5` | `ANTHROPIC_API_KEY` |
| `google` | `google:gemini-3.8-flash` | `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) |
| `muse` | `muse:muse-wonder-1.0` | `MODEL_API_KEY` |
| `lmstudio` | `lmstudio:<model>` | `LMSTUDIO_API_KEY` (only when authentication is on) |
| `ollama` | `ollama:<model>` | `OLLAMA_API_KEY` (only when authentication is on) |
| `strata` | `strata:<model>` | `STRATA_API_KEY` (only when authentication is on) |

- How to get each provider's key is summarized in [Getting an API key](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/api-keys.md)
- Local LLMs are reached at `http://localhost:1234/v1` (LM Studio), `http://localhost:11434/v1` (Ollama), and `http://127.0.0.1:47831/v1` (Strata). For settings and LAN access, see [LM Studio](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/local_llm-lmstudio.md), [Ollama](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/local_llm-ollama.md), and [Strata](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/local_llm-strata.md)
- Google Gemini is called through Google's OpenAI-compatible endpoint
- Common models are also available as constants (they are just `"provider:model"` strings). Any other model works as a plain string

```python
from llm_ai_api import llm, models

m = llm(models.ANTHROPIC_CLAUDE_OPUS_5_5)
```

An OpenAI-compatible or Anthropic-compatible service that is not built in can be called the same way after one declaration with `register_provider()` (async works too). Registration affects the whole process, so call it at startup. See [Adding a provider](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/providers.md).

```python
from llm_ai_api import llm, register_provider

register_provider("deepseek", base_url="https://api.deepseek.com/v1", api_key_env="DEEPSEEK_API_KEY")
print(llm("deepseek:deepseek-chat").ask("Hello"))
```

For step-by-step setup, see the [Tutorial](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/tutorial.md).

## Usage

### Main methods

| Method | Method (async) | Description |
|---|---|---|
| `ask(prompt)` | `aask(prompt)` | Get a text response from the LLM |
| `ask_stream(prompt)` | `aask_stream(prompt)` | Get the LLM response as a stream |
| `chat(messages)` | `achat(messages)` | Give the LLM a conversation and get a response |
| `chat_stream(messages)` | `achat_stream(messages)` | Give the LLM a conversation and get the response as a stream |
| `embed(text)` | `aembed(text)` | Convert text into embedding vectors ([docs/embeddings.md](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/embeddings.md)) |
| `models()` | `amodels()` | List available model IDs |

For the full list of methods, see the [API Reference](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/api.md).

### Streaming and chat

```python
# Streaming
for piece in luna.ask_stream("Write a short story"):
    print(piece, end="", flush=True)

# Using a chat history
result = luna.chat([{"role": "user", "content": "hi"}])  # ChatResult: text, stop_reason, usage, raw, request_id, latency, retries

# Streaming with messages
for piece in luna.chat_stream([{"role": "user", "content": "hi"}]):
    print(piece, end="", flush=True)

# A chat app with history
history = []
while True:
    user_text = input("You: ")
    if not user_text:
        break
    history.append({"role": "user", "content": user_text})
    stream = luna.ask_stream(history)
    print("request_id:", stream.request_id)
    pieces = []
    for piece in stream:
        print(piece, end="", flush=True)
        pieces.append(piece)
    history.append({"role": "assistant", "content": "".join(pieces)})
    if stream.result is not None:  # the whole response as a ChatResult (None until read to the end)
        print("usage:", stream.result.usage)
```

- `ask()` and `ask_stream()` also accept a non-empty list of message dictionaries instead of a prompt string. The async `aask()` and `aask_stream()` accept the same inputs. The caller owns the history; a `system=` argument is prepended just as in `chat()`. The stream iterator also has a `request_id`
- Once a stream has been read to the end, `stream.result` is a `ChatResult` for the whole response (`text`, `usage`, `stop_reason`, `raw["events"]`, ...). It is `None` before that, after an error, and after an early `close()`
- The old name `stream()` (`astream()` in async code) is deprecated. It remains as an alias of `ask_stream()` (`aask_stream()` in async code)
- A stream closes its connection by itself when it is read to the end or dropped (for async streams, only while the event loop that created the stream is still running). To stop early, call `close()` (`await stream.aclose()` in async code) to release the connection right away

### Tool calls and thinking

```python
tools = [{
    "name": "get_weather",
    "description": "Return the weather for a city",
    "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]},
}]
history = [{"role": "user", "content": "What is the weather in Tokyo?"}]
result = luna.chat(history, tools=tools)
for call in result.tool_calls:  # ToolCall: id, name, arguments (dict), arguments_raw, type, raw
    print(call.name, call.arguments)
history.append(result.message)  # append the response's assistant message as is
history += luna.tool_results([(call, "sunny") for call in result.tool_calls])
result = luna.chat(history, tools=tools)
print(result.text, result.thinking)  # thinking is the reasoning text (None when absent)
```

- `tools=` on `chat()` / `achat()` takes the common format (`name` / `description` / `parameters`) and is mapped to the provider's format before sending. Running the tools and looping is up to the caller
- Reasoning text is available as `ChatResult.thinking` (never mixed into `text`). To request it, pass the provider's own fields through `extra`
- See [Tool calls and thinking](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/tools.md) for details

### How parameters are handled

- Parameters you do not pass are never sent (newer models reject even default values such as `temperature`)
- Parameters the official docs say a model rejects are omitted even when you pass them, including through `extra` (for example `temperature`, `top_p`, and `top_k` on Claude API version `2026-10-21`, and `temperature` on some OpenAI models such as `gpt-6-astra`). Models and parameters that are not in that list, and OpenRouter, Google, Grok, and Muse, are sent as given
- To send a dropped key unchanged, use the raw layer `luna.client.request(path, body)` (it does not rewrite the body). Anything else can go through `extra={...}`

### Timeouts and retries

```python
m = llm("openai:gpt-6-luna", timeout=60, max_retries=2, retry_read_timeout=False, retry_after_max=60)
m.set_config(max_retries=0)  # change after creation (only the given arguments; async too)
```

- By default, only connection-stage failures (the request never reached the server) and HTTP 408 / 409 / 429 / 5xx are retried. Failures after the request was sent, such as read timeouts, are not retried, to avoid double billing (`retry_read_timeout=True` retries read timeouts too)
- `retry_after_max` caps how many seconds to wait when following a `retry-after` header
- For the full list of settings and production recommendations, see the [configuration reference](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/config.md)

#### Per-call timeout

`ask()` / `chat()` / `ask_stream()` / `chat_stream()` (and the async variants) take a keyword argument `timeout` (seconds) that overrides the timeout for that call only. If omitted (`None`), the client's setting is used (default 600 seconds).

```python
text = luna.ask("A short question", timeout=30)
```

This is a **per-operation timeout**, not a total deadline (for a stream, it is the time to wait for the next data). Retries (2 by default) extend the total time. This parameter alone cannot guarantee a total deadline in sync code: the wait resets whenever data arrives, so even with `max_retries=0` the total time is unbounded, especially for streams and slow-drip responses. In async code, if you need a hard deadline, wrap the coroutine that consumes the whole stream in `asyncio.wait_for()`, not just the `aask_stream()` call, because the request only starts at the first iteration.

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

### Response caching

Off by default. When on, a repeat call with the same provider, model and request (messages and parameters) returns the stored result without calling the API.

```python
from llm_ai_api import llm, set_cache

set_cache("cache.db")                    # process-wide: on (an SQLite file path)
m = llm("openai:gpt-6-luna")              # uses the global setting
m2 = llm("openai:gpt-6-luna", cache="other.db")  # per instance
m3 = llm("openai:gpt-6-luna", cache=False)       # off for this instance only
```

- `cache=True` uses the default file `llm_ai_api_cache.db`. A `SQLiteCache` object can also be passed
- Setting the environment variable `LLM_AI_API_CACHE_DIR` to a directory turns the cache on as `<dir>/cache.db` without calling `set_cache()`
- Streaming (`ask_stream()` / `chat_stream()` / `stream_chat()`) is cached too (stored only when read up to the terminal event)
- Stored responses are encrypted with a key derived from the API key. The lookup key is a hash of `{provider}:{model}@{api_key}>>>{input}`, so a different API key means a separate cache
- Remove old entries with `clear_cache(days)` (`clear_cache(0)` deletes everything). When the file grows past `max_size` (default 100 MB; `set_cache(..., max_size=None)` for unlimited), the oldest third of the rows is deleted automatically
- While the cache is on, the same request always returns the same stored answer. Clear the cache or turn it off when you want a fresh generation. When the library creates the file, it is owner-only (0600)

See [Response caching](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/io_cache.md) for details. For provider-side prompt caching, see [Prompt caching](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/cache.md).

### Input/output log

Off by default. When enabled, every `ask()` / `chat()` / `ask_stream()` / `chat_stream()` / `stream_chat()` call appends one JSON Lines record with the input (request body) and the output (raw response).

```python
from llm_ai_api import llm, set_log

set_log("llm_log.jsonl")                       # on for the whole process
m = llm("openai:gpt-6-luna", log="other.jsonl")  # per instance
m2 = llm("openai:gpt-6-luna", log=False)         # off for this instance only
```

- Set the `LLM_AI_API_LOG_DIR` environment variable to a directory to enable it as `<dir>/llm.jsonl`
- Each line has `time`, `provider`, `model`, `stream`, `cached`, `request` and `response`. The API key is never recorded
- The log is plain text and contains your prompts and the answers, so protect it. `JSONLLog(..., redact=hook)` can filter or skip records
- On POSIX, file permissions are set to `0600` before writing. A stream is recorded only after it has been read to the end
- When the file grows past `max_size` (default 100 MB; `set_log(..., max_size=None)` for unlimited), the oldest third of the lines is deleted automatically

See [Input/output log](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/io_logs.md) for details.

## Connection settings

Connection-level settings such as the number of concurrent connections, a proxy, or TLS options can be set process-wide with `set_connection()`, or per instance with `connection=`.

```python
from llm_ai_api import llm, set_connection

set_connection(max_connections=50, proxy="http://proxy.example:8080")  # process-wide
m = llm("openai:gpt-6-luna", connection={"max_connections": 5})        # per-instance override
```

The available keys are `max_connections` (default 100), `max_keepalive_connections` (default 20), `keepalive_expiry` (seconds, default 5.0), `connect_timeout` (seconds, default 10.0), `verify` (bool or a CA path, default True), `cert` (a certificate path or pair), and `proxy` (an http/https URL). Settings are resolved when the client is created; calling `set_connection()` later does not affect existing instances. `set_connection()` replaces the whole setting, and calling it with no arguments restores the defaults.

Header names are case-insensitive; client and per-request headers override earlier values. See the [configuration reference](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/config.md) for precedence.

## Error messages

Error messages are available in English and Japanese. The language is chosen from `LLM_AI_API_LANG`, then `LANGUAGE` / `LC_ALL` / `LC_MESSAGES` / `LANG`, and falls back to English. You can also set it explicitly:

```python
from llm_ai_api import llm, set_language

set_language("ja")                       # for the whole process
m = llm("openai:gpt-6-luna", lang="en")  # or per model
```

`set_language()` is process-global: it changes the language of error messages for the whole process, including other threads and instances created earlier when they raise (unlike `set_cache()` / `set_log()`, which are resolved when an instance is created). For a per-instance language, use the `lang=` option.

Every exception has a language-independent `code` (e.g. `"missing_api_key"`) you can check instead of the message. Messages returned by the API itself are never translated.

## Security notes

The library intentionally does not restrict the following. Be careful what your application passes in.

- **`base_url`**: There is no restriction on the scheme or host. The API key and the request body are sent even to a plain `http://` host. Pass only trusted values; do not forward user input as-is. Prefer HTTPS for hosted APIs ([Configuration reference](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/config.md))
- **Images and audio**: File paths in `images=` and `transcribe()` are read in full, with no size limit (`bytes` are already in memory). Images are then encoded as base64 in JSON, which uses about 1.3 times the original size or more. Check sizes in your application, and do not pass untrusted paths or uploads directly ([Image input](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/multimodal.md))
- **Local providers** (`lmstudio` / `ollama` / `strata`): The default is a plain HTTP connection to a fixed port, with no check of the server's authenticity. On a shared machine, another process on the same port could receive your prompts. Authenticating proxies and tokens do not verify the server, so for sensitive data also read the notes on each page ([LM Studio](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/local_llm-lmstudio.md#notes), [Ollama](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/local_llm-ollama.md#notes), [Strata](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/local_llm-strata.md#notes))
- **Transitive dependencies**: A current `pip install` already resolves patched versions. If another package pins older transitive dependencies, use at least `httpcore>=1.0.9` (which requires `h11>=0.16.0`), `anyio>=4.14.2`, `certifi>=2026.10.18`, and `idna>=3.15`.

## Examples

See [`examples/`](https://github.com/kujirahand/llm-ai-api-python/tree/main/examples). Most scripts take a `provider:model` argument (or the `LLM_MODEL` env var). The `local-llm-*.py` scripts take a model name only (or `LMSTUDIO_MODEL` / `OLLAMA_MODEL` / `STRATA_MODEL`) and expect the matching local server to be running.

| Script | What it shows |
|---|---|
| `hello.py` | Ask for a greeting |
| `hello_stream.py` | Print the reply as it streams |
| `hello_async.py` | `aask()` and `aask_stream()` with `asyncio.run` and `async with` |
| `ask.py` | Try `ask()` and `ask_stream()` with any model you pass as an argument |
| `chat_history.py` | Reply based on a chat history |
| `ocr_test.py` | Read the text in an image |
| `image_desc.py` | Describe an image |
| `models_test.py` | Two models (GPT-6 Luna and Claude Haiku) discuss the breakfast menu, using the `models` constants (needs both API keys) |
| `cache_demo.py` | Ask the same question twice and see the second answer come from the cache |
| `embeddings.py` | Find the text closest in meaning with `embed()` (pass an embedding model; [docs/embeddings.md](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/embeddings.md)) |
| `local-llm-lmstudio.py` | Try `ask()` / `chat()` / `ask_stream()` against a local LM Studio server ([docs/local_llm-lmstudio.md](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/local_llm-lmstudio.md)) |
| `local-llm-ollama.py` | Try `ask()` / `chat()` / `ask_stream()` against a local Ollama server ([docs/local_llm-ollama.md](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/local_llm-ollama.md)) |
| `local-llm-strata.py` | Try `ask()` / `chat()` / `ask_stream()` against a local Strata server ([docs/local_llm-strata.md](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/local_llm-strata.md)) |
| `register_provider.py` | Register your own server with `register_provider()` and try `ask()` / `ask_stream()` ([docs/providers.md](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/providers.md)) |

`ask(prompt, images=[...])` builds each provider's image format from file paths, bytes, or http(s) URLs ([docs/multimodal.md](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/multimodal.md)). Native `content` dicts passed to `chat()` are not converted between providers.

## Documents

- [Tutorial](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/tutorial.md): step-by-step setup
- [API Reference](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/api.md): the full list of methods
- [Configuration reference](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/config.md): all settings and production recommendations
- [All documents](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/README.md): links to every document

## License

MIT
