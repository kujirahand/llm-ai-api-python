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

ストリーミング、会話の続け方、非同期、エラー処理などの使い方は、[チュートリアル](docs/tutorial-ja.md)で順に説明しています。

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
