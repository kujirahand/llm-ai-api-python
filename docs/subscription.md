# Using your subscription (Claude Code / Codex / Antigravity)

日本語: [subscription-ja.md](subscription-ja.md)

With a Claude, ChatGPT, or Google subscription, you can use `llm()` without an API key. The library starts the official command in the background and returns its answer.

```python
from llm_ai_api import llm

m = llm("claude-code:haiku")
print(m.ask("Suggest a name for a cute dog"))
```

## Setup

Install the command for your service and log in.

| Provider | Command | How to log in | Example |
|---|---|---|---|
| `claude-code` | `claude` (Claude Code) | `claude auth login` | `claude-code:haiku` |
| `codex` | `codex` (Codex CLI) | `codex login` (choose your ChatGPT account) | `codex:default` |
| `agy` | `agy` (Antigravity CLI) | `agy login` | `agy:default` |

- The model name is passed to the command's `--model` as is. `default` leaves the option out, so the command uses its default model.
- `claude-code` accepts aliases such as `haiku` and `sonnet`, or a model ID. `agy` accepts the names shown by `agy models`. `codex` does not use the model selected in `~/.codex/config.toml`.
- `claude:...` is not `claude-code:...`: it is an alias of `anthropic`, which uses an API key.

## What works

You can use `ask()` / `chat()` / `ask_stream()` / `chat_stream()` and their async versions (`aask()` and so on). The [response cache](io_cache.md) and the [I/O log](io_logs.md) also work. These are the differences from the API providers.

| Item | Behavior |
|---|---|
| Conversation history | A history of two or more messages is sent as JSON in a single question |
| Streaming | Text does not arrive bit by bit. The finished answer arrives in one piece |
| `timeout` | The limit for the whole call (600 seconds by default; `timeout=None` in `llm()` means no limit). When it passes, the command is stopped and `APITimeoutError` is raised |
| `max_tokens` / `temperature` | Ignored, because the commands have no such options |
| Retry settings such as `max_retries`, and `connection` | Ignored. The library does not retry |
| `api_key` / `base_url` / `headers`, `extra`, `tools=`, `schema=`, `images=`, `request()` | Not supported. They raise `LLMConfigError` (`code="unsupported_option"`) |
| `models()` / `embed()` / `transcribe()` | Not supported (`unsupported_models` / `unsupported_modality`) |
| `ChatResult.raw` | The JSON printed by the command. For `codex` it is `{"events": [...]}` |
| Events | No HTTP events. Only `cache_hit` / `cache_error` / `log_error` |

Every call starts the command, so it is slower than an API. Concurrent async calls run that many commands at once. `usage` includes the instructions that the command adds by itself.

## Cost

- Environment variables that can lead to API charges, such as `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, and `GEMINI_API_KEY`, are not passed to the command.
- For `claude` and `codex`, the type of login is checked on every call, and the call stops if it is not a subscription account (`cli_not_subscription`). `agy` has no way to report this, so it is not checked.
- The usage limit is shared with your other use of the service. If you have set the service to continue at extra cost past the limit, you may be charged.
- This is meant for your own use with your own account. For an app or server that you offer to others, choose a provider that uses an API key. Check each service's terms before you use this.

## Safety restrictions

These commands are really agents that can also work on files and run programs. Only a text answer is wanted here, so they run in an empty temporary folder with these restrictions.

- `claude-code`: all tools are removed, and your personal settings and plugins are not loaded.
- `codex`: runs read-only, with command execution, connected services, plugins, and so on disabled. Your personal settings and `AGENTS.md` are not loaded.
- `agy`: tools cannot be removed, so it runs with settings that deny command execution, reading and writing files, reading URLs, and MCP. **Other tools (such as web search and browser control) and your personal settings stay active.** Your questions remain in the `agy` conversation history.

Avoid `agy` when you pass text you do not trust, such as received mail or web pages. The restrictions rely on features of the commands, so an update to a command may change them.

## Troubleshooting

| `code` | Cause and fix |
|---|---|
| `cli_not_found` | The command was not found. Install it and check that it is on PATH |
| `cli_not_logged_in` | Not logged in. Log in as shown in the table |
| `cli_not_subscription` | Logged in with an API key or similar. Log in again with your subscription account |
| `cli_login_unknown` | The output of `claude auth status` could not be read. Update the command |
| `timeout` | It did not finish in time. Use a larger `timeout=` |
| `cli_error` | The command reported an error; the second half of the message is the command's own error. A wrong model name and a used-up limit also end up here |

Tested on macOS with Claude Code 2.1.358, Codex CLI 0.180.0, and Antigravity CLI 1.6.5. Not tested on Windows.
