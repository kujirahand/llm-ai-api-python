# AGENTS.md

このリポジトリで作業するエージェント（および人間の開発者）向けの仕様書です。
実装・修正を行う前に必ず読み、ここに書かれた方針に従ってください。
方針を変える場合は、先にこのファイルを更新してください。

## 1. プロジェクトの目的

OpenAI / OpenRouter / Anthropic (Claude) の API を呼び出すための、**薄い HTTP ラッパー** と、プロバイダー間の差異を埋める **共通インターフェイス** を提供する。

```python
from llm_ai_api import llm

luna = llm("openai:gpt-6-luna")
question = "可愛い犬の名前を考えて"
print(luna.ask(question))  # ポチ
```

- 公式 SDK は仕様変更・メジャーアップデートで動かなくなることがある。本パッケージは **HTTP の JSON をほぼそのまま送受信する** ことで、長期間安定して動くことを最優先にする。
- 「便利さ」より「壊れにくさ」と「透明性」を優先する。抽象化は最小限にとどめ、利用者がいつでも生の JSON にアクセスできるようにする。
- 例外として、サブスクの範囲で使うための `claude-code` / `codex` / `agy` だけは、HTTP ではなく各社の公式コマンドを起動する（#162。5.2 を参照）。

## 2. 基本方針（設計原則）

1. **依存は `httpx` のみ**: ランタイム依存として許可するのは `httpx` だけ。それ以外は標準ライブラリ（`json`, `os`, `time`, `dataclasses` など）で実装する。
   - `openai`, `anthropic` などの公式 SDK パッケージや、`requests`, `pydantic` などのサードパーティパッケージは一切使わない（テスト用も含めて導入しない）。
   - `httpx` の例外・型は公開 API に漏らさない（自前の例外に包んで送出する）。将来 HTTP ライブラリを差し替えられるようにするため。
2. **パススルー優先**: リクエストボディは利用者が渡した dict をそのまま送る。レスポンスは生の dict を必ず保持して返す。未知のフィールドを削ったり検証したりしない。例外は、チャットのボディから落とす拒否パラメータだけ（原則 3 と 5.5。生レイヤーは加工しない）。応答からの読み取り専用の抽出（`tool_calls` / `thinking`）と raw の写し（`message`）は加工にあたらない。LLM 層が新しく作る dict（`tools=` の写像、`tool_results()`）は `images=` / `schema=` と同じ扱い。
3. **指定されていないパラメータは送らない**: `temperature`, `top_p`, `max_tokens` などは利用者が明示した場合のみ送信する。
   - 理由: 新しいモデルや API バージョンでは、デフォルト値であっても送るだけで 400 になるパラメータがある（例: Claude の API バージョン `2026-10-21` では `temperature` / `top_p` / `top_k` が全モデルで拒否される。一部の OpenAI モデルも `temperature` などを拒否する）。
   - 例外（足すもの）: API 仕様上必須のもの（Claude の `max_tokens`）のみ、デフォルト値を補う。拒否されるフィールドへ固定値を書き込むことはしない。
   - 例外（落とすもの）: 公式ドキュメントで拒否されると確認したパラメータは、利用者が `temperature=` や `extra` で明示してもチャットのボディから落とす。表は `_model_params.py` だけに置く。`extra` で同じキーを入れても復活しない。表にないモデル・キーはそのまま送る。警告は出さない。
4. **デフォルトモデルを持たない**: `model` は常に呼び出し側が指定する。モデル名による処理の分岐は、拒否パラメータを落とす `_model_params.py` の表だけに限る（モデル名を `if` の条件に書かない。一致したルールの `drop` を和集合で消す）。表にないモデルは無変換で、載っていないモデルも文字列のまま指定できる。モデル名の定数を書いてよいのは従来どおり `models.py`（便利な定数）、サンプルコード、README、ライブテスト。`models.py` の定数は例にすぎない。
5. **API バージョン・URL は差し替え可能にする**: ベース URL、`anthropic-version` ヘッダー、追加ヘッダーはすべて引数または環境変数で上書きできるようにする。
6. **エスケープハッチを常に用意する**: 共通インターフェイスが対応していない機能（ツール呼び出し、画像入力、構造化出力など）も、生レイヤー（`request()`）で必ず使えるようにする。拒否表に載ったキーをそのまま送りたいときも `request()` を使う。`extra` は、拒否表に載っていないキーについては最後にマージされて勝つ。
7. **小さく保つ**: 1 プロバイダーあたり 1 ファイル、数百行程度を目安にする。

## 3. 対応範囲

### v1 で対応する

| プロバイダー | 名前 | エンドポイント | 認証 |
|---|---|---|---|
| OpenAI | `openai` | `POST https://api.openai.com/v1/chat/completions` | `Authorization: Bearer $OPENAI_API_KEY` |
| OpenRouter | `openrouter` | `POST https://openrouter.ai/api/v1/chat/completions` | `Authorization: Bearer $OPENROUTER_API_KEY`（任意で `HTTP-Referer`, `X-Title`） |
| Grok (xAI) | `grok` | `POST https://api.x.ai/v1/chat/completions`（OpenAI 互換） | `Authorization: Bearer $XAI_API_KEY`（`$XAI_BASE_URL` で接続先を上書き可） |
| Google Gemini | `google` | `POST https://generativelanguage.googleapis.com/v1beta/openai/chat/completions`（OpenAI 互換エンドポイント。Google 自身が「ベータ」と明記している） | `Authorization: Bearer $GEMINI_API_KEY`（なければ `GOOGLE_API_KEY`） |
| Anthropic | `anthropic`（別名 `claude`） | `POST https://api.anthropic.com/v1/messages` | `x-api-key: $ANTHROPIC_API_KEY` + `anthropic-version: 2026-10-21` |
| Muse（Meta Model API） | `muse` | `POST https://api.meta.ai/v1/chat/completions`（OpenAI 互換） | `Authorization: Bearer $MODEL_API_KEY`（接続先は `$MUSE_BASE_URL` で変更可） |
| LM Studio | `lmstudio` | `POST http://localhost:1234/v1/chat/completions`（ローカルサーバー、OpenAI 互換） | API キー任意（未指定時は `lm-studio` を送る。`$LMSTUDIO_API_KEY` で上書き可） |
| Ollama | `ollama` | `POST http://localhost:11434/v1/chat/completions`（ローカルサーバー、OpenAI 互換） | API キー任意（未指定時は `ollama` を送る。`$OLLAMA_API_KEY` で上書き可） |
| Strata | `strata` | `POST http://127.0.0.1:47831/v1/chat/completions`（ローカルサーバー、OpenAI 互換。Strata が共有オフで待ち受けるポート） | API キー任意（未指定時は `local` を送る。`$STRATA_API_KEY` で上書き可） |
| Claude Code | `claude-code` | `claude` コマンドを起動（HTTP は使わない） | `claude auth login`（サブスク） |
| Codex CLI | `codex` | `codex` コマンドを起動（同上） | `codex login`（ChatGPT のサブスク） |
| Antigravity CLI | `agy` | `agy` コマンドを起動（同上） | `agy login`（Google のサブスク） |

- 共通インターフェイス `llm()` によるテキストの一問一答・ストリーミング
- 共通インターフェイス（`llm()` / `LLM`）の非同期版 `aask()` / `achat()` / `aask_stream()` / `achat_stream()`（内部実装のみで、プロバイダークライアントと生レイヤーの非同期版は公開しない。5.2 を参照）
- テキストチャット（非ストリーミング / ストリーミング）
- テキストの埋め込み `embed()` / `aembed()`（OpenAI 互換の `/embeddings`。5.2 を参照）
- ツール呼び出しの抽出（`ChatResult.tool_calls` / `thinking` / `message`）と、同一プロバイダー内の往復（`chat(tools=)` / `tool_results()`。5.2 を参照）
- 任意パス・任意ボディを送る生リクエスト（上記以外のエンドポイントも呼べる）
- 任意の API 応答キャッシュ（SQLite。既定はオフ。5.7 を参照）
- 任意の入出力ログ（JSON Lines。既定はオフ。5.8 を参照）
- 宣言だけでプロバイダーを足す `register_provider()`（OpenAI 互換 / Anthropic 互換。5.2 を参照）
- リクエストのライフサイクルイベント（`add_event_listener`。5.9 を参照）と、成功時の `request_id` / `latency` / `retries`

### v1 では対応しない（必要になったら別途検討）

- OpenAI Responses API 専用の便利レイヤー（生レイヤー経由では呼べる）
- 画像生成 / 音声合成 / ファイルアップロード / Batch の便利レイヤー
- ツール呼び出しループの自動化、会話履歴管理
- プロバイダー間の履歴変換、thinking の出力指定の共通化（`extra` に各社形式を書く）、ストリーミングでのツール呼び出し・thinking の抽出
- トークン数の計算

## 4. ディレクトリ構成

