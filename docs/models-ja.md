# モデルの指定方法

English: [models.md](models.md)

モデルは `llm()` に `"<プロバイダー>:<モデル名>"` の形で指定します。API キーは環境変数で渡します。

## プロバイダーと環境変数

| プロバイダー | 指定の例 | API キーの環境変数 |
|---|---|---|
| `openai` | `openai:gpt-6-luna` | `OPENAI_API_KEY` |
| `openrouter` | `openrouter:anthropic/claude-sonnet-5.5` | `OPENROUTER_API_KEY` |
| `grok` | `grok:grok-4.7` | `XAI_API_KEY` |
| `anthropic`（別名 `claude`） | `claude:claude-sonnet-5-5` | `ANTHROPIC_API_KEY` |
| `google` | `google:gemini-3.8-flash` | `GEMINI_API_KEY`（または `GOOGLE_API_KEY`） |
| `muse` | `muse:muse-wonder-1.0` | `MODEL_API_KEY` |
| `lmstudio` | `lmstudio:<モデル名>` | `LMSTUDIO_API_KEY`（認証が必要な構成のみ） |
| `ollama` | `ollama:<モデル名>` | `OLLAMA_API_KEY`（認証が必要な構成のみ） |
| `strata` | `strata:<モデル名>` | `STRATA_API_KEY`（認証が必要な構成のみ） |
| `claude-code` | `claude-code:haiku` | 不要（[サブスクの範囲で使う](subscription-ja.md)） |
| `codex` | `codex:default` | 不要（[サブスクの範囲で使う](subscription-ja.md)） |
| `agy` | `agy:default` | 不要（[サブスクの範囲で使う](subscription-ja.md)） |

- API キーの取得方法は、[API キーの取得方法](api-keys-ja.md) にプロバイダーごとにまとめています
- ローカル LLM の接続先は、`lmstudio` が `http://localhost:1234/v1`、`ollama` が `http://localhost:11434/v1`、`strata` が `http://127.0.0.1:47831/v1` です。設定と LAN 越しの接続は各ページを参照してください（[LM Studio](local_llm-lmstudio-ja.md) / [Ollama](local_llm-ollama-ja.md) / [Strata](local_llm-strata-ja.md)）
- Google Gemini は、Google の OpenAI 互換エンドポイント経由で呼び出します

## モデル名の定数

代表的なモデルは定数でも指定できます（中身は `"プロバイダー:モデル"` の文字列です）。載っていないモデルも文字列でそのまま使えます。

```python
from llm_ai_api import llm, models

m = llm(models.ANTHROPIC_CLAUDE_OPUS_5_5)
```

利用できるモデル ID は `models()` / `amodels()` で一覧できます（[API リファレンス](api-ja.md)）。組み込みにないサービスは `register_provider()` で追加できます（[プロバイダーを追加する](providers-ja.md)）。
