# サブスクの範囲で使う（Claude Code / Codex / Antigravity）

English: [subscription.md](subscription.md)

Claude、ChatGPT、Google のサブスクを契約していれば、API キーなしで `llm()` を使えます。各社の公式コマンドを裏で起動して、答えを受け取ります。

```python
from llm_ai_api import llm

m = llm("claude-code:haiku")
print(m.ask("可愛い犬の名前を考えて"))
```

## 準備

使うサービスのコマンドをインストールして、ログインします。

| プロバイダー | 使うコマンド | ログイン方法 | 指定の例 |
|---|---|---|---|
| `claude-code` | `claude`（Claude Code） | `claude auth login` | `claude-code:haiku` |
| `codex` | `codex`（Codex CLI） | `codex login`（ChatGPT のアカウントを選ぶ） | `codex:default` |
| `agy` | `agy`（Antigravity CLI） | `agy login` | `agy:default` |

- モデル名はコマンドの `--model` にそのまま渡します。`default` と書くと、モデルの指定を省き、コマンドの既定のモデルを使います。
- `claude-code` では `haiku` や `sonnet` などの別名かモデル ID、`agy` では `agy models` で表示される名前を指定できます。`codex` では、`~/.codex/config.toml` で選んだモデルは使われません。
- `claude:...` は `claude-code:...` とは違い、API キーを使う `anthropic` の別名です。

## 使える機能

`ask()` / `chat()` / `ask_stream()` / `chat_stream()` と、その非同期版（`aask()` など）を使えます。[応答のキャッシュ](io_cache-ja.md)と[入出力ログ](io_logs-ja.md)も使えます。API のプロバイダーとの違いは次のとおりです。

| 項目 | 動作 |
|---|---|
| 会話履歴 | 履歴が 2 件以上のときは、JSON にまとめて 1 つの質問として送ります |
| ストリーミング | 少しずつは届きません。完成した答えが 1 回で届きます |
| `timeout` | 呼び出し全体の制限時間です（既定 600 秒、`llm()` の `timeout=None` で無制限）。過ぎるとコマンドを終了させ、`APITimeoutError` になります |
| `max_tokens` / `temperature` | コマンドに指定する方法がないので、無視します |
| `max_retries` などのリトライ設定、`connection` | 無視します。ライブラリはリトライしません |
| `api_key` / `base_url` / `headers`、`extra`、`tools=`、`schema=`、`images=`、`request()` | 対応していません。`LLMConfigError`（`code="unsupported_option"`）になります |
| `models()` / `embed()` / `transcribe()` | 対応していません（`unsupported_models` / `unsupported_modality`） |
| `ChatResult.raw` | コマンドが出力した JSON です。`codex` は `{"events": [...]}` です |
| イベント | HTTP のイベントは出ません。`cache_hit` / `cache_error` / `log_error` だけです |

呼び出しのたびにコマンドを起動するので、API より時間がかかります。非同期で同時に呼ぶと、その数だけコマンドが動きます。`usage` には、コマンドが自分で付ける指示の分も含まれます。

## 料金

- `ANTHROPIC_API_KEY`、`OPENAI_API_KEY`、`GEMINI_API_KEY` など、API の料金がかかる原因になる環境変数は、コマンドに渡しません。
- `claude` と `codex` は、呼び出しのたびにログインの種類を調べ、サブスクのアカウントでなければ中止します（`cli_not_subscription`）。`agy` には調べる方法がないので、確認しません。
- 利用枠は、各サービスのほかの使い方と共通です。枠を超えたときに追加料金で使い続ける設定にしていると、料金がかかることがあります。
- 自分のアカウントで、自分のために使うことを想定しています。他人に提供するアプリやサーバーでは、API キーを使うプロバイダーを選んでください。使う前に各サービスの利用規約を確認してください。

## 安全のための制限

これらのコマンドは、本来はファイルの操作やコマンドの実行もするエージェントです。ここでは文章の答えだけを得るため、空の一時フォルダで動かし、次のように制限します。

- `claude-code`: ツールをすべて外し、個人の設定やプラグインも読み込みません。
- `codex`: 読み取り専用で動かし、コマンドの実行、連携サービス、プラグインなどを無効にします。個人の設定と `AGENTS.md` も読み込みません。
- `agy`: ツールを外せないため、コマンドの実行、ファイルの読み書き、URL の読み取り、MCP を拒否する設定で動かします。**それ以外のツール（ウェブ検索やブラウザー操作など）と個人の設定は有効なままです。** 問い合わせの内容は、`agy` の会話の履歴に残ります。

信頼できない文章（受け取ったメールやウェブページなど）を渡すときは、`agy` を避けてください。制限はコマンドの機能に頼っているので、コマンドの更新で変わる可能性があります。

## うまくいかないとき

| `code` | 原因と対処 |
|---|---|
| `cli_not_found` | コマンドが見つかりません。インストールし、PATH が通っているか確認します |
| `cli_not_logged_in` | ログインしていません。表の方法でログインします |
| `cli_not_subscription` | API キーなどでログインしています。サブスクのアカウントでログインし直します |
| `cli_login_unknown` | `claude auth status` の結果を読み取れません。コマンドを更新します |
| `timeout` | 時間内に終わりませんでした。`timeout=` を大きくします |
| `cli_error` | コマンドがエラーになりました。メッセージの後半が、コマンドの出したエラーです。モデル名の誤りや、利用枠を使い切った場合もここに入ります |

動作は macOS で、Claude Code 2.1.358、Codex CLI 0.180.0、Antigravity CLI 1.6.5 を使って確認しています。Windows では確認していません。
