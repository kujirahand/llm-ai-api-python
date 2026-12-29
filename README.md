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

With a Claude, ChatGPT, or Google subscription, you can also use it without an API key (for example `llm("claude-code:haiku")`). It calls the services through their official commands ([Using your subscription](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/subscription.md)).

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

The [Tutorial](https://github.com/kujirahand/llm-ai-api-python/blob/main/docs/tutorial.md) walks through streaming, continuing a conversation, async, error handling, and more.

## Examples

There are runnable examples for each feature. See the [list of examples](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/README.md).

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
