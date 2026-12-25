# Embeddings

日本語: [embeddings-ja.md](embeddings-ja.md)

`embed()` / `aembed()` convert text into vectors (lists of numbers) that represent its meaning. Texts with similar meanings get nearby vectors, which is useful for similarity search and classification.

```python
from llm_ai_api import llm

m = llm("openai:text-embedding-3-small")

r = m.embed("a cute dog")
print(r.embedding)            # [0.012, -0.034, ...]

r = m.embed(["dog", "cat", "car"], dimensions=256)
print(len(r.embeddings))      # 3 (in input order)
print(r.usage.input_tokens)

r = await m.aembed(["dog", "cat"])  # async
```

[`examples/embeddings.py`](../examples/embeddings.py) is a sample that computes similarity.

## Arguments

`embed(input, *, dimensions=None, extra=None, timeout=None) -> EmbeddingResult`

| Argument | Description |
|---|---|
| `input` | A string, or a non-empty list (or other sequence, such as a tuple) of strings |
| `dimensions` | Size of the vectors. Sent only when given; support depends on the model |
| `extra` | A dict merged into the request body last |
| `timeout` | Timeout for this call only (seconds) |

The `system` / `max_tokens` / `temperature` / `extra` given to `llm()` are for chat, and `embed()` does not use them.

## Return value (`EmbeddingResult`)

| Attribute | Description |
|---|---|
| `embeddings` | List of vectors, one per input, in input order |
| `embedding` | The first vector (for a single string) |
| `model` | The model that responded, or `None` |
| `usage` | `Usage` or `None`. `output_tokens` is normally `None` |
| `raw` | The raw response JSON |

## Providers

The request goes to `/embeddings` on the configured base URL, in the OpenAI format.

| Provider | Support |
|---|---|
| `openai` / `openrouter` / `ollama` | `/embeddings` and `dimensions` are in the official documentation |
| `google` / `lmstudio` | `/embeddings` is in the official documentation. We could not confirm `dimensions` there; it is sent as is when given |
| `grok` / `muse` / `strata` | Not confirmed to have `/embeddings`. The request is sent, and the API returns an error if it does not |
| `anthropic` | Has no embedding model of its own: raises `LLMConfigError(code="unsupported_modality")` without sending anything |

OpenAI-compatible providers added with `register_provider()` work too ([Adding a provider](providers.md)).

## Notes

- **No automatic batching.** One call is one request. Limits on items and tokens differ by provider (OpenAI accepts up to 2,048 inputs per request). A response over 64 MiB raises `LLMError(code="response_too_large")`; with 3,072 dimensions, keep each call to about 800 inputs or fewer.
- **Vectors are not modified.** The library does not normalize them or compute similarity. With some models, you need to normalize vectors yourself after reducing the dimensions.
- **Queries and documents are not distinguished in a common way.** Follow the provider's method: write a prefix in the text, or add a field with `extra`.
- Not cached or written to the I/O log. Retries and [events](events.md) work as in other calls.
- Base64 responses (`encoding_format`) are not supported. Use the raw layer, `m.client.request("/embeddings", body)`, if you need them.

## Errors

| `code` | When |
|---|---|
| `invalid_option` | `input` is an empty list or not text, or `extra` is not a dict (`LLMConfigError`, before sending) |
| `unsupported_modality` | An Anthropic-format provider (`LLMConfigError`, before sending) |
| `invalid_json_response` | The vectors do not match the input: wrong count, duplicate `index`, vectors of different sizes, values that are not finite numbers, and so on (`LLMError`) |
