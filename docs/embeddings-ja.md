# 埋め込み（Embedding）の取得

English: [embeddings.md](embeddings.md)

`embed()` / `aembed()` は、文章を意味を表すベクトル（数値のリスト）に変換します。意味の近い文章ほど近いベクトルになるので、類似検索や分類に使えます。

```python
from llm_ai_api import llm

m = llm("openai:text-embedding-3-small")

r = m.embed("可愛い犬")
print(r.embedding)            # [0.012, -0.034, ...]

r = m.embed(["犬", "猫", "車"], dimensions=256)
print(len(r.embeddings))      # 3（入力と同じ順）
print(r.usage.input_tokens)

r = await m.aembed(["犬", "猫"])  # 非同期
```

類似度を計算するサンプルは [`examples/embeddings.py`](../examples/embeddings.py) です。

## 引数

`embed(input, *, dimensions=None, extra=None, timeout=None) -> EmbeddingResult`

| 引数 | 説明 |
|---|---|
| `input` | 文字列、または空でない文字列のリスト（タプルなどのシーケンスも可） |
| `dimensions` | ベクトルの次元数。指定したときだけ送る。対応はモデルによる |
| `extra` | リクエストボディに最後にマージする dict |
| `timeout` | この呼び出しだけのタイムアウト（秒） |

`llm()` に渡した `system` / `max_tokens` / `temperature` / `extra` はチャット用なので、`embed()` では使いません。

## 戻り値（`EmbeddingResult`）

| 属性 | 説明 |
|---|---|
| `embeddings` | ベクトルのリスト。入力と同じ順で、入力ごとに 1 つ |
| `embedding` | 先頭のベクトル（文字列を 1 つ渡したとき用） |
| `model` | 応答したモデル名、または `None` |
| `usage` | `Usage` または `None`。`output_tokens` は通常 `None` |
| `raw` | レスポンスの生 JSON |

## プロバイダー

設定済みのベース URL の `/embeddings` に、OpenAI 形式で送ります。

| プロバイダー | 対応 |
|---|---|
| `openai` / `openrouter` / `ollama` | `/embeddings` と `dimensions` が公式ドキュメントにある |
| `google` / `lmstudio` | `/embeddings` が公式ドキュメントにある。`dimensions` の記載は確認できていないが、指定すればそのまま送る |
| `grok` / `muse` / `strata` | `/embeddings` の有無は未確認。そのまま送り、なければ API のエラーになる |
| `anthropic` | 自社の埋め込みモデルがないため、通信せずに `LLMConfigError(code="unsupported_modality")` |

`register_provider()` で登録した OpenAI 互換のプロバイダーでも使えます（[プロバイダーを追加する](providers-ja.md)）。

## 注意

- **自動分割はしません。** 1 回の呼び出しは 1 リクエストです。件数やトークン数の上限はプロバイダーごとに違います（OpenAI は 1 回 2,048 件まで）。また、応答が 64 MiB を超えると `LLMError(code="response_too_large")` になります。3,072 次元なら 800 件以下を目安に分けてください。
- **ベクトルは加工しません。** 正規化や類似度の計算は行いません。モデルによっては、次元を減らしたベクトルは自分で正規化する必要があります。
- **検索文と文書の区別は共通化していません。** プロバイダーの方式に合わせ、本文に接頭辞を書くか、`extra` にフィールドを足してください。
- 応答キャッシュと入出力ログの対象外です。リトライと[イベント](events-ja.md)はほかの呼び出しと同じです。
- base64 形式の応答（`encoding_format`）には対応しません。必要なら生レイヤー `m.client.request("/embeddings", body)` を使ってください。

## エラー

| `code` | 状況 |
|---|---|
| `invalid_option` | `input` が空のリストや文字列以外、または `extra` が dict でない（`LLMConfigError`。通信前） |
| `unsupported_modality` | Anthropic 形式のプロバイダー（`LLMConfigError`。通信前） |
| `invalid_json_response` | 応答のベクトルが入力と対応しない（件数違い、`index` の重複、次元の不揃い、有限の数値でない値など。`LLMError`） |
