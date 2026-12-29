"""Providers that run an official command (`claude`, `codex`, `agy`) instead of calling an API.

They use the plan the command is logged in with, so no API key is needed. Each command is
really an agent that can edit files and run programs. Only a text answer is wanted here,
so it runs in an empty temporary directory with its tools switched off as far as the
command allows (`agy` can only deny them).

No HTTP is sent from this module. `CLIClient` and `_AsyncCLIClient` reuse the cache, log
and event handling of the HTTP clients; the command-specific parts are `_Command` classes.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from typing import Any, Dict, List, NamedTuple, NoReturn, Optional, Set, Tuple

from ._async_http import _AsyncBaseClient
from ._http import BaseClient
from ._singleflight import async_singleflight, singleflight
from .errors import APITimeoutError, LLMConfigError, LLMError
from .lang import t
from .types import ChatChunk, ChatResult, Usage, _optional_int

DEFAULT_MODEL = "default"  # "codex:default" leaves the model choice to the command
STATUS_TIMEOUT = 30.0  # seconds, for the short commands that only report a status

# Environment variables that could switch a command from the plan to billed API usage.
API_VARIABLES = frozenset({
    "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
    "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_FOUNDRY", "CLAUDE_CODE_USE_VERTEX",
    "CODEX_API_KEY", "OPENAI_API_KEY", "OPENAI_BASE_URL",
    "GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_APPLICATION_CREDENTIALS",
    "GOOGLE_GENAI_USE_VERTEXAI",
})  # fmt: skip

# Replaces the command's own system prompt, which describes a coding agent.
DEFAULT_SYSTEM = "You are a helpful assistant."
NO_TOOLS = "Do not use any tools. Answer with text only."
HISTORY_HEADER = (
    "The JSON array below is a conversation so far. "
    "Write the assistant's next message, and output only its text.\n\n"
)


class _Output(NamedTuple):
    status: int
    stdout: str
    stderr: str


class _Job:
    """The processes of one call. `cancel()` may be called from another thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: Optional["subprocess.Popen[bytes]"] = None
        self._cancelled = False

    def run(self, args: List[str], folder: str, text: str, timeout: Optional[float]) -> _Output:
        env = {k: v for k, v in os.environ.items() if k.upper() not in API_VARIABLES}
        with self._lock:
            if self._cancelled:
                raise LLMError("cancelled", code="cli_error")
            # A new session, so that kill() also reaches processes the command started.
            proc = subprocess.Popen(
                args,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=folder,
                env=env,
                start_new_session=True,
            )
            self._proc = proc
        try:
            out, err = proc.communicate(text.encode("utf-8", "replace"), timeout=timeout)
        except BaseException:  # timeout, or Ctrl-C (which the new session does not get)
            _kill(proc)
            try:
                proc.communicate(timeout=5)
            except (subprocess.TimeoutExpired, OSError, ValueError):
                pass
            raise
        finally:
            with self._lock:
                self._proc = None
        return _Output(proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace"))

    def cancel(self) -> None:
        with self._lock:
            self._cancelled = True
            if self._proc is not None:
                _kill(self._proc)


def _kill(proc: "subprocess.Popen[bytes]") -> None:
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()
    except OSError:
        pass  # already gone


class _Failed(Exception):
    """The command reported an error; the text is its own message (not translated)."""


class _Command:
    """What differs between the commands: arguments, login check and output format."""

    command = ""
    login = ""  # the command line that logs in

    def check_login(self, call: "_Call") -> None:
        """Raise unless the command is logged in with a plan (not an API key)."""

    def query(self, call: "_Call", model_args: List[str], system: str, prompt: str) -> Dict[str, Any]:
        """Ask once and return the command's JSON output."""
        raise NotImplementedError

    def parse(self, raw: Dict[str, Any]) -> ChatResult:
        raise NotImplementedError


class _Call:
    """One question: finds the command, checks the login and runs it in a temporary directory."""

    def __init__(self, cli: _Command, provider: str, lang: Optional[str], timeout: Optional[float], job: _Job) -> None:
        self.cli = cli
        self.provider = provider
        self.lang = lang
        self.timeout = timeout
        self.job = job
        self.started = time.monotonic()
        self.path = ""
        self.folder = ""

    def ask(self, model: str, system: str, prompt: str) -> Dict[str, Any]:
        path = shutil.which(self.cli.command)
        if path is None:
            raise self.config_error("cli_not_found")
        self.path = os.path.abspath(path)  # the working directory changes below
        model_args = [] if model == DEFAULT_MODEL else ["--model=" + model]
        try:
            with tempfile.TemporaryDirectory(prefix="llm-ai-api-", ignore_cleanup_errors=True) as folder:
                self.folder = folder
                # Checked on every call: the user may switch accounts at any time.
                self.cli.check_login(self)
                return self.cli.query(self, model_args, system, prompt)
        except subprocess.TimeoutExpired as e:
            raise APITimeoutError(
                t("cli_timeout", self.lang, command=self.cli.command),
                code="timeout",
                provider=self.provider,
                latency=time.monotonic() - self.started,
            ) from e
        except (OSError, _Failed) as e:
            raise LLMError(
                t("cli_error", self.lang, command=self.cli.command, detail=str(e) or "unknown error"),
                code="cli_error",
            ) from e

    def run(self, args: List[str], text: str = "", limit: Optional[float] = None) -> _Output:
        """Run the command within what is left of the timeout (at most `limit` seconds)."""
        if self.timeout is not None:  # None: no limit, as for the HTTP providers
            left = self.timeout - (time.monotonic() - self.started)
            if left <= 0:  # do not start a command only to kill it
                raise subprocess.TimeoutExpired(self.cli.command, self.timeout)
            limit = left if limit is None else min(left, limit)
        return self.job.run([self.path] + args, self.folder, text, limit)

    def write(self, name: str, text: str) -> str:
        path = os.path.join(self.folder, name)
        with open(path, "w", encoding="utf-8", errors="replace") as f:
            f.write(text)
        return path

    def config_error(self, code: str) -> LLMConfigError:
        return LLMConfigError(
            t(code, self.lang, command=self.cli.command, login=self.cli.login), code=code
        )


def _json_lines(output: str) -> List[Dict[str, Any]]:
    """The JSON objects in the output, one per line; anything else is skipped."""
    items = []
    for line in output.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            items.append(item)
    return items


def _last_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else ""


def _dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


class _ClaudeCode(_Command):
    command = "claude"
    login = "claude auth login"

    def check_login(self, call: _Call) -> None:
        output = call.run(["auth", "status"], limit=STATUS_TIMEOUT)
        try:
            status = json.loads(output.stdout)
            logged_in, method = status["loggedIn"], status.get("authMethod")
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            raise call.config_error("cli_login_unknown") from e
        if not logged_in:
            raise call.config_error("cli_not_logged_in")
        # "oauth_token" is a plan token made by `claude setup-token`.
        if method not in ("claude.ai", "oauth_token"):
            raise call.config_error("cli_not_subscription")

    def query(self, call: _Call, model_args: List[str], system: str, prompt: str) -> Dict[str, Any]:
        system_path = call.write("system.txt", system or DEFAULT_SYSTEM)
        output = call.run(
            [
                "-p", "--safe-mode", "--tools", "", "--strict-mcp-config",
                "--setting-sources", "", "--disable-slash-commands",
                "--no-session-persistence", "--output-format=json",
                "--system-prompt-file", system_path, *model_args,
            ],
            prompt,
        )  # fmt: skip
        items = [i for i in _json_lines(output.stdout) if i.get("type") == "result"]
        raw = items[-1] if items else {}
        text = raw.get("result")
        if output.status != 0 or raw.get("is_error") or not isinstance(text, str):
            raise _Failed(text if isinstance(text, str) and text else _last_line(output.stderr))
        return raw

    def parse(self, raw: Dict[str, Any]) -> ChatResult:
        usage = _dict(raw.get("usage"))
        models = list(_dict(raw.get("modelUsage")))
        return ChatResult(
            text=raw["result"],
            model=models[0] if len(models) == 1 else None,
            stop_reason=raw.get("stop_reason"),
            usage=Usage(
                _optional_int(usage.get("input_tokens")),
                _optional_int(usage.get("output_tokens")),
                cache_read_tokens=_optional_int(usage.get("cache_read_input_tokens")),
                cache_creation_tokens=_optional_int(usage.get("cache_creation_input_tokens")),
            ) if usage else None,
            raw=raw,
        )


class _Codex(_Command):
    command = "codex"
    login = "codex login"

    # Left on, these would let it reach connected services such as mail.
    features = frozenset({
        "apps", "browser_use", "code_mode_host", "computer_use", "goals", "hooks",
        "image_generation", "memories", "multi_agent", "plugins", "shell_tool",
        "tool_suggest", "unified_exec", "view_image",
    })  # fmt: skip

    def check_login(self, call: _Call) -> None:
        output = call.run(["login", "status"], limit=STATUS_TIMEOUT)
        if output.status != 0:
            raise call.config_error("cli_not_logged_in")
        if "ChatGPT" not in output.stdout + output.stderr:
            raise call.config_error("cli_not_subscription")

    def _known_features(self, call: _Call) -> Set[str]:
        """The features to disable that this version has (an unknown name is an error)."""
        output = call.run(["features", "list"], limit=STATUS_TIMEOUT)
        names = {line.split()[0] for line in output.stdout.splitlines() if line.strip()}
        if output.status != 0 or not names & self.features:
            raise _Failed("could not read `codex features list`")
        return names & self.features

    def query(self, call: _Call, model_args: List[str], system: str, prompt: str) -> Dict[str, Any]:
        system_path = call.write("system.txt", "%s\n\n%s\n" % (system or DEFAULT_SYSTEM, NO_TOOLS))
        output = call.run(
            [
                "exec", "--json", "--sandbox=read-only", "--skip-git-repo-check",
                "--ephemeral", "--ignore-user-config", "--ignore-rules",
                "--color=never", "--web-search=disabled", "--no-subagents",
                *("--disable=" + name for name in sorted(self._known_features(call))),
                "-c", "approval_policy=never",
                "-c", "project_doc_max_bytes=0",  # do not read AGENTS.md
                "-c", "model_instructions_file=" + json.dumps(system_path),
                *model_args, "-",
            ],
            prompt,
        )  # fmt: skip
        events = _json_lines(output.stdout)
        done = any(e.get("type") == "turn.completed" for e in events)
        if output.status != 0 or not done:
            # A failure before the turn starts may only have top-level "error" events. The
            # last one counts: earlier ones can be progress such as "Reconnecting... 1/5".
            latest = events[::-1]
            errors = [_dict(e.get("error")).get("message") for e in latest if e.get("type") == "turn.failed"]
            errors += [e.get("message") for e in latest if e.get("type") == "error"]
            raise _Failed(next((str(m) for m in errors if m), "") or _last_line(output.stderr))
        return {"events": events}

    def parse(self, raw: Dict[str, Any]) -> ChatResult:
        text, usage = "", {}
        for event in raw["events"]:
            item = _dict(event.get("item"))
            if event.get("type") == "item.completed" and item.get("type") == "agent_message":
                text = str(item.get("text") or "")  # the last message is the answer
            elif event.get("type") == "turn.completed":
                usage = _dict(event.get("usage"))
        return ChatResult(
            text=text,
            usage=Usage(
                _optional_int(usage.get("input_tokens")),
                _optional_int(usage.get("output_tokens")),
                cache_read_tokens=_optional_int(usage.get("cached_input_tokens")),
                cache_creation_tokens=_optional_int(usage.get("cache_write_input_tokens")),
                reasoning_tokens=_optional_int(usage.get("reasoning_output_tokens")),
            ) if usage else None,
            raw=raw,
        )


class _Agy(_Command):
    """Antigravity. It has no way to report the kind of login, so that is not checked."""

    command = "agy"
    login = "agy login"

    # Tools cannot be removed, only denied. Without this it reads and writes files
    # without asking.
    settings = {
        "permissions": {
            "allow": [],
            "ask": [],
            "deny": [
                "command(*)", "execute_url(*)", "mcp(*)",
                "read_file(*)", "read_url(*)", "write_file(*)",
            ],
        }
    }  # fmt: skip

    def query(self, call: _Call, model_args: List[str], system: str, prompt: str) -> Dict[str, Any]:
        settings_path = call.write("settings.json", json.dumps(self.settings))
        # There is no option for a system prompt, so it goes in front of the question.
        content = "%s\n\n%s\n\n%s" % (system or DEFAULT_SYSTEM, NO_TOOLS, prompt)
        message = {"event": "user", "message": {"role": "user", "content": content}}
        output = call.run(
            [
                "--sandbox", "--disable-slash-commands", "--settings", settings_path,
                "--input-format=stream-json", "--output-format=stream-json",
                *model_args, "-p", "",
            ],
            json.dumps(message) + "\n",
        )  # fmt: skip
        results = [i["result"] for i in _json_lines(output.stdout) if isinstance(i.get("result"), dict)]
        raw = results[-1] if results else {}
        if output.status != 0 or raw.get("status") != "SUCCESS":
            error = str(raw.get("error") or "").strip()
            raise _Failed(error.splitlines()[0] if error else _last_line(output.stderr))
        return raw

    def parse(self, raw: Dict[str, Any]) -> ChatResult:
        usage = _dict(raw.get("usage"))
        return ChatResult(
            text=str(raw.get("response") or "").strip(),  # the command adds a line break
            usage=Usage(
                _optional_int(usage.get("input_tokens")),
                _optional_int(usage.get("output_tokens")),
                cache_read_tokens=_optional_int(usage.get("cache_read_tokens")),
                reasoning_tokens=_optional_int(usage.get("thinking_tokens")),
            ) if usage else None,
            raw=raw,
        )


class _CLIStream:
    """The finished answer as a one-item stream, for both `for` and `async for`."""

    def __init__(self, result: ChatResult) -> None:
        self._answer = result
        self._chunk: Optional[ChatChunk] = ChatChunk(text=result.text, raw=result.raw)
        self.result: Optional[ChatResult] = None  # set at the end, as for other streams
        self.request_id = result.request_id
        self.retries = result.retries
        self._closed = False

    def __iter__(self) -> "_CLIStream":
        return self

    def __next__(self) -> ChatChunk:
        if self._closed:
            raise StopIteration
        chunk, self._chunk = self._chunk, None
        if chunk is None:
            self.result = self._answer
            raise StopIteration
        return chunk

    def __aiter__(self) -> "_CLIStream":
        return self

    async def __anext__(self) -> ChatChunk:
        try:
            return self.__next__()
        except StopIteration:
            raise StopAsyncIteration from None

    def close(self) -> None:
        """Stop the stream (the command has already ended, so there is nothing to release)."""
        self._closed = True

    async def aclose(self) -> None:
        """Same as `close()`."""
        self.close()


class _NoHTTP:
    """Stands in for the httpx client, which these providers do not have."""

    def close(self) -> None:
        pass

    async def aclose(self) -> None:
        pass


class _CLIMixin:
    """Behaviour shared by the sync and async clients."""

    cli: _Command
    # Declared attributes (see `_ClientCore`).
    provider = ""
    api_key_optional = True
    supports_models = False
    supports_embeddings = False
    lang: Optional[str]
    timeout: Optional[float]

    def __init__(self, **options: Any) -> None:
        # Ignoring these would silently use the plan instead of the key or server given.
        # Retry and connection settings are accepted, and have no effect.
        given = [n for n in ("api_key", "base_url", "headers", "transport") if options.get(n)]
        self.lang = options.get("lang")
        if given:
            self._unsupported(", ".join(n + "=" for n in given))
        super().__init__(**options)

    def _make_client(self, transport: Any) -> _NoHTTP:
        return _NoHTTP()

    def _auth_headers(self) -> Dict[str, str]:
        return {}

    def _unsupported(self, what: str) -> NoReturn:
        raise LLMConfigError(
            t("unsupported_option", self.lang, provider=self.provider, what=what),
            code="unsupported_option",
        )

    def _content_text(self, content: Any) -> str:
        if content is None:
            return ""
        if isinstance(content, str):
            return content
        texts = []
        for part in content if isinstance(content, list) else [content]:
            kind = part.get("type") if isinstance(part, dict) else type(part).__name__
            if kind != "text":
                self._unsupported("content: %s" % kind)
            texts.append(str(part.get("text") or ""))
        return "".join(texts)

    def _split(self, messages: List[Dict[str, Any]]) -> Tuple[str, str]:
        """Return `(system, prompt)`. A command takes one prompt, so a history is sent as JSON."""
        system, turns = [], []
        for message in messages:
            role = message.get("role")
            if role not in ("system", "developer", "user", "assistant"):
                self._unsupported("role: %s" % role)
            if message.get("tool_calls"):
                self._unsupported("tool_calls")
            text = self._content_text(message.get("content"))
            if role in ("system", "developer"):
                system.append(text)
            else:
                turns.append({"role": role, "content": text})
        if len(turns) == 1 and turns[0]["role"] == "user":
            prompt = turns[0]["content"]
        else:
            prompt = HISTORY_HEADER + json.dumps(turns, ensure_ascii=False)
        return "\n\n".join(system), prompt

    def _prepare_call(
        self, model: str, messages: List[Dict[str, Any]], extra: Optional[Dict[str, Any]]
    ) -> Tuple[Dict[str, Any], str, str]:
        """Check the arguments; return the body (for the cache and log), system and prompt."""
        if extra:  # also where schema= and tools= arrive
            self._unsupported(", ".join("extra[%r]" % key for key in extra))
        system, prompt = self._split(messages)
        return {"model": model, "messages": messages}, system, prompt

    def _run(
        self, model: str, system: str, prompt: str, timeout: Optional[float], job: _Job
    ) -> ChatResult:
        call = _Call(
            self.cli, self.provider, self.lang, self.timeout if timeout is None else timeout, job
        )
        result = self._with_message(self.cli.parse(call.ask(model, system, prompt)))
        if result.model is None and model != DEFAULT_MODEL:
            result.model = model
        result.latency = time.monotonic() - call.started
        return result

    @staticmethod
    def _with_message(result: ChatResult) -> ChatResult:
        """Set `message` (not stored in the cache), to append to the history."""
        result.message = {"role": "assistant", "content": result.text}
        return result


class CLIClient(_CLIMixin, BaseClient):
    """Synchronous client that runs `cli` once per call.

    `max_tokens` and `temperature` are ignored because the commands have no such
    options. `timeout` covers the whole call, not each operation.
    """

    def _open(self, *args: Any, **kwargs: Any) -> Any:
        self._unsupported("request()")

    def chat(
        self,
        model: str,
        messages: List[Dict[str, Any]],
        *,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        extra: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> ChatResult:
        """Ask once and return the answer."""
        body, system, prompt = self._prepare_call(model, messages, extra)
        with singleflight(self, body):
            cached = self._lookup_chat_cache(body)
            if cached is not None:
                self._log_call(body, cached.raw, cached=True)
                return self._with_message(cached)
            result = self._run(model, system, prompt, timeout, _Job())
            self._cache_store(body, result)
            self._log_call(body, result.raw)
            return result

    def stream_chat(self, model: str, messages: List[Dict[str, Any]], **options: Any) -> _CLIStream:
        """Like `chat()`; the whole answer arrives as one chunk."""
        return _CLIStream(self.chat(model, messages, **options))


class _AsyncCLIClient(_CLIMixin, _AsyncBaseClient):
    """Async client. The command is waited for in a thread and killed on cancellation."""

    async def _aopen(self, *args: Any, **kwargs: Any) -> Any:
        self._unsupported("request()")

    async def achat(
        self,
        model: str,
        messages: List[Dict[str, Any]],
        *,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        extra: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> ChatResult:
        """Ask once and return the answer."""
        body, system, prompt = self._prepare_call(model, messages, extra)
        async with async_singleflight(self, body):
            cached = await self._alookup_chat_cache(body)
            if cached is not None:
                await self._alog_call(body, cached.raw, cached=True)
                return self._with_message(cached)
            job = _Job()
            try:
                result = await asyncio.to_thread(self._run, model, system, prompt, timeout, job)
            except asyncio.CancelledError:
                job.cancel()
                raise
            await self._acache_store(body, result)
            await self._alog_call(body, result.raw)
            return result

    async def stream_chat(
        self, model: str, messages: List[Dict[str, Any]], **options: Any
    ) -> _CLIStream:
        """Like `achat()`; the whole answer arrives as one chunk."""
        return _CLIStream(await self.achat(model, messages, **options))


class ClaudeCodeClient(CLIClient):
    """Claude Code (`claude`), on a Claude plan."""

    provider = "claude-code"
    cli = _ClaudeCode()


class CodexClient(CLIClient):
    """Codex CLI (`codex`), on a ChatGPT plan."""

    provider = "codex"
    cli = _Codex()


class AgyClient(CLIClient):
    """Antigravity CLI (`agy`), on a Google plan."""

    provider = "agy"
    cli = _Agy()
