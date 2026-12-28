# Configuration reference

日本語: [config-ja.md](config-ja.md)

The settings you can pass to `llm()`. For per-request defaults (`system` / `max_tokens` / `temperature` / `extra`), see "6. Set options" in the [tutorial](tutorial.md).

```python
from llm_ai_api import llm

m = llm(
    "openai:gpt-6-luna",       # "<provider>:<model>"
    api_key=None,              # None: from the environment variable
    base_url=None,             # None: from the environment variable, else the default
    timeout=600.0,             # seconds
    max_retries=2,
    retry_read_timeout=False,
    retry_after_max=60.0,      # seconds
    headers=None,              # extra headers (dict)
    lang=None,                 # error message language ("ja" / "en")
    # cache=..., log=...      # follow the global setting when not given
)
```

## Settings

| Argument | Default | Description |
|---|---|---|
| first argument | (required) | `"<provider>:<model>"`. Split at the first `:`, so model names may contain `:` and `/` (e.g. `"openrouter:meta-llama/llama-4:free"`). |
| `api_key` | environment variable | `OPENAI_API_KEY` / `OPENROUTER_API_KEY` / `ANTHROPIC_API_KEY` / `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) / `XAI_API_KEY` / `MODEL_API_KEY`. If none is found, `llm()` raises `LLMConfigError`. The local providers' `LMSTUDIO_API_KEY` / `OLLAMA_API_KEY` / `STRATA_API_KEY` are optional; without them, a built-in placeholder key is used. |
| `base_url` | environment variable → default | Can be overridden with `OPENAI_BASE_URL` and so on. Use it to go through a proxy or gateway. There is no restriction on the scheme or host. The API key and the request body are sent even to a plain `http://` host, so pass only trusted values and do not forward user input as-is. Prefer HTTPS for hosted APIs. |
| `timeout` | `600.0` | Timeout for one request (seconds). The connect timeout is 10 seconds by default (`connect_timeout` in [Connection settings](#connection-settings)). |
| `max_retries` | `2` | Number of retries. `0` disables retries. |
| `retry_read_timeout` | `False` | When `True`, read timeouts are retried too (see "Retry policy" below). |
| `retry_after_max` | `60.0` | Upper limit (seconds) on how long to wait when following a `retry-after` header. Must be a finite number of 0 or more; negative values, NaN, and infinity raise `LLMConfigError` (`code="invalid_option"`) when the client is created or in `set_config()`. |
| `headers` | `None` | Extra headers sent with every request (dict). |
| `cache` | global setting | Local response cache. See [io_cache.md](io_cache.md). |
| `log` | global setting | Input/output logs. See [io_logs.md](io_logs.md). |
| `connection` | global setting | Connection limits, proxy, TLS and so on (dict). See [Connection settings](#connection-settings). |
| `lang` | detected from the environment | Error message language (`"ja"` / `"en"`). See [Error message language](#error-message-language). |

There are provider-specific settings too: Anthropic takes `anthropic_version` (default `"2026-10-21"`), and OpenRouter takes `app_url` (sent as `HTTP-Referer`) and `app_name` (sent as `X-Title`).

## Retry policy

| Failure | Default | `retry_read_timeout=True` |
|---|---|---|
| Connection failure (cannot connect, connect timeout, connection pool timeout) | retried | retried |
| HTTP 408 / 409 / 429 / 5xx | retried (honoring `retry-after`) | retried |
| Credit / billing / quota exhaustion (`InsufficientCreditsError`, including 429 `insufficient_quota` and spend-limit codes) | not retried | not retried |
| Read timeout | not retried | retried |
| Other transport errors (disconnect while sending or receiving, protocol errors, etc.) | not retried | not retried |

A transport error that is not retried is raised right away as `APITimeoutError` (timeouts) or `APIConnectionError`. The wait between attempts uses exponential backoff (from 0.5 seconds, up to 8 seconds). A `retry` event is emitted just before each retry, and a `connection_error` or `http_error` event when a failure will not be retried (see [Events](events.md)).

A request that failed at the connection stage never reached the server, so sending it again is safe. Generation requests, however, are not idempotent. After the request has been sent, the server may already be processing it, and a retry can run the same generation twice. That is why only connection-stage failures are retried by default.

### Change after creation

`set_config()` changes the retry settings after `llm()`. Only the arguments you pass are changed.

```python
m = llm("openai:gpt-6-luna")
m.set_config(max_retries=0)                        # no retries
m.set_config(retry_read_timeout=True, retry_after_max=10)
```

The change also applies to the async methods (`aask()` and so on).

## Per-call timeout

`ask()` / `chat()` / `ask_stream()` / `chat_stream()` (and the async variants) take a keyword argument `timeout` (seconds) that overrides the timeout for that call only. If omitted (`None`), the client's setting is used (default 600 seconds).

```python
text = m.ask("A short question", timeout=30)
```

This is a **per-operation timeout**, not a total deadline (for a stream, it is the time to wait for the next data). Retries (2 by default) extend the total time. This parameter alone cannot guarantee a total deadline in sync code: the wait resets whenever data arrives, so even with `max_retries=0` the total time is unbounded, especially for streams and slow-drip responses. In async code, if you need a hard deadline, wrap the coroutine that consumes the whole stream in `asyncio.wait_for()`, not just the `aask_stream()` call, because the request only starts at the first iteration.

## Connection settings

Connection-level settings such as the number of concurrent connections, a proxy, or TLS options can be set process-wide with `set_connection()`, or per instance with `connection=`.

```python
from llm_ai_api import llm, set_connection

set_connection(max_connections=50, proxy="http://proxy.example:8080")  # process-wide
m = llm("openai:gpt-6-luna", connection={"max_connections": 5})        # per-instance override
```

The available keys are `max_connections` (default 100), `max_keepalive_connections` (default 20), `keepalive_expiry` (seconds, default 5.0), `connect_timeout` (seconds, default 10.0), `verify` (bool or a CA path, default True), `cert` (a certificate path or pair), and `proxy` (an http/https URL). Settings are resolved when the client is created; calling `set_connection()` later does not affect existing instances. `set_connection()` replaces the whole setting, and calling it with no arguments restores the defaults.

## Error message language

Error messages are available in English and Japanese. The language is chosen from `LLM_AI_API_LANG`, then `LANGUAGE` / `LC_ALL` / `LC_MESSAGES` / `LANG`, and falls back to English. You can also set it explicitly:

```python
from llm_ai_api import llm, set_language

set_language("ja")                       # for the whole process
m = llm("openai:gpt-6-luna", lang="en")  # or per model
```

`set_language()` is process-global: it changes the language of error messages for the whole process, including other threads and instances created earlier when they raise (unlike `set_cache()` / `set_log()`, which are resolved when an instance is created). For a per-instance language, use the `lang=` option.

Every exception has a language-independent `code` (e.g. `"missing_api_key"`) you can check instead of the message. Messages returned by the API itself are never translated.

## Production settings

- The default retries cover only connection-stage failures and 408 / 409 / 429 / 5xx responses from the server. Credit and quota errors (`InsufficientCreditsError`) are not retried, even when they are returned as HTTP 429.
- In latency-sensitive services, consider `max_retries=0` or a short `timeout`. The default `timeout=600` is meant for long generations; combined with retries, a single call can block for a long time. Retrying in your application, where you know the situation, is easier to control.
- `retry_read_timeout=True` can double-bill: when a read timeout happens, the server may already be generating. Use it only if you accept that every retry costs money and server time.
- `Retry-After` accepts seconds or an HTTP date, capped by `retry_after_max` in sync and async calls. Invalid values, NaN, infinity, negative seconds, and past dates are ignored in favor of the normal backoff.

Non-streaming response bodies and HTTP error bodies (including errors starting a stream) are limited to 64 MiB after decompression. Oversized bodies raise `LLMError` with code `response_too_large`. A declared `Content-Length` over the limit is rejected before reading. Individual decoded chunks and JSON parsing can require additional memory; streaming responses have no total size limit.

Each SSE line is limited to 16 MiB in decompressed bytes and UTF-8 encoding, including while it is being read. Each event is limited to 16 MiB for its event name and joined data in UTF-8 (including newlines between data lines). Exceeding either limit closes the response, raises `LLMError` with code `response_too_large`, and emits `request_error`. These limits also apply to raw streams.

Header names are case-insensitive. Defaults are overridden in order by authentication, client `headers`, and per-request `headers`; within a dict, the last matching entry wins. OpenRouter `headers` also override `app_url` and `app_name`. Anthropic parameter filtering uses the effective version header.