```
llm-ai-api-python/
├── AGENTS.md
├── README.md        # 英語（PyPI に表示される）
├── README-ja.md     # 日本語
├── LICENSE
├── pyproject.toml
├── src/
│   └── llm_ai_api/
│       ├── __init__.py      # 公開 API の re-export、__version__
│       ├── py.typed
│       ├── _events.py       # リクエストのライフサイクルイベント（内部）。add_event_listener の実装
│       ├── _sansio.py       # Sans-I/O の核（内部）: 純粋関数・定数、RetryMachine、StreamRecorder / ChunkLogRecorder。通信・sleep・ファイル操作をしない
│       ├── _http.py         # httpx による送受信、SSE パーサー。同期・非同期で共有する _ClientCore（状態・ヘッダー・イベント・リトライの記録・エラー生成・JSON 検証）と、同期の殻 BaseClient。_sansio の名前を再エクスポートする
│       ├── _async_http.py   # 非同期の殻 _AsyncBaseClient（_ClientCore を継承。httpx.AsyncClient、asyncio.sleep、to_thread のキャッシュ・ログ、非同期ストリーム。内部専用）
│       ├── _async_clients.py # 非同期の基底クライアント（OpenAI 互換 / Anthropic）と本文生成・パースの共有（内部専用、LLM の a* メソッドが使う）
│       ├── _providers.py    # プロバイダーのレジストリ（内部）と公開 register_provider()。非同期クラスの自動生成 _make_async
│       ├── errors.py        # 例外クラス
│       ├── types.py         # ChatResult などの dataclass
│       ├── cache.py         # SQLite による応答キャッシュ（暗号化、既定はオフ）、set_cache() / clear_cache()
│       ├── log.py           # JSON Lines の入出力ログ（既定はオフ）、set_log() / get_log()
│       ├── _connection.py   # 接続設定（内部）: set_connection() / get_connection()、解決と httpx 引数の生成
│       ├── _model_params.py # モデルが拒否するパラメータを落とす表（内部。チャットのボディだけ）
│       ├── _structured.py   # 構造化出力 schema= の解釈・正規化・検証（内部。LLM 層だけが使う）
│       ├── _tools.py        # tools= の検証・写像、tool_results()、tool_calls の引数パース（内部。types / errors / lang だけに依存）
│       ├── _embeddings.py   # embed() の引数検査・ボディ生成・応答パース（内部。LLM 層だけが使う）
│       ├── _cli.py          # 公式コマンド（claude / codex / agy）を起動するプロバイダー（内部。同期・非同期とも。httpx は使わない）
│       ├── _media.py        # ask 系 images= の検査・読み込み・プロバイダー形式への組み立て（内部。LLM 層だけが使う）
│       ├── openai.py        # OpenAIClient
│       ├── openrouter.py    # OpenRouterClient（OpenAI 互換部分を共有）
│       ├── google.py        # GoogleClient（OpenAI 互換部分を共有）
│       ├── grok.py          # GrokClient（xAI、OpenAI 互換部分を共有）
│       ├── muse.py          # MuseClient（OpenAI 互換部分を共有）
│       ├── lmstudio.py      # LMStudioClient（ローカル、OpenAI 互換部分を共有）
│       ├── ollama.py        # OllamaClient（ローカル、OpenAI 互換部分を共有）
│       ├── strata.py        # StrataClient（ローカル、OpenAI 互換部分を共有）
│       ├── anthropic.py     # AnthropicClient
││       ├── llm.py           # 共通インターフェイス llm() / LLM
│       ├── models.py        # 代表的なモデルの定数（"provider:model" 形式の文字列）
│       └── lang/            # エラーメッセージの多言語化
│           ├── __init__.py  # 言語判定、フォールバック、t()
│           ├── en.py        # 英語（フォールバック先。全メッセージ ID を持つ）
│           └── ja.py        # 日本語
├── tests/
│   ├── helpers.py           # MockTransport 用ヘルパー
│   ├── test_http.py
│   ├── test_sse.py
│   ├── test_openai.py
│   ├── test_openrouter.py
│   ├── test_google.py
│   ├── test_grok.py
│   ├── test_anthropic.py
│   ├── test_muse.py
│   ├── test_llm.py
│   ├── test_async_clients.py # 内部の非同期クライアント
│   ├── test_async_llm.py     # LLM の aask / achat / aask_stream / achat_stream
│   ├── test_per_call_timeout.py # 呼び出しごとの timeout（httpx に届くこと）
│   ├── test_model_params.py # 拒否パラメータのドロップ表
│   ├── test_register_provider.py # register_provider()（宣言登録、検証、同期・非同期の属性一致）（#141）
│   ├── test_models.py
│   ├── test_lang.py
│   ├── test_connection.py # 接続設定（set_connection / connection=）
│   ├── test_cache.py
│   ├── test_log.py
│   ├── test_max_size.py      # キャッシュとログの最大サイズ（#31）
│   ├── test_cache_crypto.py
│   ├── test_stream_close.py  # ストリームの閉じ忘れ（#25）
│   ├── test_retry_policy.py  # リトライの分類、retry_after_max、set_config()（#26）
│   ├── test_insufficient_credits.py  # InsufficientCreditsError の判定・ヒント・非リトライ（#120）
│   ├── test_events.py        # イベントリスナーと request_id / latency / retries（#30）
│   ├── test_structured.py    # schema= の構造化出力（#60）
│   ├── test_tools.py         # tool_calls / thinking / message の抽出、tools=、tool_results()（#135）
│   ├── test_multimodal.py    # ask 系の images=（#58）
│   ├── test_transcribe.py    # transcribe() / atranscribe() と生レイヤーの multipart（#58）
│   ├── test_embeddings.py    # embed() / aembed()（#156）
│   ├── test_cli.py           # claude-code / codex / agy（偽のコマンドを起動する）（#162）
│   ├── test_hardening.py     # キャッシュのファイル権限・WAL・サイズ上限・一括 XOR（#33）
│   ├── test_contract_replay.py # HTTP 応答記録の同期・非同期再生（#127）
│   ├── test_sansio.py        # sans-I/O 核（RetryMachine・記録クラス）の単体テスト（#137）
│   ├── fixtures/           # 出典付きのマスク済み HTTP 応答記録
│   └── test_live.py         # 実 API を叩くテスト（環境変数で有効化）
├── docs/
│   ├── README.md        # docs の索引（英語）
│   ├── README-ja.md     # 同（日本語）
│   ├── publish.md       # PyPI への公開手順
│   ├── api.md           # 公開 API の一覧（英語）
│   ├── api-ja.md        # 同（日本語）
│   ├── api-keys.md      # プロバイダーごとの API キーの取得方法（英語）
│   ├── api-keys-ja.md   # 同（日本語）
│   ├── models.md        # モデルの指定方法とプロバイダー一覧（英語）
│   ├── models-ja.md     # 同（日本語）
│   ├── subscription.md  # サブスクの範囲で使う（claude-code / codex / agy）（英語）
│   ├── subscription-ja.md # 同（日本語）
│   ├── tools.md         # ツール呼び出しと thinking（tools=）（英語）
│   ├── tools-ja.md      # 同（日本語）
│   ├── structured.md    # 構造化出力（schema=）（英語）
│   ├── structured-ja.md # 同（日本語）
│   ├── multimodal.md    # 画像入力 images=（英語）
│   ├── multimodal-ja.md # 同（日本語）
│   ├── embeddings.md    # 埋め込みの取得 embed()（英語）
│   ├── embeddings-ja.md # 同（日本語）
│   ├── providers.md     # プロバイダーの追加 register_provider()（英語）
│   ├── providers-ja.md  # 同（日本語）
│   ├── events.md        # イベントリスナーと request_id の参照先（英語）
│   ├── events-ja.md     # 同（日本語）
│   ├── config.md        # 設定リファレンスとリトライの方針（英語）
│   ├── config-ja.md     # 同（日本語）
│   ├── security.md      # セキュリティ上の注意（英語）
│   ├── security-ja.md   # 同（日本語）
│   ├── cache.md         # プロンプトキャッシュの使い方（英語）
│   ├── cache-ja.md      # 同（日本語）
│   ├── io_cache.md      # 応答のローカルキャッシュ（英語）
│   ├── io_cache-ja.md   # 同（日本語）
│   ├── io_logs.md       # 入出力ログ（英語）
│   ├── io_logs-ja.md    # 同（日本語）
│   ├── tutorial.md      # 最初から試すチュートリアル（英語）
│   ├── tutorial-ja.md   # 同（日本語）
│   ├── local_llm-lmstudio.md    # LM Studio の設定（API トークン）と LAN 越しの接続（英語）
│   ├── local_llm-lmstudio-ja.md # 同（日本語）
│   ├── local_llm-ollama.md      # Ollama の設定（キー認証が無い点）と LAN 越しの接続（英語）
│   ├── local_llm-ollama-ja.md   # 同（日本語）
│   ├── local_llm-strata.md      # Strata の設定と LAN 越しの接続（英語）
│   └── local_llm-strata-ja.md   # 同（日本語）
└── examples/                # 使い方のサンプル（コメントは英語。_common.py は共通ヘルパー）
    ├── README.md            # サンプルの一覧（英語）
    └── README-ja.md         # 同（日本語）
```

- インポート名は `llm_ai_api`、配布名（PyPI）は `llm-ai-api`。
- `src` レイアウトを採用する。

## 5. 公開 API 仕様

### 5.1 レイヤー構成

| レイヤー | 役割 | 例 |
|---|---|---|
| 共通インターフェイス | `"プロバイダー:モデル"` を指定して、どのプロバイダーも同じ書き方で使う | `llm("anthropic:claude-opus-5-5").ask("...")` |
| プロバイダーレイヤー | 各 API のチャットを呼び、`ChatResult` を返す | `client.chat(model=..., messages=...)` |
| 生レイヤー | 任意のパスに dict を送り、生の dict / SSE イベントを返す | `client.request("/v1/messages", body)` |

上のレイヤーは下のレイヤーだけを使って実装する（共通インターフェイスは独自に HTTP を送らない）。

### 5.2 共通インターフェイス（`llm.py`）

```python
from llm_ai_api import llm

m = llm(
    "openai:gpt-6-luna",   # "<プロバイダー>:<モデル>"
    system=None,           # 既定のシステムプロンプト
    max_tokens=None,       # 既定の最大出力トークン（指定時のみ送信）
    temperature=None,      # 既定の temperature（指定時のみ送信）
    extra=None,            # 既定の追加ボディ（dict）
    **client_options,      # api_key, base_url, timeout, max_retries, retry_read_timeout,
                           # retry_after_max, headers など → クライアントへ
)

text: str = m.ask("可愛い犬の名前を考えて")              # 一問一答。テキストだけ返す
for piece in m.ask_stream("長い物語を書いて"):         # テキスト差分を順に返す
    print(piece, end="", flush=True)
result: ChatResult = m.chat([{"role": "user", "content": "..."}])  # 詳細が必要なとき
for piece in m.chat_stream([{"role": "user", "content": "..."}]):  # messages を渡すストリーミング
    print(piece, end="", flush=True)

m.provider  # "openai"
m.model     # "gpt-6-luna"
m.client    # 下位の OpenAIClient など（生レイヤーにアクセスできる）
```

- モデル指定文字列は **最初の `:` で分割** する。OpenRouter のモデル名は `/` や `:` を含むため（例: `"openrouter:meta-llama/llama-4:free"` → provider `openrouter`、model `meta-llama/llama-4:free`）。
- プロバイダー名は小文字に正規化する。`claude` は `anthropic` の別名。未知のプロバイダーや `:` がない文字列は `LLMConfigError`。
- `ask()` / `ask_stream()` / `chat()` / `chat_stream()` は、キーワード引数（`system`, `max_tokens`, `temperature`, `extra`）で `llm()` の既定値を呼び出しごとに上書きできる。引数を渡さなければ既定値を使い、**`None` を明示すると、その呼び出しだけ既定値を無効にして送らない**（`llm(..., temperature=0.4).ask("q", temperature=None)` は `temperature` を送らない）。両者を区別するため、これらの引数の既定値は内部のセンチネル `UNSET` で、`None` ではない。`extra` は dict を渡すと既定値と浅くマージし、`None` で既定の `extra` を無効にする。ただし Claude の `max_tokens` は API の必須項目なので、`None` を指定してもライブラリ既定の 16000 が使われる。`llm()` 自体の引数では `None` は「既定値なし」の意味。明示した値でも、5.5 の拒否表に合うキーはプロバイダー層が落としてから送る（`None` で既定を切る処理とは別）。
- `ask()` / `ask_stream()` / `chat()` / `chat_stream()`（と `aask()` / `aask_stream()` / `achat()` / `achat_stream()`）は、キーワード専用の `timeout: Optional[float] = None`（秒）も受け取る。`None`（既定）はクライアントの設定を使い、数値はその呼び出しだけ生レイヤーの `timeout` と同じ意味（`httpx.Timeout(timeout, connect=10.0)`）で上書きする。他の引数と違い `UNSET` は使わない（`llm()` に「既定のタイムアウト」はなく、クライアントの `timeout=` がそれにあたる）。プロバイダーの `chat()` / `stream_chat()` を通って `request()` / `request_stream()` の `timeout=` に渡される。リクエストボディにもキャッシュキーにも含めず、キャッシュヒット時は無視する。**操作ごとのタイムアウトで、合計の期限ではない**（ストリームでは次のデータまでの時間。リトライで延びる）。この引数だけでは、同期コードで合計の期限は保証できない（データが届くたびに待ち時間がリセットされるため、`max_retries=0` でも、特にストリームや少しずつ返る応答では上限がない）。非同期で厳密な期限が必要なときは、`aask_stream()` の呼び出しではなく、ストリームを読み切る処理全体のコルーチンを `asyncio.wait_for()` で包んでもらう（通信は最初の反復で始まるため）。
- `ask()` / `ask_stream()` は **状態を持たない**（会話履歴を保持しない）。文字列または空でない辞書のリスト（messages）を受け取り、リストは `chat()` と同じ system の扱いを使う。非同期版と旧名の別名も同じ入力を受け取る。履歴は呼び出し側で管理する。
- ストリーミングの名前は `ask()` / `chat()` と対になる: `ask_stream(prompt)` は文字列から単一の user メッセージを作るか、渡されたリストを検証して `chat_stream(messages)` に委譲する（`ask()` が `chat()` に委譲するのと同じ）。非同期は `aask_stream()` / `achat_stream()`。旧名 `stream()` / `astream()` は非推奨の別名として残し（`ask_stream()` / `aask_stream()` へ委譲。警告は出さない）、新しいコードや文書では使わない。内部の `stream_chat()`（プロバイダー層）は変えない。
- `ask()` は `ChatResult.text` をそのまま返す。`stop_reason` が `"refusal"` や `"max_tokens"` でも例外にしない（必要なら `chat()` を使って確認してもらう）。`request_id` などが欲しいときは `chat()` を使う（`ask()` の戻り値は文字列のまま）。
- `ask_stream()` / `chat_stream()` が返すイテレータは、呼び出しが返った時点で `request_id` と `retries` を持つ（応答ヘッダーを受信済み）。`aask_stream()` / `achat_stream()` は最初の反復で通信を始めるので、ヘッダー受信後・最初のテキストを返す前に同じ属性が埋まる。埋まる前、またはヘッダーより前に失敗したときは `None` / `0`。
- `LLM` は `close()` とコンテキストマネージャ（`with llm(...) as m:`）に対応する。
- `add_event_listener(event, listener)` / `remove_event_listener(event, listener)` で、リトライや接続失敗などのライフサイクルを受け取る（5.9）。`LLM` と各プロバイダークライアントの両方にある。`m.add_event_listener` と `m.client.add_event_listener` は同じリストで、非同期クライアントもそれを共有する。
- `m.set_config(*, max_retries=UNSET, retry_read_timeout=UNSET, retry_after_max=UNSET) -> None` で、生成後にリトライ設定を変える。渡した引数だけを同期クライアントの属性に設定し、非同期クライアントが作成済みならそちらにも設定する。非同期クライアントを後で作るときは、同期クライアントの現在の値を引き継ぐ。

