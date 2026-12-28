# llm-ai-api

[![PyPI](https://img.shields.io/pypi/v/llm-ai-api)](https://pypi.org/project/llm-ai-api/)

**どの LLM も、同じ書き方で。**
OpenAI / OpenRouter / Claude (Anthropic) / Google の API と、Ollama / LM Studio / Strata のローカル LLM を、同じ `ask()` / `chat()` で呼び出せる薄い HTTP ラッパーです。公式 SDK は使わず、依存は `httpx` のみです。

[English](README.md) | [チュートリアル](docs/tutorial-ja.md) | [ドキュメント一覧](docs/README-ja.md)

<p align="center">
  <img src="https://raw.githubusercontent.com/kujirahand/llm-ai-api-python/main/docs/images/how-it-works.png" width="720" alt="動作原理：Python のコードから llm-ai-api を通じて、OpenAI / OpenRouter / Claude / Google / ローカル LLM へ接続する図">
</p>

## 特長

- **切り替えはモデル名だけ**: OpenAI、Claude、Gemini、OpenRouter からローカル LLM まで、同じ書き方で呼べます
- **モデルのクセは吸収**: 送ると拒否されるパラメータは自動で省きます。回避コードは要りません
- **キャッシュとログを内蔵**: 同じ質問に二重に課金されないキャッシュと、入出力の記録が標準で付いています
- **依存は最小限**: 公式 SDK は使いません。依存は httpx だけで、軽く入ります

## インストール

Python 3.10 以降が必要です。

```sh
pip install llm-ai-api
```

## クイックスタート

```python
from llm_ai_api import llm

luna = llm("openai:gpt-6-luna")
print(luna.ask("可愛い犬の名前を考えて"))
```

API キーは環境変数（OpenAI なら `OPENAI_API_KEY`）で渡します。モデルは `"<プロバイダー>:<モデル名>"` で指定します。プロバイダーごとの指定例と環境変数は[モデルの指定方法](docs/models-ja.md)、キーの取得方法は [API キーの取得方法](docs/api-keys-ja.md)を参照してください。

組み込みにない OpenAI 互換・Anthropic 互換のサービスは、`register_provider()` で追加できます（[プロバイダーを追加する](docs/providers-ja.md)）。

最初から順に試す手順は[チュートリアル](docs/tutorial-ja.md)を参照してください。

## 使い方

### 主なメソッド

| メソッド | メソッド(async) | 説明 |
|---|---|---|
| `ask(質問)` | `aask(質問)` | LLMからテキストの応答を得る |
| `ask_stream(質問)` | `aask_stream(質問)` | LLMからの応答をストリームで得る |
| `chat(会話履歴)` | `achat(会話履歴)` | LLMに会話を与えて応答を得る |
| `chat_stream(会話履歴)` | `achat_stream(会話履歴)` | LLMに会話を与えて応答をストリームで得る |
| `embed(文章)` | `aembed(文章)` | 文章を埋め込みベクトルに変換する |
| `transcribe(音声)` | `atranscribe(音声)` | 音声を文字起こしする（OpenAI のみ） |
| `models()` | `amodels()` | 利用可能なモデル ID を一覧する |

全メソッドの一覧は [API リファレンス](docs/api-ja.md) を参照してください。

### ストリーミングとチャット

```python
from llm_ai_api import llm

luna = llm("openai:gpt-6-luna")

# ストリーミング
for piece in luna.ask_stream("短い物語を書いて"):
    print(piece, end="", flush=True)

# 会話履歴を渡す
result = luna.chat([{"role": "user", "content": "こんにちは"}])
print(result.text)
```

履歴を使ったチャットの例は [`examples/chat_history.py`](examples/chat_history.py) を参照してください。

- `ask()` と `ask_stream()` には、質問の文字列ではなく、空でないメッセージ辞書のリストも渡せます（非同期の `aask()` / `aask_stream()` も同じ）。履歴は呼び出し側で管理し、`system=` は `chat()` と同じく先頭に追加されます。ストリームのイテレーターには `request_id` も設定されます
- ストリームを最後まで読み終えると、`stream.result` に応答全体の `ChatResult`（`text`、`usage`、`stop_reason`、`raw["events"]` など）が入ります。それまで、エラー後、途中で `close()` した後は `None` です
- 旧名の `stream()`（非同期は `astream()`）は非推奨です。`ask_stream()`（非同期は `aask_stream()`）の別名として残してあります
- ストリームは、最後まで読むか、捨てられたときに自動で接続を閉じます（非同期では、ストリームを作ったイベントループがまだ動いている場合に限ります）。途中でやめるときは `close()`（非同期では `await stream.aclose()`）を呼ぶと、すぐに接続を解放できます

### ツール呼び出しと思考

`chat()` / `achat()` に `tools=` を渡すと、どのプロバイダーでも同じ形式でツールを使えます。呼び出しの内容は `ChatResult.tool_calls`、思考テキストは `ChatResult.thinking` に入ります。ツールの実行とループは呼び出し側で行います。例は[ツール呼び出しと thinking](docs/tools-ja.md) を参照してください。

### パラメータの扱い

- 指定していないパラメータは送りません（新しいモデルは `temperature` などをデフォルト値でも拒否することがあるため）
- 公式仕様で拒否されると確認したパラメータは、明示しても、`extra` で渡しても送りません（例: Claude の API バージョン `2026-10-21` では `temperature` / `top_p` / `top_k`。OpenAI の `gpt-6-astra` など、一部のモデルでは `temperature` も）。表にないモデルとパラメータ、および OpenRouter、Google、Grok、Muse はそのまま送ります
- 落とすキーをそのまま送りたいときは、生レイヤー `luna.client.request(path, body)` を使います（こちらはボディを加工しません）。それ以外のパラメータは `extra={...}` で渡せます

### タイムアウトとリトライ

```python
m = llm("openai:gpt-6-luna", timeout=60, max_retries=2)
text = m.ask("短い質問", timeout=30)  # この呼び出しだけ変える
```

- 既定のタイムアウトは 600 秒です。操作ごとの時間で、合計の期限ではありません
- 二重課金を避けるため、リトライするのは接続段階の失敗と HTTP 408 / 409 / 429 / 5xx だけです（既定 2 回。クレジット不足は除く）

詳しくは[設定リファレンス](docs/config-ja.md)を参照してください。

### 呼び出しの結果とイベント

`chat()` / `achat()` の `ChatResult` には、応答ボディ（`raw`）とは別に `request_id`、`latency`（秒）、`retries` が入ります。`ask()` はテキストだけです。リトライや失敗は入出力ログには残らないので、`add_event_listener` で受け取ります。

```python
luna.add_event_listener("retry", lambda event, payload: print(event, payload.get("request_id")))
result = luna.chat([{"role": "user", "content": "こんにちは"}])
print(result.request_id, result.retries, result.latency)
```

イベントの一覧、payload のキー、`request_id` の参照先（`ChatResult`、`ChatChunk`、ストリームのイテレータ、例外、`request()`）は、[イベント](docs/events-ja.md) を参照してください。

### 非同期（async）

同じ `llm()` で、メソッド名の先頭に `a` を付けると非同期で使えます（`aask()` / `achat()` / `aask_stream()` / `achat_stream()`）。

```python
import asyncio
from llm_ai_api import llm

async def main():
    async with llm("openai:gpt-6-luna") as m:
        print(await m.aask("可愛い犬の名前を考えて"))

        async for piece in m.aask_stream("短い物語を書いて"):  # await は付けない
            print(piece, end="", flush=True)

        # 同じ LLM で並行に呼び出せる
        answers = await asyncio.gather(m.aask("犬の名前を1つ"), m.aask("猫の名前を1つ"))
        print(answers)

asyncio.run(main())
```

- `aask_stream()` / `achat_stream()` は最初の反復で通信を始めるため、接続エラーや HTTP エラーも最初の反復（`async for` の開始時）に発生します（同期版の `ask_stream()` / `chat_stream()` は呼び出し時に発生します）。途中でやめるときは `await stream.aclose()` を呼んでください
- `async with`（または `await m.aclose()`）で閉じてください。閉じた後は再利用できません
- イベントループをまたいで使わないでください。`asyncio.run()` のたびに新しい `llm()` を作ります
- 非同期コード（FastAPI のハンドラーなど、イベントループの中）で同期版の `ask()` / `chat()` / `ask_stream()` / `chat_stream()` を呼ばないでください。リクエストが終わるまでイベントループ全体が止まります。`aask()` / `achat()` / `aask_stream()` / `achat_stream()` を使います
- `close()` が閉じるのは同期クライアントだけで、非同期クライアントは閉じません。非同期 API を使った場合は `await m.aclose()`（または `async with`）で、非同期・同期の両方を閉じます

キャッシュとログは非同期でも同期版と同じように働きます。非同期に対応しているのは共通インターフェイス（`llm()`）だけで、プロバイダークライアントや生レイヤー（`request()`）の非同期版はありません。

接続の使い回しと終了処理については、[チュートリアルの「使い回しと後片付け」](docs/tutorial-ja.md#9-使い回しと後片付け) を参照してください。

## キャッシュとログ

どちらも既定ではオフです。

```python
from llm_ai_api import set_cache, set_log

set_cache("cache.db")     # 同じリクエストには保存済みの応答を返す（SQLite、暗号化）
set_log("llm_log.jsonl")  # 入力と出力を 1 行ずつ追記する（JSON Lines、平文）
```

- 設定後に作った `llm()` に効きます。インスタンスごとに変えるには `cache=` / `log=` を渡します（`False` でオフ）
- ログにはプロンプトと回答が平文でそのまま入るので、取り扱いに注意してください（API キーは記録されません）

詳しくは、[入出力のキャッシュ](docs/io_cache-ja.md)と[入出力ログ](docs/io_logs-ja.md)を参照してください。プロバイダー側のキャッシュについては[プロンプトキャッシュ](docs/cache-ja.md)を参照してください。

## 接続設定

同時接続数、プロキシ、TLS は、`set_connection()` でプロセス全体に、`connection=` でインスタンスごとに指定できます。詳しくは[設定リファレンスの「接続設定」](docs/config-ja.md#接続設定)を参照してください。

## エラーメッセージ

エラーメッセージは日本語と英語に対応しています。言語は環境変数 `LLM_AI_API_LANG`、`LANGUAGE` / `LC_ALL` / `LC_MESSAGES` / `LANG` の順に判定し、判定できなければ英語です。明示的に指定することもできます。

```python
from llm_ai_api import llm, set_language

set_language("ja")                       # プロセス全体
m = llm("openai:gpt-6-luna", lang="en")  # モデルごと
```

`set_language()` はプロセス全体の設定です。他のスレッドや、すでに作成済みのインスタンスが例外を出すときのメッセージの言語も変わります（生成時に設定を解決する `set_cache()` / `set_log()` とは異なります）。インスタンスごとに言語を変えたいときは `lang=` を使ってください。

すべての例外は、言語に依存しない `code`（例: `"missing_api_key"`）を持っています。メッセージの文面ではなく `code` で判定してください。API 自身が返したメッセージは翻訳しません。

## サンプル

[`examples/`](examples/) を参照してください。多くのスクリプトは、引数 `プロバイダー:モデル`（または環境変数 `LLM_MODEL`）でモデルを指定します。`local-llm-*.py` はモデル名だけを受け取り（環境変数 `LMSTUDIO_MODEL` / `OLLAMA_MODEL` / `STRATA_MODEL` でも指定できます）、それぞれのローカルサーバーが起動していることを前提とします。

| スクリプト | 内容 |
|---|---|
| [`hello.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/hello.py) | 挨拶を返してもらう |
| [`hello_stream.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/hello_stream.py) | ストリーミングで返信を表示する |
| [`hello_async.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/hello_async.py) | `asyncio.run` と `async with` で `aask()` と `aask_stream()` を使う |
| [`ask.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/ask.py) | 引数で指定した任意のモデルで `ask()` と `ask_stream()` を試す |
| [`chat_history.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/chat_history.py) | チャット履歴に基づいて返信する |
| [`ocr_test.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/ocr_test.py) | 画像に書かれた文字を読み取る |
| [`image_desc.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/image_desc.py) | 画像の内容を説明してもらう |
| [`models_test.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/models_test.py) | `models` の定数を使い、2 つのモデル（GPT-6 Luna と Claude Haiku）に朝食のメニューについて意見交換してもらう（両方の API キーが必要） |
| [`cache_demo.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/cache_demo.py) | 同じ質問を 2 回して、2 回目がキャッシュから返ることを確かめる |
| [`embeddings.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/embeddings.py) | `embed()` で意味の近い文章を探す（埋め込みモデルを指定。[docs/embeddings-ja.md](docs/embeddings-ja.md)） |
| [`local-llm-lmstudio.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/local-llm-lmstudio.py) | ローカルの LM Studio サーバーで `ask()` / `chat()` / `ask_stream()` を試す（[docs/local_llm-lmstudio-ja.md](docs/local_llm-lmstudio-ja.md)） |
| [`local-llm-ollama.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/local-llm-ollama.py) | ローカルの Ollama サーバーで `ask()` / `chat()` / `ask_stream()` を試す（[docs/local_llm-ollama-ja.md](docs/local_llm-ollama-ja.md)） |
| [`local-llm-strata.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/local-llm-strata.py) | ローカルの Strata サーバーで `ask()` / `chat()` / `ask_stream()` を試す（[docs/local_llm-strata-ja.md](docs/local_llm-strata-ja.md)） |
| [`register_provider.py`](https://github.com/kujirahand/llm-ai-api-python/blob/main/examples/register_provider.py) | `register_provider()` で自分のサーバーを登録し、`ask()` / `ask_stream()` を試す（[docs/providers-ja.md](docs/providers-ja.md)） |

`ask(prompt, images=[...])` は、画像（ファイルのパス・bytes・http(s) の URL）をプロバイダーごとの形式に組み立てて送ります（[docs/multimodal-ja.md](docs/multimodal-ja.md)）。`chat()` に渡す `content` のネイティブ dict はプロバイダー間で変換されません。

## 利用例

`llm-ai-api` を使っているアプリです。

- [ai-editor-python](https://github.com/kujirahand/ai-editor-python): AI によるリライト機能が付いた、最小限のテキストエディタ（pywebview 製）

## ドキュメント

- [チュートリアル](docs/tutorial-ja.md): 最初から順に試す手順
- [API リファレンス](docs/api-ja.md): 全メソッドの一覧
- [設定リファレンス](docs/config-ja.md): 設定の一覧と本番環境での推奨
- [セキュリティ上の注意](docs/security-ja.md): 安全に使うための注意のまとめ
- [ドキュメント一覧](docs/README-ja.md): すべてのドキュメントへのリンク

## ライセンス

MIT
