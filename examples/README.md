# Examples

日本語: [README-ja.md](README-ja.md)

Runnable examples for each feature. Most scripts take a `provider:model` argument (or the `LLM_MODEL` env var). The `local-llm-*.py` scripts take a model name only (or `LMSTUDIO_MODEL` / `OLLAMA_MODEL` / `STRATA_MODEL`) and expect the matching local server to be running.

```sh
pip install llm-ai-api
export OPENAI_API_KEY="sk-..."
python examples/hello.py openai:gpt-6-luna
```

For the model format and API key environment variable of each provider, see [Specifying a model](../docs/models.md).

| Script | What it shows |
|---|---|
| [`hello.py`](hello.py) | Ask for a greeting |
| [`hello_stream.py`](hello_stream.py) | Print the reply as it streams |
| [`hello_async.py`](hello_async.py) | `aask()` and `aask_stream()` with `asyncio.run` and `async with` |
| [`ask.py`](ask.py) | Try `ask()` and `ask_stream()` with any model you pass as an argument |
| [`chat_history.py`](chat_history.py) | Reply based on a chat history |
| [`ocr_test.py`](ocr_test.py) | Read the text in an image |
| [`image_desc.py`](image_desc.py) | Describe an image |
| [`models_test.py`](models_test.py) | Two models (GPT-6 Luna and Claude Haiku) discuss the breakfast menu, using the `models` constants (needs both API keys) |
| [`cache_demo.py`](cache_demo.py) | Ask the same question twice and see the second answer come from the cache |
| [`embeddings.py`](embeddings.py) | Find the text closest in meaning with `embed()` (pass an embedding model; [embeddings.md](../docs/embeddings.md)) |
| [`local-llm-lmstudio.py`](local-llm-lmstudio.py) | Try `ask()` / `chat()` / `ask_stream()` against a local LM Studio server ([local_llm-lmstudio.md](../docs/local_llm-lmstudio.md)) |
| [`local-llm-ollama.py`](local-llm-ollama.py) | Try `ask()` / `chat()` / `ask_stream()` against a local Ollama server ([local_llm-ollama.md](../docs/local_llm-ollama.md)) |
| [`local-llm-strata.py`](local-llm-strata.py) | Try `ask()` / `chat()` / `ask_stream()` against a local Strata server ([local_llm-strata.md](../docs/local_llm-strata.md)) |
| [`register_provider.py`](register_provider.py) | Register your own server with `register_provider()` and try `ask()` / `ask_stream()` ([providers.md](../docs/providers.md)) |

`ask(prompt, images=[...])` builds each provider's image format from file paths, bytes, or http(s) URLs ([multimodal.md](../docs/multimodal.md)). Native `content` dicts passed to `chat()` are not converted between providers.