#### 非同期（async）

```python
async with llm("openai:gpt-6-luna") as m:
    text = await m.aask("可愛い犬の名前を考えて")
    result = await m.achat([{"role": "user", "content": "..."}])
    async for piece in m.aask_stream("長い物語を書いて"):   # await は付けない
        print(piece, end="", flush=True)
    answers = await asyncio.gather(m.aask("A"), m.aask("B"))  # 同じ LLM を共有してよい
```

- `aask()` / `achat()` / `aask_stream()` / `achat_stream()` は同期版と同じ引数・意味（`UNSET` と `None` の区別、`extra` のマージ、キャッシュ・ログ）。新しい公開名は増やさない（`__all__` は変えない）。
- 非同期クライアントは最初の `a*` 呼び出しで内部に作る（`llm()` の時点では作らない）。キャッシュとログのファイル操作は `asyncio.to_thread()` で行う。同期版とキャッシュを共有する（キーと形式が同じ）。このため、カスタムのキャッシュ／ログオブジェクトは非同期経路ではワーカースレッドから呼ばれる（スレッドセーフであること）。非同期クライアントは同期クライアントが生成時に解決した設定（API キー、ベース URL、キャッシュ／ログのオブジェクト）をそのまま使う（生のオプションを再解決しない）。
- 閉じるには `async with` か `await m.aclose()`。`aclose()` は非同期・同期の両クライアントを閉じ、何度呼んでもよい。`close()` は同期クライアントだけを閉じる（従来どおり）。閉じた `LLM` は再利用しない。
- 非同期コード（イベントループの中）で同期版の `ask()` / `chat()` / `ask_stream()` / `chat_stream()` を呼ぶとループ全体が止まる。README・チュートリアルで `a*` を使うよう案内する。
- ストリームの `result`（#136）: `ask_stream()` / `chat_stream()` / `aask_stream()` / `achat_stream()`（旧名も）が返すストリームと、プロバイダー層 `stream_chat()` のイテレータは、読み終えた後の全体を `result: ChatResult | None` で返す。終端イベント（`[DONE]` / `message_stop`）まで正常に読み切るまで、エラー時・途中で close したときは `None`、読み切った後は同じ `ChatResult`（不変）。`text` は差分の連結、`raw` は `{"events": [各イベントの JSON]}`（終端イベント自体は含めない）、`model` / `stop_reason` / `usage` は観測した最後の値（OpenAI 系は最後の `usage`。Anthropic は `message_start` と `message_delta` の usage をフィールド単位で最後の非 None 値にマージ）。usage が来なければ `None`（推測しない）。`request_id` / `retries` はストリームのもの、`latency` は終端までの秒（キャッシュ再生では `None`）。結果は形式ごとのアキュムレータ（`_http._StreamAccumulator` のサブクラス。`openai.py` / `anthropic.py`）が作り、同期は `_TaggedIter.result`、非同期は `_AsyncChunks.result`、LLM 層は下位へ委譲する。新しい公開名は増やさない（属性の追加のみ）。ストリームは最後の反復（`StopIteration`）まで読まないと終端に届かない。アキュムレータが保持するテキスト（UTF-8 バイト長）とイベント JSON（`json.dumps(..., ensure_ascii=False)` の UTF-8 バイト長）の合計には上限 `_StreamAccumulator.max_retained_bytes`（16 MiB）があり、超えた場合は蓄積を解放してそれ以上は集めず、`result` は `None` のままになる（中途半端な結果を返さない。配信は続ける）。
- `aask_stream()` / `achat_stream()` は最初の反復で通信を始めるので、接続エラーや HTTP エラーも最初の反復で出る（同期版 `ask_stream()` / `chat_stream()` は呼び出し時）。途中でやめるときは `await stream.aclose()` を呼ぶ。キャンセルされたストリームはレスポンスを閉じ、キャッシュ・ログに残さない。閉じずに捨てられた `_AsyncEventStream` は、最後の手段として `__del__` から生成時のイベントループに `resp.aclose()` を予約する（ループがなければ `ResourceWarning`）。この回収経路は `stream_end` を出さない（await できないため）。`request_id` はヘッダー受信後にイテレータへ入る（5.9）。
- イベントループをまたいで使わない。`asyncio.run()` ごとに新しい `llm()` を作る。
- 構造化出力（#60）: `chat()` / `achat()` はキーワード専用の `schema=None` を受け取る。dict は JSON Schema として無加工で送信し、`model_json_schema()` と `model_validate_json()` を持つモデルクラスは strict 用に正規化（object の `additionalProperties=False`、全プロパティ required 化、任意項目の nullable 化、プロパティの `default` 除去）して送信し、応答を検証する。成功時は `ChatResult.parsed` に値を入れる。プロバイダー差分（OpenAI 系は `response_format`、Anthropic は `output_config.format`）は LLM 層（`_structured.py`）で `extra` に注入し、利用者の `extra` が最後に勝つ。拒否・未完了・JSON/検証失敗は `StructuredOutputError`（コードは `output_refused` / `output_incomplete` / `invalid_structured_output`）、不正な schema 引数や循環または過度に深いモデルスキーマは `LLMConfigError(code="invalid_schema")`。循環と深さは正規化対象外のキーワードを含むスキーマ全体で検査し、メッセージで区別する。`ask` 系・ストリーミング系は対応しない。利用者向けの説明は docs/structured.md / structured-ja.md。
- ツール呼び出し（#135）: `chat()` / `achat()` はキーワード専用の `tools=None` を受け取る（`ask` 系にはない）。要素は `name`（必須）/ `description` / `parameters` だけの dict で、`_tools.py` の `interpret_tools()` が検証・正規化し（不正は `LLMConfigError(code="invalid_tools")`）、`inject_tools_extra()` がプロバイダー形式（OpenAI 系は `{"type": "function", "function": {...}}`、Anthropic は `{"name", "description", "input_schema"}`）に写して `extra` に入れる。利用者の `extra["tools"]` が勝つ。空リストは送らない。`LLM.tool_results(outputs)` は `(call_or_id, output[, is_error])` の列から、Anthropic は 1 つの user メッセージの `tool_result` ブロック、OpenAI 系は `role: "tool"` のメッセージ列を作る（`output` が文字列以外なら JSON 化、id が None なら id を書かない、`is_error` は Anthropic だけで True のときのみで bool 以外は `invalid_tools`、空の列は `invalid_tools`）。`schema=` と併用したとき、結果の `tool_calls` が空でなければ構造化出力の検証を行わず返す（`parsed` は None）。抽出は `openai.py` の `_derive_openai()` と `anthropic.py` の `_derive_anthropic()`（読み取り専用）。ストリーミングは対象外で、`stream.result` の新フィールドは既定値のまま。利用者向けの説明は docs/tools.md / tools-ja.md。
- ローカルプロバイダー（#73 / #74 / #75）: `lmstudio` / `ollama` / `strata` は OpenAI 互換のローカルサーバー向けで、`OpenAICompatClient` の薄いサブクラスとして実装する（各社のネイティブ API は対象外）。API キーは任意: `BaseClient` / `_AsyncBaseClient` のクラス属性 `api_key_default`（既定 None）を、この3プロバイダーだけが設定し、キー解決は「明示引数 → 環境変数 → `api_key_default` → `missing_api_key` エラー」の順。接続先は `LMSTUDIO_BASE_URL` / `OLLAMA_BASE_URL` / `STRATA_BASE_URL` で変更できる。`max_tokens_field` 等は上書きしない（`max_tokens` のまま）。Strata の既定 URL は Strata 本体が共有オフで待ち受けるポートと同じ `http://127.0.0.1:47831/v1`（同じマシンからなら無設定でつながる）。LAN 越し（共有オンでポート `47832`）は `STRATA_BASE_URL` の指定が必須で、既定値ではつながらない。LM Studio は「Require Authentication」（0.4.0 以降。LM Studio 側は既定でオフ）がオンの構成だと API トークンが必要で、その状態で既定の仮キー `lm-studio` を送ると 401 になる。Ollama のローカルサーバーはキーを一切チェックしない（認証をオンにする機能が無い）。既定の接続は固定ポートの平文 HTTP で、サーバーの真正性は確認しない（同じポートで別プロセスが待ち受けるとプロンプトを受け取れる）。共有マシンでの注意と、機密情報を扱う場合の対策（単一ユーザーのマシンで使う、TLS 終端プロキシ経由で HTTPS 接続する。トークンや認証付きプロキシは接続先の真正性を確認しない）は docs に書く（#88）。利用者向けの説明は docs/local_llm-lmstudio.md / -ja.md、docs/local_llm-ollama.md / -ja.md、docs/local_llm-strata.md / -ja.md。
- 画像入力（#58）: `ask()` / `ask_stream()` / `aask()` / `aask_stream()`（旧名 `stream()` / `astream()` も）はキーワード専用の `images=None` を受け取る（`chat()` 系にはない。新しい公開名は増やさない）。要素はファイルのパス（`str` / `os.PathLike`）、画像の `bytes`、`http(s)://` で始まる URL 文字列で、リストで渡す。`None` または空なら従来と完全に同じ（content は文字列、キャッシュキーも不変）。非空なら user メッセージの content を `[{"type": "text", ...}, 画像パート...]`（指定順）にする。形式は LLM 層（`_media.py`）で組み立て、プロバイダー層・生レイヤーは無変換: OpenAI 系（`openai` / `openrouter` / `google` / `grok` / `muse`）は `image_url`（data URL または URL）、Anthropic は `image` の `source`（`base64` または `url`）。media type は先頭バイトのシグネチャ（PNG / JPEG / GIF / WEBP）、だめなら拡張子で判定し、不明・読めないファイル・リストでない `images`・不正な要素・文字列でない prompt（messages のリスト）との併用は `LLMConfigError(code="invalid_media")`。独自の件数・サイズ上限は設けない（意図的。#88。巨大なファイルはメモリを圧迫しうるので、アプリ側でサイズを確認し、信頼できないパスやアップロードをそのまま渡さないこと）。非同期はファイル読み込みだけ `asyncio.to_thread()` で行い、`aask_stream()` は引数の形を呼び出し時に検査して、ファイルは最初の反復で読む。利用者向けの説明は docs/multimodal.md / multimodal-ja.md。
- 音声の文字起こし（#58）: `LLM.transcribe(file, *, extra=None, timeout=None) -> str` / `atranscribe()`。`file` はパス（`str` / `os.PathLike`）または音声の `bytes`。**OpenAI のみ**で、他のプロバイダーは通信せずに `LLMConfigError(code="unsupported_modality")`。`/audio/transcriptions` へ multipart で送る（`model`、`response_format="json"`、ファイル `file`）。`extra` はフォームフィールドに展開する（スカラーは文字列化、bool は `true` / `false`、リスト・タプルは `キー[]` の繰り返し、`None` は省略、展開できない値は `invalid_media`）。形式は `_media.py` でシグネチャ（WAV / MP3 / FLAC / OGG / WEBM / M4A）→ 拡張子の順に判定し、パスはファイル名をそのまま、`bytes` は `audio.<拡張子>` を送る。判定不能・読めない・型違いは `invalid_media`。応答の `text`（文字列でなければ `invalid_json_response`）を返す。`chat()` の仕組みを通さず `client.request()` を直接使うため、キャッシュ・入出力ログ・singleflight の対象外（イベントは生レイヤーのもの）。非同期はファイル読み込みだけ `asyncio.to_thread()`。生レイヤーの `request()` は `files={フィールド名: (ファイル名, bytes, media_type)}` と `form_data=[(名前, 値), ...]` を受け取れる（同期・非同期とも。指定時は `body` が `None` でなければ `LLMConfigError(code="invalid_option")`。JSON の `Content-Type` は付けず httpx が boundary 付きで付ける。リトライごとに作り直す）。利用者向けの説明は docs/multimodal.md / multimodal-ja.md。
- 埋め込み（#156）: `LLM.embed(input, *, dimensions=None, extra=None, timeout=None) -> EmbeddingResult` / `aembed()`。`input` は文字列または空でない文字列のシーケンス。`client.request("/embeddings", body)` を 1 回だけ呼ぶ（自動分割しない）。ボディは `model` / `input` と、指定時だけ `dimensions`。`extra` が最後に勝つ。`llm()` の既定値（`system` / `extra` など）はチャット用なので使わない。`EmbeddingResult` は `embeddings`（入力順）/ `model` / `usage` / `raw` と、先頭を返すプロパティ `embedding`。`index` 順に並べ（無ければ並び順）、件数違い・`index` の重複や範囲外・次元の不揃い・有限の数値でない要素（base64 を含む）は `LLMError(code="invalid_json_response")`。期待する件数は送信前に確定する（`extra` のリストは呼び出し元と共有しているため）。引数の誤りは `LLMConfigError(code="invalid_option")`。クラス属性 `supports_embeddings`（既定 True、Anthropic 形式は False）で判定し、False なら通信せずに `unsupported_modality`。`grok` / `muse` / `strata` は `/embeddings` の有無が未確認だが、止めずに送る。正規化・類似度計算・検索文と文書の区別の共通化はしない。キャッシュ・入出力ログの対象外。利用者向けの説明は docs/embeddings.md / embeddings-ja.md。
- サブスク用のプロバイダー（#162）: `claude-code` / `codex` / `agy` は、公式コマンドを `subprocess` で 1 回ずつ起動する（`_cli.py`）。API キーは使わない。利用者向けの説明は docs/subscription.md / subscription-ja.md。
  - 構成: `CLIClient` / `_AsyncCLIClient` が `BaseClient` / `_AsyncBaseClient` のキャッシュ・ログ・イベント・singleflight を再利用し、コマンドごとの違い（引数、ログイン確認、出力の読み取り）は `_Command` のサブクラスに置いて、クラス属性 `cli` で宣言する（`_make_async()` が写す）。クラスは公開しない。新しい公開名は増やさない。
  - モデル名は `--model=` にそのまま渡す。`default` のときだけ付けない（デフォルトモデルをライブラリは持たない）。
  - 安全: 空の一時フォルダで動かし、ツールと個人の設定を外す（`agy` は拒否設定だけ）。API の料金につながる環境変数（`API_VARIABLES`）は渡さない。`claude` / `codex` は呼び出しごとにログインの種類を調べ、サブスクでなければ中止する。これらの制限を緩める変更はしない。コマンドのオプションを変えるときは、実際のコマンドで動作を確かめる。
  - `max_tokens` / `temperature` とリトライ・接続設定は無視する。`api_key` / `base_url` / `headers` / `transport`、`extra`（`schema=` / `tools=` を含む）、テキスト以外の content、`tool` ロール、生レイヤーは `unsupported_option`。`models()` / `embed()` / `transcribe()` は宣言属性により従来のコードで拒否する。
  - 履歴は JSON にして 1 つのプロンプトで送る。ストリームは完成した答えを 1 チャンクで返し、キャッシュとログでは `chat()` と同じ扱い。
  - `timeout` は呼び出し全体（ログイン確認を含む）の期限。期限切れ、キャンセル、Ctrl-C ではプロセスグループごと終了させる。非同期はワーカースレッドで待つ。リトライはしない。HTTP のイベントは出さない。
