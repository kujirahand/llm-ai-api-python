# Specifying a model

日本語: [models-ja.md](models-ja.md)

Pass the model to `llm()` as `"<provider>:<model>"`. Set the API key via an environment variable.

## Providers and environment variables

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
| `claude-code` | `claude-code:haiku` | None ([Using your subscription](subscription.md)) |
| `codex` | `codex:default` | None ([Using your subscription](subscription.md)) |
| `agy` | `agy:default` | None ([Using your subscription](subscription.md)) |

- How to get each provider's key is summarized in [Getting an API key](api-keys.md)
- Local LLMs are reached at `http://localhost:1234/v1` (LM Studio), `http://localhost:11434/v1` (Ollama), and `http://127.0.0.1:47831/v1` (Strata). For settings and LAN access, see [LM Studio](local_llm-lmstudio.md), [Ollama](local_llm-ollama.md), and [Strata](local_llm-strata.md)
- Google Gemini is called through Google's OpenAI-compatible endpoint

## Model name constants

Common models are also available as constants (they are just `"provider:model"` strings). Any other model works as a plain string.

```python
from llm_ai_api import llm, models

m = llm(models.ANTHROPIC_CLAUDE_OPUS_5_5)
```

To list the available model IDs, use `models()` / `amodels()` ([API reference](api.md)). To add a service that is not built in, use `register_provider()` ([Adding a provider](providers.md)).
