# サンプル

English: [README.md](README.md)

機能ごとの利用例です。多くのスクリプトは、引数 `プロバイダー:モデル`（または環境変数 `LLM_MODEL`）でモデルを指定します。`local-llm-*.py` はモデル名だけを受け取り（環境変数 `LMSTUDIO_MODEL` / `OLLAMA_MODEL` / `STRATA_MODEL` でも指定できます）、それぞれのローカルサーバーが起動していることを前提とします。

```sh
pip install llm-ai-api
export OPENAI_API_KEY="sk-..."
python examples/hello.py openai:gpt-6-luna
```

プロバイダーごとの指定例と API キーの環境変数は、[モデルの指定方法](../docs/models-ja.md)を参照してください。

| スクリプト | 内容 |
|---|---|
| [`hello.py`](hello.py) | 挨拶を返してもらう |
| [`hello_stream.py`](hello_stream.py) | ストリーミングで返信を表示する |
| [`hello_async.py`](hello_async.py) | `asyncio.run` と `async with` で `aask()` と `aask_stream()` を使う |
| [`ask.py`](ask.py) | 引数で指定した任意のモデルで `ask()` と `ask_stream()` を試す |
| [`chat_history.py`](chat_history.py) | チャット履歴に基づいて返信する |
| [`ocr_test.py`](ocr_test.py) | 画像に書かれた文字を読み取る |
| [`image_desc.py`](image_desc.py) | 画像の内容を説明してもらう |
| [`models_test.py`](models_test.py) | `models` の定数を使い、2 つのモデル（GPT-6 Luna と Claude Haiku）に朝食のメニューについて意見交換してもらう（両方の API キーが必要） |
| [`cache_demo.py`](cache_demo.py) | 同じ質問を 2 回して、2 回目がキャッシュから返ることを確かめる |
| [`embeddings.py`](embeddings.py) | `embed()` で意味の近い文章を探す（埋め込みモデルを指定。[embeddings-ja.md](../docs/embeddings-ja.md)） |
| [`local-llm-lmstudio.py`](local-llm-lmstudio.py) | ローカルの LM Studio サーバーで `ask()` / `chat()` / `ask_stream()` を試す（[local_llm-lmstudio-ja.md](../docs/local_llm-lmstudio-ja.md)） |
| [`local-llm-ollama.py`](local-llm-ollama.py) | ローカルの Ollama サーバーで `ask()` / `chat()` / `ask_stream()` を試す（[local_llm-ollama-ja.md](../docs/local_llm-ollama-ja.md)） |
| [`local-llm-strata.py`](local-llm-strata.py) | ローカルの Strata サーバーで `ask()` / `chat()` / `ask_stream()` を試す（[local_llm-strata-ja.md](../docs/local_llm-strata-ja.md)） |
| [`register_provider.py`](register_provider.py) | `register_provider()` で自分のサーバーを登録し、`ask()` / `ask_stream()` を試す（[providers-ja.md](../docs/providers-ja.md)） |

`ask(prompt, images=[...])` は、画像（ファイルのパス・bytes・http(s) の URL）をプロバイダーごとの形式に組み立てて送ります（[multimodal-ja.md](../docs/multimodal-ja.md)）。`chat()` に渡す `content` のネイティブ dict はプロバイダー間で変換されません。