- プロバイダーの追加 `register_provider()`（#141）: 組み込みも含め、すべてのプロバイダーは内部モジュール `_providers.py` のレジストリ（名前 → 同期・非同期クラスの組、別名、ロック）から引く。`llm.py` に固定の辞書は無い（`_PROVIDER_PAIRS` / `_PROVIDERS` / `_ASYNC_PROVIDERS` はレジストリを読むだけの読み取り専用ビューで、旧名を残している）。公開名は `register_provider()` だけ（`__init__.py` から公開）。登録はプロセス全体に効くので、起動時に呼ぶ。戻り値は `None`。一覧・削除の公開 API は作らない。
  - 引数（キーワード専用、`name` のみ位置引数）: `base_url`（必須）、`api_format`（`"openai"`（既定）/ `"anthropic"`）、`api_key_env`（文字列または文字列の列。先頭が優先、残りは `api_key_env_fallbacks`）、`base_url_env`、`api_key_default`、`api_key_required`（既定 True。False ならキーなしでも生成できる）、`auth_header` / `auth_scheme`（既定は `openai` が `Authorization` / `Bearer`、`anthropic` が `x-api-key` / スキームなし。スキームが空文字ならキーだけを値にする。キーが空ならヘッダーを付けない）、`headers`（固定ヘッダー。呼び出し側の `headers=` が上書きする。認証ヘッダーは固定ヘッダーより優先）、`max_tokens_field`（既定 `max_tokens`）と `stream_include_usage`（既定 False）（どちらも `openai` 形式だけ。`anthropic` 形式で指定すると `invalid_provider`）、`models`（既定 True。False なら `models()` は `unsupported_models`）、`aliases`（`claude` と同じ仕組み）、`replace`（既定 False）。
  - 宣言で済むのは、URL・環境変数・キー要否・認証ヘッダー・`max_tokens` の名前・usage・固定ヘッダーだけが違う OpenAI 互換と Anthropic 互換。独自のボディ形式・SSE・応答パースを持つ API は `api_format` の列挙を増やして組み込みとして足す。利用者がクラス・パーサー関数を渡す仕組みは作らない。入れない認証: クエリパラメータのキー、署名（SigV4 等）、OAuth の更新。
  - 検証と衝突（すべて `LLMConfigError`）: 名前と別名は `^[a-z][a-z0-9_-]{0,31}$`。`base_url` なし・`api_format` が未知・型の誤り・形式専用項目の混在・ヘッダー名や値の不正は `invalid_provider`。組み込みの名前・別名との衝突は `replace=True` でも `provider_exists`。自作名の衝突は `replace=False` で `provider_exists`。`replace=True` が差し替えられるのは、自分と同じ名前で登録済みの自作定義だけ（他の自作定義の名前・別名は奪えない）。差し替えると古い別名は消える。登録と参照はロックで保護し、登録単位で原子的に反映する。エラーメッセージに `base_url` は出さない。`base_url` のスキームは制限しない（5.3 と同じ）。未登録の名前は従来どおり `unknown_provider`（`supported` 欄に登録名と別名が並ぶ）。
  - 宣言は `BaseClient` / `_AsyncBaseClient` のクラス属性: `provider` / `default_base_url` / `api_key_env` / `api_key_env_fallbacks` / `base_url_env` / `api_key_default` / `api_key_optional` に加え、`api_format` / `auth_header` / `auth_scheme` / `fixed_headers` / `header_options` / `supports_models` / `supports_audio` / `supports_embeddings` / `models_style` / `rules_provider`、OpenAI 互換の `max_tokens_field` / `stream_include_usage`。非同期クラスはこれらを同期クラスから `_make_async()` が自動生成する（1 回の登録で両方できる。属性を二重に書かない）。`LLM` は生成時のクラスを持ち続けるので、後からの `replace=True` の影響を受けない。
  - 名前の分岐は属性参照に置き換えた: `models()`（`supports_models` / `models_style`。`ModelPages` は生成済みクライアントの属性を見る。作成済みの `LLM` は後からの `replace=True` の影響を受けない）、画像と構造化出力（`api_format`）、`transcribe()`（`supports_audio`。v1 は組み込みの `openai` だけが True）。OpenRouter の `app_url` / `app_name` は内部用の宣言 `header_options`（コンストラクタ引数名とヘッダー名の組）で、基底クラスが処理する。登録からは指定できない。
  - 拒否表（`_model_params.py`）は組み込み分だけで、登録プロバイダーには当てない。例外は `api_format="anthropic"` の登録で、`rules_provider` 属性（`"anthropic"`）経由でバージョン依存のルール（モデル名に依存しない `temperature` / `top_p` / `top_k`）が同じ `anthropic-version` のときに当たる。`models.py` の定数は変えない。キャッシュキーはプロバイダー名を含むので、登録名ごとに独立する。固定ヘッダーは空でないときだけキャッシュキーの文脈（`fixed_headers`）に入る（`replace=True` で固定ヘッダーだけ変えても古い応答に当たらないため。組み込みは空なのでキーは変わらない）。
  - やらないこと: entry points 等の自動検出、環境変数・設定ファイルからの登録、組み込みの上書き、登録時の疎通確認、動的な登録解除、カスタムの拒否表、`transcribe()` の自動対応。利用者向けの説明は docs/providers.md / providers-ja.md。
- 実装は `_async_http.py` / `_async_clients.py`（内部専用）。ボディ生成とパースは同期版の関数を共用する。`_async_clients.py` には非同期の基底クラス（`_AsyncOpenAICompatClient` / `_AsyncAnthropicClient`）だけを置き、組み込みの `_AsyncOpenAIClient` などは `_providers.py` が生成して、旧名の import は `_async_clients` のモジュール `__getattr__` が解決する。ストリームは async generator ではなく `__anext__` / `aclose` を持つ通常のクラスで組む（generator の `finally` で `await` しないため）。Python 3.10 互換のため `asyncio.TaskGroup` / `asyncio.timeout`（3.11+）は使わない。

- `models(*, raw=False, timeout=None)` / `amodels()` は設定済みクライアントの生リクエストでプロバイダーのモデル一覧を全ページ取得する。`raw=True` では生のモデル辞書を返し、キャッシュ・入出力ログは使わない。OpenRouter は API キーなしでもクライアント生成・一覧取得できる。

### 5.2.1 モデル定数（`models.py`）

```python
from llm_ai_api import llm, models

m = llm(models.OPENAI_GPT6_LUNA)              # "openai:gpt-6-luna"
m = llm(models.ANTHROPIC_CLAUDE_OPUS_5_5)     # "anthropic:claude-opus-5-5"
m = llm(models.OPENROUTER_OPENAI_GPT6_SOL)    # "openrouter:openai/gpt-6-sol"
```

- 値は `llm()` にそのまま渡せる `"プロバイダー:モデル"` 形式の文字列（`str`）。専用の型は作らない。
- 命名規則: `<プロバイダー>_<モデル名>`。モデル名は大文字にして `-` と `.` を `_` に置き換える（`gpt-6.1-sol` → `OPENAI_GPT6_1_SOL`）。OpenRouter は `OPENROUTER_<ベンダー>_<モデル名>`。
- 追加・更新するときは、必ず公式の一覧で実在を確認する（OpenRouter: `https://openrouter.ai/api/v1/models`、OpenAI: `GET /v1/models`、Anthropic: `GET /v1/models`）。推測で書かない。
- 古くなったモデルを削除すると利用者のコードが壊れるため、定数は原則として消さない（API 側で廃止されたものだけ削除する）。
- `OPENAI_*` は OpenAI 直接のモデル ID（OpenRouter の `openai/` 付き ID から接頭辞を除いたもの）。直接 API での実在は、公開一覧がないため API キーで `GET /v1/models` を叩いて確認すること。

### 5.3 クライアント

```python
from llm_ai_api import OpenAIClient, OpenRouterClient, AnthropicClient

client = AnthropicClient(
    api_key=None,          # None なら環境変数 ANTHROPIC_API_KEY
    base_url=None,         # None なら環境変数 ANTHROPIC_BASE_URL、なければ既定値
    timeout=600.0,         # 秒
    max_retries=2,
    headers=None,          # 追加ヘッダー（dict）
    retry_read_timeout=False,  # True で読み取りタイムアウトもリトライ（6 章を参照）
    retry_after_max=60.0,  # retry-after に従って待つ秒数の上限（0 以上の有限の数）
    cache=CACHE_NOT_SET,   # 応答キャッシュ（未指定ならグローバル設定。5.7 を参照）
    log=LOG_NOT_SET,       # 入出力ログ（未指定ならグローバル設定。5.8 を参照）
    connection=None,       # 接続設定（dict。未指定ならグローバル設定。5.3.1 を参照）
    anthropic_version="2026-10-21",  # AnthropicClient のみ
)
```

