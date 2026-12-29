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

Claude、ChatGPT、Google のサブスクを契約していれば、API キーなしでも使えます（例: `llm("claude-code:haiku")`）。各社の公式コマンドを通して呼び出します（[サブスクの範囲で使う](docs/subscription-ja.md)）。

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

機能ごとの利用例を用意しています。[サンプルの一覧](examples/README-ja.md)を参照してください。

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
