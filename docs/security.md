# Security notes

日本語: [security-ja.md](security-ja.md)

This page collects what to watch for when using `llm-ai-api`. The library is a thin wrapper around the APIs and uses most of the values you pass without restricting them. Your application has to check what it passes in and how it handles the responses.

## Checklist

- [ ] No API key is written in code or committed to a repository
- [ ] `base_url`, proxies, and `register_provider()` declarations are not built from user input
- [ ] Hosted APIs are reached over HTTPS
- [ ] Paths and URLs received from users are not passed directly to `images=` or `transcribe()`
- [ ] Log and cache files are protected and kept out of repositories
- [ ] LLM responses and tool arguments are not executed without validation

## API keys

- Pass keys through environment variables or a secret manager, not in code. If you use a file such as `.env`, add it to `.gitignore`.
- Do not embed a key in a browser page or a distributed application, because users can extract it. Make the calls through your own server.
- If a key may have leaked, revoke it in the provider's console right away and issue a new one. Setting a spending limit, where available, limits the damage.
- The library does not include the API key in `repr()`, events, the I/O log, or the error messages it writes itself. It does not hide secrets you put in prompts or `extra`.

## Destination (`base_url`) and transport

- There is no restriction on the scheme or host of `base_url` (or of environment variables such as `OPENAI_BASE_URL`). The API key and the request body are sent even to an external `http://` host. Pass only trusted values, and do not pass user input straight through.
- Use HTTPS for hosted APIs.
- `verify=False` in `connection=` / `set_connection()` turns off TLS certificate verification, so traffic can be intercepted or altered. Do not use it in production. For a private certificate authority, set `verify` to the CA path ([Connection settings](config.md#connection-settings)).
- Use only trusted proxies, whether set with `proxy` or with environment variables such as `HTTPS_PROXY`.

## Adding providers (`register_provider()`)

Write declarations only in trusted code. `api_key_env` accepts any environment variable name, and its value is sent to the destination in `base_url`. Building a declaration from user input or an external configuration file could leak cloud credentials and other secrets. See [Adding a provider](providers.md).

## Image and audio files

- A string passed to `images=` or `transcribe()` is read as a local path and the content is sent to the provider (in `images=`, a string starting with `http(s)://` is treated as a URL). Passing a user-supplied path directly could send a file on your server that you did not intend to share.
- Files are read in full, with no size limit. Images are then encoded as base64 in JSON, which uses about 1.3 times the original size or more in memory. If you accept uploads, check the size and type in your application.

See [Image input](multimodal.md) for details.

## Information in prompts

Prompts, images, and audio are sent to the provider you choose. With a relay service such as OpenRouter, they are also sent on to the company serving the model. Before sending personal or confidential information, check each company's policies on data retention and training.

## LLM responses and tool calls

Treat LLM responses as untrusted input. A model may follow instructions hidden in a document, web page, or image you gave it (prompt injection).

- Validate the arguments in `tool_calls` in your application before running a tool. The library does not run tools, and it does not check that arguments match the schema.
- Give tools the least privilege they need, and require human confirmation for actions that cannot be undone, such as deleting, paying, or sending. Put a limit on the number of loop iterations.
- Do not pass a response directly to `eval()`, a shell, or SQL. Escape it when showing it in HTML.
- `schema=` checks only the shape of a response. It does not guarantee that the values are correct or safe.

## I/O log

The log (off by default) contains your prompts and the answers in **plain text**.

- If you handle personal or secret information, remove it from the records with `JSONLLog(..., redact=hook)`, or leave the log off.
- On POSIX the file permissions are set to `0600`. On Windows and other systems, protect the file with the OS access controls.
- Keep the file out of repositories. The default file name for `log=True` is `llm_ai_api_log.jsonl`.

See [I/O log](io_logs.md) for details.

## Response cache

Responses in the cache (off by default) are encrypted with a key derived from the API key. This only avoids leaving them in plain text: anyone who has the API key can read them.

- For providers without an API key, a fixed, public secret is used, so anyone who can read the file can decrypt it.
- Entries do not expire. Delete the ones you no longer need with `clear_cache()`.
- Keep the file out of repositories. The default file name for `cache=True` is `llm_ai_api_cache.db`.

See [Response cache](io_cache.md) for details.

## Showing errors

Exception messages include the error message returned by the API, and `body` and `headers` on `APIStatusError` hold the response as is. These can contain parts of your request or information about your organization, so do not show them to users directly. Check `code` and show your own message.

## Local providers

By default, `lmstudio` / `ollama` / `strata` connect to a fixed port over plain HTTP, with no check of the server's authenticity.

- On a shared machine, another process listening on the same port could receive your prompts. Handle confidential information on a machine only you use, or connect over HTTPS through a TLS-terminating proxy.
- Tokens and authenticating proxies do not verify the server's authenticity.
- Before exposing a server to your LAN, also read the notes on each page ([LM Studio](local_llm-lmstudio.md#notes), [Ollama](local_llm-ollama.md#notes), [Strata](local_llm-strata.md#notes)).

## Subscription providers

`claude-code` / `codex` / `agy` start agent commands that can also work on files, with restrictions. `agy` keeps some tools and your personal settings active, so do not pass it text you do not trust. The commands are looked up on PATH, so do not put untrusted folders on it. See [Using your subscription](subscription.md#safety-restrictions).

## Dependencies

The only direct dependency is `httpx`. A current `pip install` also resolves patched versions of the packages `httpx` uses. If another package pins older versions, use at least the following.

- `httpcore>=1.0.9` (which requires `h11>=0.16.0`)
- `anyio>=4.14.2`
- `certifi>=2026.10.18`
- `idna>=3.15`