- `OpenRouterClient` は追加で `app_url`（→ `HTTP-Referer`）、`app_name`（→ `X-Title`）を受け取れる。
- API キーが見つからない場合は、リクエスト時ではなく **クライアント生成時** に `LLMConfigError` を送出する。
- API キーを `repr()` やログ、例外メッセージに含めない。`repr()` に出す `base_url` は、userinfo（`user:pass@`）を `***` に置き換え、クエリ文字列とフラグメントを除いてマスクする。
- `base_url`（と対応する環境変数）にスキームやホストの制限はない。平文 HTTP の外部ホストにも API キーと本文を送る（ローカルプロキシやゲートウェイのための柔軟性）。信頼できる値だけを渡し、利用者入力をそのまま渡さない。ホスト系 API では HTTPS を推奨する。これは意図的な設計で、警告はドキュメントに書く（#88）。
- クライアントは内部に `httpx.Client` を 1 つ持って再利用する。`close()` とコンテキストマネージャに対応する。

環境変数:

| 変数 | 用途 |
|---|---|
| `OPENAI_API_KEY` / `OPENAI_BASE_URL` | OpenAI |
| `OPENROUTER_API_KEY` / `OPENROUTER_BASE_URL` | OpenRouter |
| `GEMINI_API_KEY`（なければ `GOOGLE_API_KEY`） / `GOOGLE_BASE_URL` | Google Gemini |
| `ANTHROPIC_API_KEY` / `ANTHROPIC_BASE_URL` | Anthropic |

### 5.3.1 接続設定（`_connection.py`）

本番の同時実行数やネットワーク要件に合わせるための設定。httpx の型は公開 API に出さない（数値・bool・パス・URL 文字列だけを受け付ける）。

- 全体設定は `set_connection()`（公開 API）。**置き換え式**で、引数なしで呼ぶと既定に戻る（`set_cache()` と同型）。現在の実効値は `get_connection()` が返す。
- インスタンスごとに変えたいときは `llm()` と各クライアントの `connection=` に dict を渡し、キー単位で全体設定を上書きする。値に `None` を指定したキーはライブラリ既定に戻る。
- キーは7つ: `max_connections`（int ≥ 1、既定 100）、`max_keepalive_connections`（int ≥ 0、既定 20）、`keepalive_expiry`（秒 ≥ 0、既定 5.0）、`connect_timeout`（秒 > 0、既定 10.0）、`verify`（bool または CA ファイル/ディレクトリのパス、既定 True）、`cert`（パスまたは (証明書, 鍵) の組、既定なし）、`proxy`（http/https の URL、既定なし）。http2 と socks は追加の依存が必要なため対象外。
- 解決は**生成時に1回だけ**（`set_cache()` / `set_log()` と同じ）。後から `set_connection()` を呼んでも既存のクライアントは変わらない。非同期クライアントは同期クライアントの解決済みの値をそのまま引き継ぐ。生成後の変更は用意しない（変えたい場合は新しい `llm()` を作る）。
- 同期と非同期で接続プールは別々で、上限もそれぞれに効く。
- `transport` を渡したときは検証だけを行い、httpx には適用しない（テスト用 transport がプロキシ等で迂回されるのを防ぐ）。警告も出さない。
- 検証は生成時と `set_connection()` で行い、違反は `LLMConfigError`（`code="invalid_connection"`）。proxy の URL に認証情報が含まれていても、エラーメッセージや `repr` には出さない（userinfo はマスクする）。
- TLS は httpx 0.28 で非推奨の `verify=<文字列>` を使わず、`ssl` で `SSLContext` を組み立てて渡す（CA パスは `create_default_context(cafile=/capath=)`、クライアント証明書は `load_cert_chain`）。

### 5.4 生レイヤー

```python
resp: dict = client.request(path, body, *, method="POST", headers=None, timeout=None)
events: Iterator[SSEEvent] = client.request_stream(path, body, *, headers=None, timeout=None)
```

- `body` は一切加工せずに JSON 化して送る。
- `SSEEvent` は `event: str | None`, `data: str`（生文字列）, `json() -> dict` を持つ。
- `request()` の戻り値はボディの dict のまま（ヘッダーは含めない）。`request_id` は `response` イベントで取る。`request_stream()` の戻り値は、返った時点で `request_id` と `retries` を属性に持つ。

### 5.5 プロバイダーレイヤー（チャット）

```python
result = client.chat(
    model="...",
    messages=[{"role": "system", "content": "..."}, {"role": "user", "content": "..."}],
    max_tokens=None,       # 指定時のみ送信（Anthropic のみ未指定時 16000 を補う）
    temperature=None,      # 指定時のみ送信。拒否表に合うモデルでは送らない（下記）
    extra=None,            # dict。ボディにマージしたあと、拒否表のキーは落とす
    timeout=None,          # 秒。None ならクライアントの設定。この呼び出しだけ上書き（ボディには入れない）
)
for chunk in client.stream_chat(model=..., messages=..., ...):
    print(chunk.text, end="")  # テキスト差分
```

メッセージ形式と、ライブラリが行う変換はこれだけです:

| 項目 | OpenAI | OpenRouter | Google | Anthropic |
|---|---|---|---|---|
| `role: system` | そのまま送信 | そのまま送信 | そのまま送信 | messages から取り出して連結し、トップレベル `system` に設定 |
| `max_tokens` | `max_completion_tokens` として送信 | `max_tokens` として送信 | `max_tokens` として送信 | `max_tokens`（必須。未指定時 16000） |
| `content` | 文字列またはパーツ配列をそのまま | 同左 | 同左 | 同左（Claude 形式のブロック配列をそのまま） |
| ストリーミング | `stream: true` と `stream_options: {"include_usage": true}` を付与 | `stream: true` | `stream: true` | `stream: true` |
| 拒否パラメータ | `_model_params.py` の表に合うモデルだけ、`extra` の後に落とす | 落とさない | 落とさない | 送る `anthropic-version` が `2026-10-21` のとき全モデルで `temperature` / `top_p` / `top_k` を落とす。別の値では落とさない |

- 落とす処理は同期の `_build_body` の最後（`extra` のマージ後）だけ。非同期クライアントは同じ `_build_body` を呼ぶ。判定に使うモデル ID は、マージ後のボディの `model` が文字列ならそれ、そうでなければ `chat()` に渡した `model`。一致したルールの `drop` は和集合で消し、入力の dict は変更しない。警告は出さない。オフにする引数はない。Anthropic のバージョンは、送るヘッダー `anthropic-version` の値（`anthropic_version=`。`headers` に同じキーがあればそれが上書きする）。
- OpenAI の表（2026-10-31 に公式ページで確認。出典 URL は `_model_params.py` のコメント）: `gpt-6-astra` と `gpt-6.1-sol` は `temperature` / `top_p` / `logprobs` / `top_logprobs`。`gpt-5` / `gpt-5-mini` / `gpt-5-nano` とその日付スナップショット（`gpt-5-2025-08-07`、`gpt-5-mini-2025-08-07`、`gpt-5-nano-2025-08-07`）は `temperature` / `top_p` / `logprobs`。`o3` / `o3-2025-04-16` / `o4-mini` / `o4-mini-2025-04-16` は `stop`。`reasoning_effort` が `"none"` のときだけ温度を受け付けるモデル（`gpt-6-luna`、`gpt-5.2` など）は、常時落とすと正当なリクエストを壊すので表に入れない。
- 値の注入（`temperature` を 1 にする、`reasoning_effort` を足す、など）はしない。必須の補完は今までどおり Claude の `max_tokens` と、OpenAI ストリームの `stream_options` だけ。
- Google は OpenAI 互換エンドポイントを使うため、OpenAI 系の共通実装（`OpenAICompatClient`）を継承する。Google が互換エンドポイントを変更・廃止した場合は、ネイティブ API（`:generateContent`、`contents[]` / `systemInstruction` / `generationConfig.maxOutputTokens`）に切り替える。切り替えても `llm("google:...")` の使い方は変えない。
- Google の `max_tokens` と `stream_options` の扱いは、実際の API で未確認（ライブテストで確かめる）。

- 画像などのマルチモーダル content は **プロバイダー間で変換しない**。各プロバイダーの形式で渡してもらう。
- 共通インターフェイスの `system=` 引数は、先頭に `{"role": "system", ...}` を追加することで実現する（変換は上表のとおりプロバイダーレイヤーで行う）。

### 5.6 戻り値

```python
@dataclass
class ChatResult:
    text: str                 # テキスト部分を連結したもの
    model: str | None
    stop_reason: str | None   # 生の値（OpenAI: finish_reason / Claude: stop_reason）
    usage: Usage | None       # input_tokens, output_tokens に加え、取れた場合は cache_read_tokens / cache_creation_tokens / reasoning_tokens（省略は None）
    raw: dict                 # レスポンス JSON 全体
    request_id: str | None    # x-request-id または request-id。無ければ None
    latency: float | None     # 秒。呼び出し開始からボディ読了まで（リトライの待ちを含む）
    retries: int              # この応答の前に行ったリトライ回数（初回成功は 0）
    parsed: Any               # schema= の検証済みの値（なければ None）
    tool_calls: list[ToolCall]  # 応答から抽出したツール呼び出し（なければ空）
    thinking: str | None      # 推論テキスト（文字列。なければ None）
    message: dict | None      # 各社形式の assistant メッセージ（raw の写し。履歴にそのまま足す）

@dataclass
class ToolCall:
    id: str | None            # 無ければ None（作り出さない）
    name: str
    arguments: dict | None    # パース済み。できなければ None（例外にしない）
    arguments_raw: str        # 生の JSON 文字列
    type: str                 # 生の値（"function" / "custom" / "tool_use" など）
    raw: dict                 # 元の要素

@dataclass
class ChatChunk:
    text: str                 # このイベントのテキスト差分（なければ ""）
    raw: dict                 # イベント JSON
    request_id: str | None    # その呼び出しの request_id（全チャンクで同じ）
```

- `request_id` は応答ヘッダーの `x-request-id`（OpenAI 系）または `request-id`（Anthropic）。どちらも無ければ `None`。`raw` は従来どおりボディだけで、ヘッダーは入れない。
- `latency` の単位は秒（`float`）。計測はリスナーを呼ぶ前に確定する。ストリームでは `ChatResult` が無いので、ヘッダーまでの時間は `response` イベントの `latency`、終端までの時間は `stream_end` の `latency`（5.9）。
- `retries` は、成功または最終失敗の前に実行したリトライの回数。最初の試行で終われば 0。
- キャッシュヒット時の `request_id` / `latency` / `retries` は、保存してあった元の呼び出しの値（今回の待ち時間ではない）。このフィールドが無かった頃の行は `None` / `None` / `0` として読む。
- テキスト抽出:
  - OpenAI / OpenRouter: `choices[0].message.content`（`None` は `""` とする）
  - Anthropic: `content` のうち `type == "text"` のブロックの `text` を連結。`thinking` などその他のブロックは `text` には含めず、`thinking` / `tool_calls` に抽出する（`raw` / `message` にも残る）。`type == "tool_use"` だけを `tool_calls` にし、`server_tool_use` / `redacted_thinking` は含めない。
- `stop_reason` は正規化しない（生の値を返す）。Claude の `"refusal"` なども例外にせず、そのまま返す。
- `usage` の対応: OpenAI 系は `prompt_tokens` → `input_tokens`、`completion_tokens` → `output_tokens`、`prompt_tokens_details.cached_tokens` → `cache_read_tokens`、`completion_tokens_details.reasoning_tokens` → `reasoning_tokens`。Anthropic は `input_tokens` / `output_tokens` に加え、`cache_read_input_tokens` → `cache_read_tokens`、`cache_creation_input_tokens` → `cache_creation_tokens`。取れない項目は `None`（明示的なゼロは `0`）。値の型が `int` 以外（`bool`・`float`・文字列など）の項目も `None` とする。`input_tokens` / `output_tokens` はプロバイダーの値をそのまま使い（意味はプロバイダーにより異なり、Anthropic の `input_tokens` はキャッシュ分を含まない）、キャッシュ分の足し引きや欠落値の推定、金額計算はしない。

### 5.7 キャッシュ（`cache.py`）

- キャッシュ有効時、同一プロセス内の同じキャッシュキーを持つ非ストリーミングチャットは同期・非同期をまたいで直列化し、待機後にキャッシュを再確認する。先行の失敗や保存失敗時は待機側が自分で実行する。ストリームと生リクエストは対象外。待機時間は操作ごとの timeout に含まれない。

- **既定はオフ**。有効にすると、同じリクエストへの 2 回目以降は API を呼ばず、保存済みの結果を返す。
- グローバル設定: `set_cache(cache)` / `get_cache()`。`set_cache(None)` でオフに戻す（環境変数より優先）。環境変数 `LLM_AI_API_CACHE_DIR` にディレクトリを指定すると、`set_cache()` を呼ばなくても `<dir>/cache.db` でオンになる。
- インスタンスごとの設定: `llm(..., cache=...)` と各クライアントの `cache=...`。値は `True`（既定ファイル `llm_ai_api_cache.db`）、パス（`str` / `os.PathLike`）、`SQLiteCache`（同等のオブジェクトも可。インターフェイスは `get(key) -> ChatResult | None` と `put(key, provider, result)`）、`False` / `None`（このインスタンスだけオフ）。引数を渡さなければグローバル設定に従う（内部のセンチネル `CACHE_NOT_SET`）。
- **キー**: `HMAC-SHA256("{provider}:{model}>>>{input}")`。HMAC の鍵は API キーから `scrypt`（固定ソルト `llm-ai-api:cache-key:v2`、API キーごとにメモ化）で導出する。旧形式（API キーを含む sha256）とはキーが変わるため、既存のエントリはヒットしなくなる。`input` は、リクエストボディと、応答に影響するクライアント設定（`base_url`、追加ヘッダー、Anthropic の `anthropic_version`、`register_provider()` の固定ヘッダー（空でないときだけ））の正規化 JSON（`sort_keys=True`）。ボディは拒否パラメータを落としたあと（送ったもの）を使う。落とされるキーだけが違うリクエストは同じキーになる。ストリームかどうかはボディの `stream` で区別される。API キーはキャッシュキーのHMAC鍵と暗号鍵の導出にだけ使い、平文では保存しない。API キーが違うクライアント同士はキャッシュを共有しない。
- **値**: `ChatResult`（text / model / stop_reason / usage / raw / request_id / latency / retries）を JSON にして、API キーから導出した鍵で暗号化し、SQLite のテーブル `llm_cache` に入れる。ストリームは `raw["events"]` に SSE イベントの一覧を入れた `ChatResult` として保存し、そのときの `request_id` / `retries` と、終端までの `latency`（秒）も一緒に入れる。古い行にこれらのキーが無くても読める。
- **暗号**: 標準ライブラリだけで組む（`scrypt` による鍵導出、HMAC-SHA256 のカウンターモード、HMAC による改ざん検出）。平文のまま置かないための保護で、API キーの管理に代わるものではない。鍵は API キーから作るので、API キーを持つ人はキャッシュを読める。MAC にはキャッシュキーも含め（別の行への暗号文の差し替えを検出する）、`secret` を渡して読むときは暗号化形式以外（平文の値）を受け付けない。`secret` を渡さない場合（API キーのないプロバイダーなど）は、固定の既定シークレット（`cache._NO_KEY_SECRET`）で暗号化する（平文では保存しない。導出にはファイルごとのランダムなソルトが混ざる。既定シークレットは公開されているので保護は弱い）。`cache_key()` も `api_key=None` のときは同じ既定シークレットで導出する。`secret` なしの `get()` は、暗号化された行を既定シークレットで復号し、以前のバージョンが書いた平文（`_PLAIN`）の行も後方互換のため読める。
- キャッシュファイルは、自分で `os.open(..., O_CREAT | O_EXCL, 0o600)` して作ってから SQLite に開かせる（作成の瞬間から `0600`。umask が緩くても一時的に他人が読める状態を作らない。親ディレクトリを作る場合は `0700`）。POSIX では既存の本体と `-wal` / `-shm` を `lstat` で確認し、シンボリックリンクはスキップする。それ以外でグループ・その他のアクセス権があれば `0600` にする（失敗時はパスごとに最大1回警告して続行）。Windows では Unix 権限を調べず OS のアクセス制御に任せる。
- 接続を開くたびに `PRAGMA journal_mode=WAL` を設定する（複数プロセスでの書き込みロックの待ちを減らすため）。失敗したとき（読み取り専用、NFS など）は黙って既定のモードのまま続ける。新規の `-wal` / `-shm` ファイルの権限は SQLite が本体ファイルから引き継ぐ。
- 暗号・復号の XOR は整数演算で一括して行う（`int.from_bytes` の XOR）。保存形式（nonce + 暗号文 + MAC）は変えない。
- 接続は操作ごとに開閉し、書き込みはロックで保護する。壊れた行・改ざんされた行はミスとして扱い、読み取り時に削除する。
- **削除**: `clear_cache(days, cache_dir=None)` は `days` 日より古いエントリを消して件数を返す（`days=0` で全削除）。ディレクトリは `cache_dir`、環境変数、グローバルキャッシュの順に探し、なければ `LLMConfigError`（`code="cache_dir_not_set"`）。`SQLiteCache.clear(days=None)` も同じ動き。
- 有効にしている間、同じリクエストには常に同じ保存済み応答が返る。新しい応答が欲しい場合はキャッシュを空にするかオフにする。
- 対象は `chat()` / `ask()` と `stream_chat()` / `ask_stream()` / `chat_stream()`。ストリームは、終端イベント（OpenAI 系の `[DONE]`、Anthropic の `message_stop`。判定は `_is_terminal_event()`）を受け取ったときだけ保存する。終端イベントなしで EOF になったものは未完了のストリームとして保存しない（届いたチャンクの後に `APIStreamError`（`code="stream_incomplete"`）を送出し、`stream_error` を通知する）。途中で止めたもの・エラーになったものも保存しない。生レイヤー（`request()` / `request_stream()`）は対象外。
- **最大サイズ**: `SQLiteCache(path, max_size=DEFAULT_MAX_SIZE)`（公開属性 `max_size`、バイト）。既定は 100 MB（`cache.DEFAULT_MAX_SIZE`）。`put()` のあとにファイルサイズが `max_size` を超えていたら、ロックの下で `created_at` の古い順に 1/3 の行を削除し、`VACUUM` で縮める（最新の行は必ず残す。1 回の `put()` につき整理は 1 回）。`None` は無制限。0 以下・整数以外は `LLMConfigError`（`code="invalid_cache"`）。整理の失敗はベストエフォート（無視）。`set_cache(..., max_size=...)` はパス / `True` から作るときだけ使い、`SQLiteCache` オブジェクトを渡したときはそのオブジェクトの `max_size` が優先。自作のキャッシュオブジェクトには影響しない。
- `tool_calls` / `thinking` / `message` は保存しない（保存形式は変えない）。キャッシュヒット時に `raw` から作り直すので、古い行からも得られる。
- 実行時のキャッシュの失敗はベストエフォート（読み取りはミス扱い、書き込みは無視）にして、料金を払って得た応答を失わない。設定の誤り（不正な値、使えないパス）は生成時に `LLMConfigError`（`code="invalid_cache"`）を送出する。
- `close()` は渡されたキャッシュを閉じない（グローバルと共有されうるため）。

### 5.8 入出力ログ（`log.py`）

- **既定はオフ**。有効にすると、`chat()` / `ask()` / `stream_chat()` / `ask_stream()` / `chat_stream()` の呼び出しごとに 1 行の JSON を追記する（JSON Lines）。生レイヤー（`request()` / `request_stream()`）は対象外。
- グローバル設定: `set_log(log)` / `get_log()`。`set_log(None)` でオフに戻す（環境変数より優先）。環境変数 `LLM_AI_API_LOG_DIR` にディレクトリを指定すると、`<dir>/llm.jsonl` でオンになる。
- インスタンスごとの設定: `llm(..., log=...)` と各クライアントの `log=...`。値は `True`（既定ファイル `llm_ai_api_log.jsonl`）、パス、`JSONLLog`（`write(provider, model, request, response, *, stream, cached)` を持つオブジェクトも可）、`False` / `None`（このインスタンスだけオフ）。引数を渡さなければグローバル設定に従う（内部のセンチネル `LOG_NOT_SET`）。
- **1 行の内容**: `time`（UTC, ISO 8601）, `provider`, `model`, `stream`, `cached`（キャッシュから返したか）, `request`（送ったボディ。拒否パラメータを落としたあと）, `response`（生の応答 dict。ストリームは `{"text": 連結したテキスト, "chunks": [生のイベント JSON, ...]}`）。API キーと認証ヘッダーは記録しない。
- ログは平文で、既定ではプロンプトと回答がそのまま入る。POSIX では既存ファイルも各追記前に `0600` にし、失敗時は書き込まない（親ディレクトリを作る場合は `0700`）。正規化したパスを開くとき、利用可能なら `O_NOFOLLOW` と `O_NONBLOCK` を使い、常に `fstat` で通常ファイルか確認する（読み手のいない FIFO でブロックしない）。`O_NOFOLLOW` がない環境では通常ファイルへのシンボリックリンクはそのファイルとして開かれ、`fstat` はデバイスやディレクトリなど通常ファイル以外のリンク先を拒否する。`JSONLLog(path, redact=...)` は独立した記録 dict をフックに渡し、返された dict を保存する。`None` は記録を省略し、フックが失敗した場合も保存しない。非同期ではワーカースレッドで呼ばれるためフックはスレッドセーフにする。
- 同一プロセス内では正規化した同じパスの `JSONLLog` がロックを共有し、追記と整理を直列化する。整理用一時ファイルは一意の名前にする。複数プロセス間はロックしないため、すべての行が必要ならプロセスごとに別ファイルを使う。
- **最大サイズ**: `JSONLLog(path, max_size=DEFAULT_MAX_SIZE)`（公開属性 `max_size`、バイト）。既定は 100 MB（`log.DEFAULT_MAX_SIZE`）。`write()` で追記するたびにファイルサイズを調べ、`max_size` を超えていたらロックの下で先頭 1/3 の行を捨てて、残りを一時ファイル経由で書き直す（まだ超えていれば次の `write()` でもう一度整理する。読み込み前後で `os.stat` の inode / サイズ / mtime が変わっていたら、別プロセスの追記とみなして整理を中止する。ただし置き換え直前のごく短い間の別プロセスの追記は失われうるので、複数プロセスから同一ファイルへの書き込みは整理中は完全にはサポートしない。最後に書いた 1 行は、単独で `max_size` を超えていても必ず残す）。`None` は無制限。0 以下・整数以外は `LLMConfigError`（`code="invalid_log"`）。整理の失敗はベストエフォート（無視）。`set_log(..., max_size=...)` はパス / `True` から作るときだけ使い、`JSONLLog` オブジェクトを渡したときはそのオブジェクトの `max_size` が優先。自作のログオブジェクトには影響しない。
- ストリームは最後まで読み切ったときだけ記録する。エラーになった呼び出しは記録しない。失敗とリトライの通知はログではなくイベント（5.9）で行う。
- 実行時のログの失敗はベストエフォート（無視する）にして、料金を払って得た応答を失わない。設定の誤り（不正な値、書けないパス）は生成時に `LLMConfigError`（`code="invalid_log"`）を送出する。

### 5.9 イベント（`_events.py`）

インスタンスにリスナーを登録し、リトライ・接続失敗・成功時の `request_id` など、リクエストの区切りを受け取る。入出力ログは成功したチャットだけを残す（5.8）。失敗の観測はこちらを使う。利用者向けの説明は [docs/events.md](docs/events.md)（英語）と [docs/events-ja.md](docs/events-ja.md)（日本語）。

```python
def on_event(event, payload):
    print(event, payload.get("request_id"), payload.get("retries"))

m = llm("openai:gpt-6-luna")
m.add_event_listener("retry", on_event)          # このイベントだけ
m.add_event_listener(None, on_event)             # すべてのイベント
m.remove_event_listener("retry", on_event)       # 同じ event と同一の関数を 1 件外す
```

- 置き場所は `LLM` と各プロバイダークライアント（`OpenAIClient` など）。`m.add_event_listener` は `m.client` のリストに登録し、後から作る非同期クライアントも同じリストを使う。同期と非同期の両方の呼び出しから同じリスナーが呼ばれる。
- シグネチャは `listener(event: str, payload: dict)`。`payload` は呼び出しごとに新しい dict。API キー、認証ヘッダー、リクエストボディ、レスポンスボディは入れない。
- リスナーは同期関数で、非同期経路でもイベントループのスレッドからそのまま呼ぶ（長くブロックしないこと）。
- リスナーが `Exception` を出しても捨てる。リクエストは失敗させず、リトライも変えず、後続のリスナーも呼ぶ。`BaseException`（`KeyboardInterrupt`、`asyncio.CancelledError` など）は捕まえない。
- 登録順に呼ぶ。同じ関数を同じ `event` で二度登録すると二度呼ばれる。`remove_event_listener` は一致する登録を 1 件だけ外す（同一性で比較）。登録されていなくてもエラーにしない。`event=None` の登録を外すには、外すときも `None` を渡す。
- 未知のイベント名は登録時・削除時に `LLMConfigError`（`code="invalid_event"`）。呼び出し可能でないリスナーは `code="invalid_listener"`。
- `attempt` は、そのイベントが表す HTTP 試行の 0 始まりの番号。`retries` は、その試行より前に済ませたリトライ回数で、これらのイベントでは `attempt` と同じ値。`ChatResult.retries` と例外の `retries` は「この結果の前に行ったリトライ回数」（初回成功は 0、`max_retries=2` を使い切って失敗したときは 2）。

| イベント | いつ | payload のキー |
|---|---|---|
| `retry` | 失敗した試行をリトライする直前（待つ前） | `provider`, `method`, `path`, `stream`, `attempt`, `retries`, `max_retries`, `delay`（実際に待つ秒）, `reason`, `status_code`, `request_id` |
| `connection_error` | リトライしない通信失敗（接続時、またはストリーム読み取り中） | 上から `max_retries` と `delay` を除き、`latency`（秒）, `code`（`timeout` / `connection_error`）, `reason` |
| `response` | ステータス 400 未満の HTTP 応答を受け入れたとき | `provider`, `method`, `path`, `stream`, `attempt`, `retries`, `status_code`, `request_id`, `latency`, `cached`（常に False） |
| `http_error` | リトライしない HTTP エラー（このあと `APIStatusError`） | `response` と同じうち `cached` 以外 |
| `request_error` | ライブラリがボディを拒否したとき | 上に加え `code`（`response_too_large` / `invalid_json_response`） |
| `stream_error` | ストリーム中の error イベントまたは終端なしの EOF（このあと `APIStreamError`） | `provider`, `request_id`, `retries`, `latency`, `stream`, `code` |
| `stream_end` | ライブのストリームを、終端 SSE のあとで閉じたとき | `provider`, `request_id`, `retries`, `latency`（閉じるまで）, `stream`, `complete`（True） |
| `cache_hit` | チャットまたはストリームをキャッシュから返したとき | `provider`, `stream`, `model`, `request_id`, `retries`, `latency`（保存値）, `cached`（True） |

- `reason` は `status`（HTTP ステータスでのリトライ）、`connect`（`ConnectError` / `ConnectTimeout`）、`timeout`（その他のタイムアウト）、`read_timeout`（`ReadTimeout`）、`transport`（それ以外の通信エラー）。
- `response` の `latency` は、非ストリームではボディを読み終わるまで、ストリームではヘッダーまで。ストリームを終端まで読んだときの合計は `stream_end`。
- 途中で閉じたストリームや、終端イベントの無いストリームは `stream_end` を出さない。キャッシュの再生は `cache_hit` だけで、`response` も `stream_end` も出さない。
- 生の `request()` の戻り値は従来どおり dict（ボディのみ）。`request_id` は `response` イベントで取る。`request_stream()` の戻り値は、返った時点で `request_id` と `retries` を持つ。
- 非同期ストリームを `aclose()` せず捨てたときの回収は、レスポンスを閉じるだけで `stream_end` は出さない。

## 6. HTTP 層の仕様（`_http.py`）

- `httpx.Client` を使う。プロキシは既定では httpx の環境変数対応（`trust_env=True`、`HTTPS_PROXY` 等）に任せ、`connection` の `proxy` が指定されたときだけそちらを使う。接続数の上限や TLS などは `connection` の解決済みの値から組み立てる（5.3.1）。
- 共通ヘッダー: `Content-Type: application/json`, `Accept: application/json`（ストリーム時 `text/event-stream`）, `User-Agent: llm-ai-api-python/<version>`。
- JSON は `json.dumps(body, ensure_ascii=False).encode("utf-8")` で自前でシリアライズして `content=` に渡す（httpx の `json=` の挙動差に依存しない）。
- タイムアウト既定値は 600 秒（長い生成に対応するため）。接続タイムアウトは `connection` の `connect_timeout`（既定 10 秒）で、クライアント生成時と呼び出しごとの timeout 指定の両方に使う。
- ストリーミングは `client.stream("POST", ...)` を使い、解凍済みバイトを逐次読んで、SSE パースは自前で行う。
- `request_stream()` は `httpx.Response` を所有する `_EventStream`（`close()` を持つイテレータ）を返す。最後まで読んだとき・エラー時・`close()` でレスポンスを閉じ、一度も読まずに捨てられた場合も `__del__` で閉じる（素の generator では `finally` が動かず、接続プールが枯渇するため。#25）。
- 例外の変換: `httpx.TimeoutException` → `APITimeoutError`、その他の `httpx.RequestError`（`TransportError` や `DecodingError` など）→ `APIConnectionError`（リトライするかどうかは下の「リトライ」の分類による）。リクエスト組み立て時の `httpx.InvalidURL` → `LLMConfigError`（`code="invalid_url"`、URL は `_mask_url()` でマスクして表示）。httpx の例外をそのまま外に出さない。
- リトライ（自前で実装する。#26）:
  - 生成のリクエストは冪等ではない。送信後に失敗したリクエストをリトライすると、サーバーが処理を始めていた場合に二重課金になる。このため、リトライするのは「サーバーに届いていないことが確実な失敗」と「サーバーが応答したステータス」だけにする。
  - HTTP ステータス: 408, 409, 429, 500 以上はリトライする（サーバーが応答しているので曖昧さがない）。ただしクレジット・課金・クォータ不足（`InsufficientCreditsError`。OpenAI の 429 `insufficient_quota` や支出・利用上限、Anthropic の `enforced_spend_limit_reached`、Google Interactions API の `quota_exceeded` を含む）はリトライしない。Google の 429 `RESOURCE_EXHAUSTED` は一時的なレート制限でも返るため、`RateLimitError` のままリトライする。同期・非同期ともリトライ待機の前にエラー応答を閉じる。判定は `_sansio._should_retry_status()`（`_http` からも import 可）に集約し、`RetryMachine` 経由で同期・非同期で共用する。
  - 通信エラー（既定）: 接続段階の失敗 `httpx.ConnectError` / `httpx.ConnectTimeout` / `httpx.PoolTimeout` だけをリトライする。それ以外（`ReadTimeout`, `WriteTimeout`, `ReadError`, `WriteError`, `RemoteProtocolError`, `DecodingError` など）はリトライせず、すぐに `APITimeoutError`（タイムアウト）/ `APIConnectionError` に変換して送出する。
  - `retry_read_timeout=True`（クライアント／`llm()` の引数、`set_config()`）のときだけ、`httpx.ReadTimeout` もリトライする。その他の送信後の失敗は、これを有効にしてもリトライしない。
  - 判定は `_sansio._is_retryable_transport_error()`（`_http` からも import 可）に集約し、同期・非同期で共用する。
  - 既定 2 回（`max_retries`）。指数バックオフ（0.5 秒起点、上限 8 秒、ジッターあり）。
  - `retry-after` は秒数または HTTP 日時を受け付け、待機時間の上限は `retry_after_max`（既定 60 秒）。不正な値、NaN、無限大、負の秒数、過去の日時は無視して通常のバックオフを使う。同期・非同期で共通とする。
  - `retry_after_max` は 0 以上の有限の数に限る。負の値・NaN・無限大（数でない値も）は、同期・非同期クライアントの生成時と `LLM.set_config()` で `LLMConfigError`（`code="invalid_option"`）にする（判定は `_sansio._check_retry_after_max()`、`_http` からも import 可）。`set_config()` は検証してから適用するので、不正な値では何も変えない。そのまま `sleep()` に渡ると `ValueError` が漏れるため。
  - `max_retries` は検証しない。ループは `attempt < max_retries` で判定するので、負の値は `0`（リトライしない）と同じに動く。
  - ストリーミングは、レスポンスを読み始めた後はリトライしない。
- サイズの安全弁: 非ストリーム応答と HTTP エラー応答（ストリーム開始時も含む）は、同期・非同期とも解凍後のボディを逐次読み、`_MAX_RESPONSE_BYTES`（64 MiB）を超えるとレスポンスを閉じて `LLMError`（`code="response_too_large"`）を送出する。`Content-Length` が上限を超える場合は読み取り前に拒否する。SSE の 1 行は改行なしの解凍済みバイトと UTF-8 換算の両方を `_MAX_SSE_LINE_BYTES`（16 MiB）に制限し、行の組み立て中にも検査する。1 イベントの保持する event 名と data（data 行間の改行を含む）の UTF-8 合計も `_MAX_SSE_EVENT_BYTES`（16 MiB）に制限する。超過時はレスポンスを閉じ、同じエラーと `request_error` を出す。ストリーム全体の長さには上限を設けない。
  - 残る限界: httpx が返す個々の解凍済みチャンクや解凍処理、本文のコピー、JSON の解析には追加メモリが必要なため、ピークメモリの厳密な上限ではない。
- ストリーミング開始時の HTTP エラー応答の読み取りもヘッダー受信と同じ例外変換・リトライ判定の対象にし、httpx の例外を外に漏らさない。
- パッケージ内の `llm` は関数（`llm_ai_api.llm`）で、同名のモジュール `llm.py` を隠す。モジュールを直接参照するときは `sys.modules["llm_ai_api.llm"]` を使う。
- エラー時はレスポンスボディを読み、JSON として解釈できれば dict、できなければ文字列として例外に格納する。

### SSE パーサー

- 行単位で読み、空行でイベントを確定する。`event:` / `data:`（複数行は `\n` で連結）を扱う。
- `:` で始まる行はコメントとして無視する（OpenRouter は `: OPENROUTER PROCESSING` を送ってくる）。
- OpenAI 系は `data: [DONE]` で終了。ストリームの途中で `error` フィールドを持つイベント（OpenRouter など）を受け取ったら、空のチャンクとして扱わず `APIStreamError` を送出する（本文は `body` に保持する）。部分的な回答を完成したものと誤認させないため。
- Anthropic は `ping` を無視し、`error` イベントを受け取ったら `APIStreamError` を送出する。`message_stop` で終了。
- `data` が有効な JSON でない場合は、`json.JSONDecodeError` ではなく `LLMError`（`code="invalid_json_response"`）に変換して送出する（`SSEEvent.json()`）。JSON として有効でもオブジェクト（dict）でない場合（配列・数値・文字列・`null`）も同じ扱い。非ストリームのレスポンス本文（`request()`）も同様に、dict でなければ `invalid_json_response`。
- テキスト差分の取り出し:
  - OpenAI 系: `choices[0].delta.content`
  - Anthropic: `content_block_delta` のうち `delta.type == "text_delta"` の `delta.text`

## 7. 例外

```
LLMError                      # 基底
├── LLMConfigError            # API キー未設定、モデル指定文字列の誤りなど
├── APIConnectionError        # 接続失敗
│   │   属性: provider, request_id, retries, latency
│   └── APITimeoutError       # 同上（code="timeout"）
├── APIStatusError            # HTTP 4xx/5xx
│   │   属性: status_code, body (dict|str), provider, request_id, headers, retries, latency
│   ├── BadRequestError       # 400
│   ├── AuthenticationError   # 401
│   ├── PermissionDeniedError # 403
│   ├── NotFoundError         # 404
│   ├── RateLimitError        # 429
│   ├── InsufficientCreditsError  # 402、またはコード・文言で区別できるクレジット・課金・クォータ不足の 400/403/429。Google の 429 RESOURCE_EXHAUSTED は含めない
│   └── InternalServerError   # 500 以上
└── APIStreamError            # ストリーム途中の error イベント
        属性: body, provider, request_id, retries, latency
```

- `request_id` は `x-request-id`（OpenAI）/ `request-id`（Anthropic）ヘッダーから取得する。成功時は `ChatResult.request_id` と `ChatChunk.request_id`、ストリームのイテレータにも付く（5.6 と 5.9）。
- `APIConnectionError.request_id` は、応答ヘッダーの前に失敗したときは `None`。ストリームの読み取り中に切れたときは、その応答の `request_id` が入る。
- `retries` は最終結果の前に行ったリトライ回数。`latency` は呼び出し開始からその失敗または応答までの秒（リトライの待ちを含む）。接続に失敗した場合も両方入る。
- 例外メッセージには、API が返したエラーメッセージ（`error.message`）を含める（翻訳せず、そのまま付ける）。
- すべての例外は、言語に依存しない識別子 `code` を持つ。コードで判定するときは、翻訳で変わるメッセージではなく `code` を使う。

  | `code` | 例外 |
  |---|---|
  | `missing_api_key` / `invalid_model_spec` / `unknown_provider` | `LLMConfigError` |
  | `connection_error` | `APIConnectionError` |
  | `timeout` | `APITimeoutError` |
  | `api_error` | `APIStatusError` とそのサブクラス（HTTP ステータスは `status_code`） |
  | `stream_error` | `APIStreamError` |
  | `cache_dir_not_set` | `LLMConfigError`（`clear_cache()` でディレクトリ未指定） |
  | `invalid_cache` | `LLMConfigError`（キャッシュ設定の誤り） |
  | `invalid_log` | `LLMConfigError`（ログ設定の誤り） |
  | `invalid_connection` | `LLMConfigError`（接続設定の誤り） |
  | `invalid_url` | `LLMConfigError`（ベース URL / パスが URL として不正） |
  | `invalid_option` | `LLMConfigError`（オプションの値が範囲外または型違い。`retry_after_max`、`embed()` の `input` / `extra`、生レイヤーの multipart と `body` の併用） |
  | `invalid_event` | `LLMConfigError`（未知のイベント名） |
  | `invalid_listener` | `LLMConfigError`（リスナーが呼び出し可能でない） |
  | `invalid_provider` | `LLMConfigError`（`register_provider()` の引数の誤り） |
  | `provider_exists` | `LLMConfigError`（`register_provider()` の名前・別名が使用済み。組み込みは `replace=True` でも不可） |
  | `unsupported_models` | `LLMConfigError`（`models()` に対応しないプロバイダー） |
  | `invalid_media` | `LLMConfigError`（`images=` の指定の誤り、画像の種類を判定できない、ファイルを読めない。`transcribe()` の音声・`extra` の誤りも同じ） |
  | `unsupported_modality` | `LLMConfigError`（`transcribe()` を OpenAI 以外で、または `embed()` を Anthropic 形式のプロバイダーで呼んだ） |
  | `unsupported_option` | `LLMConfigError`（サブスク用のプロバイダーが対応しない引数・メッセージ・生レイヤー） |
  | `cli_not_found` / `cli_not_logged_in` / `cli_not_subscription` / `cli_login_unknown` | `LLMConfigError`（公式コマンドがない、ログインしていない、サブスクのログインでない、状態を読めない） |
  | `cli_error` | `LLMError`（公式コマンドがエラーになった） |
  | `invalid_json_response` | `LLMError` |
  | `response_too_large` | `LLMError`（レスポンス本体、SSE の 1 行または 1 イベントがサイズ上限を超えた） |

## 7.1 多言語化（`lang/`）

パッケージが自分で作るメッセージ（設定ミス、接続失敗、HTTP エラーの見出しとヒントなど）を、利用者の言語で出す。対応言語は `ja` と `en`。

- **メッセージの置き場所**: `lang/<言語コード>.py` の `MESSAGES`（メッセージ ID → `str.format` 形式のテンプレート）。メッセージ ID は `missing_api_key` のような英小文字のスネークケースで、エラーの `code` と揃える。`gettext` / `.po` は使わない。
- **フォールバック**: `指定された言語 → en → メッセージ ID そのもの`。言語ファイルに ID がなければ英語を使う。英語にもなければ ID を返す（例外にしない）。テンプレートの書式が壊れていたときも次の言語に進む。
- **英語がマスター**: `en.py` が全メッセージ ID を持つ。新しいメッセージは、まず `en.py` に追加し、他の言語は後から足してよい。他言語にだけ存在する ID を作らない。
- **言語の追加**: `lang/<コード>.py` を 1 つ作るだけでよい（登録は不要。初回に `importlib` で自動的に読み込まれる）。言語コードは 2〜3 文字の小文字。
- **言語の決め方**（優先順）: `lang=` 引数（`llm(..., lang="en")`、各クライアント） → `set_language()` → 環境変数 `LLM_AI_API_LANG` → `LANGUAGE`（`ja:en` のようなコロン区切りで、対応している最初のもの） → `LC_ALL` → `LC_MESSAGES` → `LANG`（最初に設定されているもの。`C` / `POSIX` は英語） → `locale.getlocale()` → 英語。macOS の GUI の言語設定を読むための外部コマンドは使わない。
- **翻訳しないもの**: API が返した `error.message`、プロバイダー名、モデル名、パラメータ名。
- **ヒント**: HTTP エラーには、原因の見当がつくものだけ、メッセージの 2 行目に `ヒント: ...` を付ける（400 / 401 / 403 / 404 / 429 / 5xx）。クレジット・課金・クォータ不足（`InsufficientCreditsError`）はステータスにかかわらず `hint_credits` を付ける。
- メッセージは `t(msg_id, lang, **params)` で作る。例外クラスや呼び出し側に、文章を直接書かない。
- 公開 API: `set_language(lang)`, `get_language()`（`llm_ai_api` から import できる）。
- `set_language()` はプロセス全体の設定で、他のスレッドや作成済みのインスタンスが例外を出すときの言語も変わる（`set_cache()` / `set_log()` は生成時に解決される点が異なる）。インスタンスごとに変えたいときは、生成時に `lang=` を渡す（呼び出しごとの `lang=` はない）。

## 8. 対応 Python バージョン・パッケージング

- Python 3.10 以上。型ヒントは `from __future__ import annotations` を使い、3.10 で動く書き方にする。
- `pyproject.toml` の `dependencies` は `httpx>=0.27,<1` のみ。httpx の新しいメジャーバージョンが出たら、動作確認してから上限を上げる。
- ビルドバックエンドは setuptools。`py.typed` を同梱する。
- バージョンは `pyproject.toml` と `src/llm_ai_api/__init__.py` の `__version__` の 2 か所で管理し、必ず同時に更新する。

## 9. テスト

- テストフレームワークは標準の `unittest`。実行: `PYTHONPATH=src python -m unittest discover -s tests -t .`（`pip install -e .` 済みなら `PYTHONPATH` は不要）
- テスト共通のヘルパーは `tests/helpers.py`（`Recorder` が送信内容を記録して応答を返す）。
- ユニットテストはネットワークに出ない。`httpx.MockTransport` を使って、送信内容の検証と応答の差し替えを行う。
- 契約再生テストは `tests/fixtures/` の応答記録を同期・非同期の `llm()` 経由で再生する。採取・マスク・レビュー手順は同ディレクトリの README を参照。
- 最低限テストすること:
  - 共通インターフェイス: モデル指定文字列の分割（`:` を含むモデル名）、別名、エラー、既定値と呼び出しごとの上書き
  - 送信ボディ: 未指定パラメータが送られないこと、`extra` が最後にマージされること、拒否表のキーは `extra` の後でも送られないこと、表にないモデルと OpenRouter / Google は落とさないこと、生レイヤーは加工しないこと、system メッセージの変換、`max_tokens` の名前変換
  - ヘッダー: 認証ヘッダー、`anthropic-version`、追加ヘッダー
  - SSE: 複数行 data、コメント行、`[DONE]`、`ping`、`error` イベント、改行コード `\r\n`
  - エラー: ステータスコードごとの例外クラス、JSON/非 JSON のエラーボディ、リトライと `retry-after`（`retry_after_max` による上限）、通信エラーごとのリトライ有無（接続段階の失敗だけ。`retry_read_timeout`）、httpx 例外の変換
  - 多言語化: 言語判定の優先順位、フォールバック（言語 → en → ID）、ja が en にない ID を持たないこと、テンプレートの引数が言語間で一致すること、コード中のメッセージ ID が `en.py` に存在すること
  - テストは実行環境のロケールに依存してはならない。メッセージを検証するときは `lang=` を明示する
- ライブテスト（`tests/test_live.py`）は `LLM_AI_API_LIVE=1` かつ各 API キーがあるときだけ実行する。課金が発生するため `max_tokens` を小さくする。

## 10. コーディング規約

- `httpx` と標準ライブラリ以外を import しない（これに違反する変更は受け入れない）。
- 公開関数・クラスには型ヒントと docstring を付ける。
- **ソースコード中のコメントと docstring は英語で書く**（`src/`、`tests/`、`examples/` のすべて）。理由: 海外の利用者・コントリビューターも読めるようにするため。
  - 対象外: ユーザーに見せる文言は `lang/<言語コード>.py` に置く（それぞれの言語で書く）。コード中に日本語などの文章を直接書かない。
  - 対象外: テストデータとして日本語の文字列を使うのは構わない（日本語の入出力を検証するため）。
  - 既存のコードに日本語のコメントが残っている場合は、そのファイルを触るついでに英語にする。新しく書くコメントは英語にする。
- 公開 API は `__init__.py` で明示的に re-export し、それ以外は内部扱い（`_` 始まり）とする。
- ユーザーに見えるメッセージを追加・変更したら、`lang/en.py` と `lang/ja.py` を更新する。
- 公開 API を変更したら README-ja.md、README.md とこのファイルを同時に更新する。
- **README-ja.md（日本語）が元で、README.md（英語）はその翻訳**。README-ja.md を変更したら、同じコミットで README.md にも同じ内容を英語で反映する（片方だけの変更はしない）。見出しの順序・コード例・リンクを両者で揃える。PyPI に表示されるのは README.md。そのため README.md 内のリポジトリ内ファイル・ディレクトリへのリンク（日本語 README、docs、examples など）は、PyPI からも開けるよう `https://github.com/kujirahand/llm-ai-api-python/blob/main/...` またはディレクトリ用の `.../tree/main/...` の絶対 URL にする。相対リンクは使わない。
- **docs のページも README と同じ方針**（`*-ja.md` が元、`*.md` はその翻訳。見出しの順序・コード例・リンクを両者で揃え、各ページは先頭で英日お互いへリンクする。例外: `publish.md` は日本語のみ）。ページを追加・削除・リネームしたら、同じコミットで `docs/` の一覧（4 章）と索引 `docs/README.md` / `docs/README-ja.md` も更新する。`examples/README.md` / `examples/README-ja.md`（サンプルの一覧）も同じ方針で、サンプルを追加・削除・リネームしたら同じコミットで更新する。
- フォーマットは PEP 8 に準拠（ツールは強制しない）。

## 11. 公式 API 仕様の参照先

仕様に迷ったら以下の公式ドキュメントを確認すること（推測で実装しない）。

- OpenAI Chat Completions: https://platform.openai.com/docs/api-reference/chat
- OpenRouter: https://openrouter.ai/docs/api-reference/overview
- Anthropic Messages: https://docs.claude.com/en/api/messages
- Anthropic API バージョン: https://platform.claude.com/docs/en/api/versioning

ストリームのキャッシュとログはそれぞれ独立した 16 MiB の上限で蓄積する。サイズは各項目の JSON エンコード後の UTF-8 バイト数で数える。超過時は蓄積を解放し、キャッシュ保存を省略する。ログは正常終了時に `response` を `{"text": null, "chunks": null, "truncated": true}` として記録する。配信は最後まで続ける。ファイルの `max_size` とは別で、同期・非同期共通。


### キャッシュ・ログの実行時障害通知（#49）

キャッシュ検索・保存およびログ書き込みの実行時例外は処理を続行し、`llm_ai_api` ロガーの警告と `cache_error` / `log_error` イベントで通知する。payload は `provider`, `operation`, `error_type`, `message` を含み、機密保護のため例外メッセージは出さず `message` は固定文とする。標準 `SQLiteCache` / `JSONLLog` はクライアント経由の失敗をスレッドセーフな読み取り専用 `failure_count` で数える。カスタムオブジェクトには属性を要求しない。非同期イベントはイベントループ上で通知する。詳細は docs/events.md と docs/events-ja.md。

### ヘッダー名の扱い（#49）

ヘッダー名は大文字小文字を区別せず、既定値、認証、クライアントの追加ヘッダー、リクエストごとのヘッダーの順に後の値が優先される。同じ dict 内の重複も挿入順で最後の値を使う。OpenRouter の app_url / app_name より追加ヘッダーを優先する。キャッシュキーは追加ヘッダー名を小文字に統一し、Anthropic の実際に送るバージョンを使う。
