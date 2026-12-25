"""httpx による送受信、SSE パーサー、リトライ。

httpx の例外は、ここで自前の例外に変換して外に出さない。

Layout: pure helpers and state machines live in `_sansio`. `_ClientCore` holds the
state and I/O-free behaviour shared by the sync client (`BaseClient`, here) and the
async one (`_AsyncBaseClient`, in `_async_http.py`); each of those is a thin shell that
only performs the I/O (`_open` / `_aopen`, sleeping, streams, closing).
"""

from __future__ import annotations

import json
import os
import random
import time
from typing import Any, Dict, Iterable, Iterator, List, Mapping, Optional, Tuple

import httpx

# Pure helpers, constants and state machines live in `_sansio`; every name that used to
# be defined here is re-exported so existing imports keep working.
from ._sansio import (  # noqa: F401
    _CONNECT_STAGE_ERRORS,
    _DEFAULT_RETRY_AFTER_MAX,
    _MAX_RESPONSE_BYTES,
    _MAX_SSE_EVENT_BYTES,
    _MAX_SSE_LINE_BYTES,
    _RETRY_STATUS,
    _STREAM_BUFFER_LIMIT,
    ChunkLogRecorder,
    RetryDecision,
    RetryMachine,
    StreamRecorder,
    _StreamAccumulator,
    _check_retry_after_max,
    _is_retryable_transport_error,
    _is_terminal_event,
    _mask_url,
    _merge_headers,
    _missing_key_error,
    _retry_after_delay,
    _should_retry_status,
    _stream_item_size,
    _too_large,
    _transport_reason,
    _user_agent,
    apply_header_options,
    build_auth_header,
    error_message,
    retry_delay,
)

from .cache import CACHE_NOT_SET, SQLiteCache, cache_key, resolve_cache
from ._connection import build_httpx_kwargs, resolve_connection
from ._events import (
    EventDispatcher,
    _CallMeta,
    cache_hit_payload,
    note_request_error,
    note_stream_error,
    request_id_of,
    retry_payload,
)
from ._io_errors import report_io_error
from .log import LOG_NOT_SET, resolve_log
from .errors import (
    APIConnectionError,
    APITimeoutError,
    APIStatusError,
    LLMConfigError,
    LLMError,
    is_insufficient_credits,
    status_error_class,
)
from .lang import t
from .types import ChatChunk, ChatResult, SSEEvent, Usage

def _declared_too_large(resp: httpx.Response) -> bool:
    """True if the Content-Length header parses to an int over the response cap."""
    try:
        return int(resp.headers.get("content-length", "")) > _MAX_RESPONSE_BYTES
    except ValueError:
        return False


class _ResponseBuffer:
    """Collect decoded response bytes up to the shared response limit."""

    def __init__(self, lang: Optional[str]) -> None:
        self.lang = lang
        self.buffer = bytearray()

    def add(self, chunk: bytes) -> None:
        if len(self.buffer) + len(chunk) > _MAX_RESPONSE_BYTES:
            raise _too_large(_MAX_RESPONSE_BYTES, self.lang)
        self.buffer.extend(chunk)

    def content(self) -> bytes:
        return bytes(self.buffer)


class _SSELines:
    """Split response bytes without buffering an unbounded line."""

    def __init__(self, lang: Optional[str], encoding: str = "utf-8") -> None:
        self._lang = lang
        self._encoding = encoding
        self._line = bytearray()
        self._after_cr = False

    def feed(self, chunk: bytes) -> Iterator[str]:
        start = 0
        if self._after_cr and chunk:
            if chunk.startswith(b"\n"):
                start = 1
            self._after_cr = False
        while start < len(chunk):
            cr = chunk.find(b"\r", start)
            lf = chunk.find(b"\n", start)
            ends = [i for i in (cr, lf) if i >= 0]
            end = min(ends) if ends else len(chunk)
            if len(self._line) + end - start > _MAX_SSE_LINE_BYTES:
                raise _too_large(_MAX_SSE_LINE_BYTES, self._lang)
            self._line.extend(chunk[start:end])
            if end == len(chunk):
                break
            yield self._line.decode(self._encoding, errors="replace")
            self._line.clear()
            start = end + 1
            if chunk[end] == 13:
                if start == len(chunk):
                    self._after_cr = True
                elif chunk[start] == 10:
                    start += 1

    def flush(self) -> Iterator[str]:
        if self._line:
            yield self._line.decode(self._encoding, errors="replace")
            self._line.clear()


def _iter_sse_lines(resp: httpx.Response, lang: Optional[str]) -> Iterator[str]:
    lines = _SSELines(lang, resp.encoding or "utf-8")
    for chunk in resp.iter_bytes():
        yield from lines.feed(chunk)
    yield from lines.flush()


class _SSEDecoder:
    """Line-by-line SSE state machine, shared by the sync and async readers.

    Lines starting with `:` (comments) are ignored; an empty line completes an event.
    """

    def __init__(self, lang: Optional[str] = None) -> None:
        self._lang = lang
        self._event: Optional[str] = None
        self._data: list = []
        self._data_bytes = 0
        self._event_bytes = 0

    def feed(self, line: str) -> Optional[SSEEvent]:
        """Consume one line; return the event it completes, if any."""
        if len(line.encode("utf-8")) > _MAX_SSE_LINE_BYTES:
            raise _too_large(_MAX_SSE_LINE_BYTES, self._lang)
        if line == "":
            return self.flush()
        if line.startswith(":"):
            return None
        name, _, value = line.partition(":")
        if value.startswith(" "):
            value = value[1:]
        if name == "event":
            size = len(value.encode("utf-8"))
            if self._data_bytes + size > _MAX_SSE_EVENT_BYTES:
                raise _too_large(_MAX_SSE_EVENT_BYTES, self._lang)
            self._event, self._event_bytes = value, size
        elif name == "data":
            size = len(value.encode("utf-8")) + (1 if self._data else 0)
            if self._data_bytes + self._event_bytes + size > _MAX_SSE_EVENT_BYTES:
                raise _too_large(_MAX_SSE_EVENT_BYTES, self._lang)
            self._data_bytes += size
            self._data.append(value)
        return None

    def flush(self) -> Optional[SSEEvent]:
        """Return the pending event (if any) and reset the state."""
        ev = None
        if self._data or self._event is not None:
            ev = SSEEvent(self._event, "\n".join(self._data))
        self._event, self._data = None, []
        self._data_bytes = self._event_bytes = 0
        return ev


def iter_sse(lines: Iterable[str], lang: Optional[str] = None) -> Iterator[SSEEvent]:
    """行のイテレータから SSE イベントを取り出す。

    `:` で始まる行（コメント）は無視し、空行でイベントを確定する。
    """
    decoder = _SSEDecoder(lang)
    for line in lines:
        ev = decoder.feed(line)
        if ev is not None:
            yield ev
    ev = decoder.flush()
    if ev is not None:
        yield ev


def error_body(resp: httpx.Response) -> Any:
    """Parse an already-buffered error response: JSON if possible, otherwise text."""
    try:
        return resp.json()
    except ValueError:
        return resp.text


class _TaggedIter:
    """Iterator wrapper that exposes call metadata and forwards ``close()``.

    Generators cannot carry attributes, and a ``for`` loop does not call
    ``close()`` on a class iterator, so this wrapper is what ``stream_chat``
    returns and what recording iterators are wrapped in.
    """

    def __init__(
        self,
        inner: Iterator[Any],
        *,
        request_id: Optional[str],
        retries: int,
        started: Optional[float],
        method: Optional[str] = None,
        path: Optional[str] = None,
        status_code: Optional[int] = None,
        result_source: Optional[_StreamAccumulator] = None,
    ) -> None:
        self._inner = inner
        self._result_source = result_source
        self.request_id = request_id
        self.retries = retries
        self.started = started
        self.method = method
        self.path = path
        self.status_code = status_code
        self._closed = False

    def __iter__(self) -> "_TaggedIter":
        return self

    def __next__(self) -> Any:
        return next(self._inner)

    @property
    def result(self) -> Optional[ChatResult]:
        """The `ChatResult` of the whole stream once its terminal event was read, else None."""
        if self._result_source is not None:
            return self._result_source.build(self.request_id, self.retries)
        return getattr(self._inner, "result", None)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        close = getattr(self._inner, "close", None)
        if close is None:
            return
        try:
            close()
        except Exception:
            pass

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass


class _ReplayEvents:
    """SSE events replayed from the cache. Exposes the stored call metadata."""

    def __init__(self, events: list, request_id: Optional[str], retries: int) -> None:
        self._it = iter(events)
        self.request_id = request_id
        self.retries = retries
        self.started = None
        self.method = None
        self.path = None
        self.status_code = None

    def __iter__(self) -> "_ReplayEvents":
        return self

    def __next__(self) -> SSEEvent:
        return next(self._it)

    def close(self) -> None:
        pass


class _ClientCore:
    """State and I/O-free behaviour shared by the sync and async raw clients (internal).

    Holds the declared class attributes, the common initialisation, event listeners,
    header building, retry bookkeeping, error construction and response validation.
    The shells (`BaseClient` here, `_AsyncBaseClient` in `_async_http.py`) only add the
    parts that really send, sleep or close: `_make_client()`, `_open()` / `_aopen()`,
    `_sleep()` and the streams.
    """

    provider = ""
    default_base_url = ""
    api_key_env = ""
    api_key_env_fallbacks: Tuple[str, ...] = ()  # tried after `api_key_env`
    base_url_env = ""
    api_key_default: Optional[str] = None  # used when no key is given (local providers)
    api_key_optional = False
    # Declared attributes shared with the registry (see _providers.py).
    api_format = "openai"  # "openai" or "anthropic": body, parsing and auth behaviour
    auth_header = "Authorization"
    auth_scheme = "Bearer"  # "" sends the bare key as the header value
    fixed_headers: Mapping[str, str] = {}  # sent unless headers= overrides them
    # (constructor argument name, header name) pairs, e.g. OpenRouter's app_url.
    header_options: Tuple[Tuple[str, str], ...] = ()
    supports_models = True  # False: models() raises unsupported_models
    supports_audio = False  # True: LLM.transcribe() may use /audio/transcriptions
    supports_embeddings = True  # False: LLM.embed() raises unsupported_modality
    models_style = "openai"  # model-list format: "openai", "anthropic" or "google"
    # Name used to look up the model drop rules (None: this client's `provider`).
    rules_provider: Optional[str] = None

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: float = 600.0,
        max_retries: int = 2,
        headers: Optional[Dict[str, str]] = None,
        *,
        retry_read_timeout: bool = False,
        retry_after_max: float = _DEFAULT_RETRY_AFTER_MAX,
        lang: Optional[str] = None,
        cache: Any = CACHE_NOT_SET,
        log: Any = LOG_NOT_SET,
        transport: Any = None,
        connection: Optional[Mapping[str, Any]] = None,
        **header_values: Any,
    ) -> None:
        """`lang` はエラーメッセージの言語（`"ja"` / `"en"`）。None なら環境から判定する。

        `max_retries` はリトライ回数。通信エラーは、既定では接続段階の失敗（リクエストが
        サーバーに届いていないもの）だけをリトライする。`retry_read_timeout=True` にすると
        読み取りタイムアウトもリトライする（サーバーが生成を始めていれば二重課金になりうる）。
        `retry_after_max` は `retry-after` ヘッダーに従って待つ秒数の上限。

        `cache` は chat() の応答キャッシュ（True / パス / SQLiteCache / False / None。
        未指定なら `set_cache()` のグローバル設定に従う）。

        `log` は chat() の入出力ログ（True / パス / ログオブジェクト / False / None。
        未指定なら `set_log()` のグローバル設定に従う）。

        `transport` はテスト用（`httpx.MockTransport` を渡す。非同期版は非同期の transport）。

        `connection` は接続設定の dict（`set_connection()` の全体設定をキー単位で上書きする。
        `transport` 指定時は検証のみで httpx には適用しない）。
        """
        self.lang = lang
        _check_retry_after_max(retry_after_max, lang)
        self._events = EventDispatcher()
        self.cache = resolve_cache(cache, lang=lang)
        self.log = resolve_log(log, lang=lang)
        key = api_key
        for name in (self.api_key_env,) + self.api_key_env_fallbacks:
            key = key or os.environ.get(name)
        key = key or self.api_key_default
        if not key and not self.api_key_optional:
            raise _missing_key_error(self.provider, self.api_key_env, lang)
        self._api_key = key
        self.base_url = (
            base_url or (os.environ.get(self.base_url_env) if self.base_url_env else None)
            or self.default_base_url
        ).rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.retry_read_timeout = retry_read_timeout
        self.retry_after_max = retry_after_max
        self.connection = resolve_connection(connection, lang=lang)
        self._connect_timeout = self.connection["connect_timeout"]
        self._extra_headers = dict(headers or {})
        apply_header_options(self.header_options, header_values, self._extra_headers)
        self._client = self._make_client(transport)

    def _make_client(self, transport: Any) -> Any:
        """Create the httpx client (`httpx.Client` or `httpx.AsyncClient`) for this shell."""
        raise NotImplementedError

    def _client_kwargs(self, transport: Any) -> Dict[str, Any]:
        """Keyword arguments for the httpx client; a test transport skips the connection settings."""
        timeout = httpx.Timeout(self.timeout, connect=self._connect_timeout)
        if transport is not None:
            return {"transport": transport, "timeout": timeout}
        return {"timeout": timeout, **build_httpx_kwargs(self.connection, lang=self.lang)}

    def add_event_listener(self, event: Optional[str], listener: Any) -> None:
        """Register ``listener`` for ``event``, or for every event when ``event`` is None.

        ``listener(event, payload)`` is called synchronously with a plain dict.
        ``Exception`` raised by a listener is discarded and does not affect the
        request or later listeners. ``BaseException`` is not caught. The same
        function can be registered more than once; each registration is called.
        Listeners run in registration order.

        Unknown event names raise ``LLMConfigError`` (``code="invalid_event"``).
        See the package docs for event names and payload keys. Payloads never
        include the API key, authorization headers, or request/response bodies.
        """
        self._events.add(event, listener, self.lang)

    def remove_event_listener(self, event: Optional[str], listener: Any) -> None:
        """Remove one registration of ``listener`` for ``event``.

        The ``event`` argument must match the one passed to ``add_event_listener``
        (``None`` only removes an all-events registration). An unknown event name
        raises ``LLMConfigError`` (``code="invalid_event"``). Removing a listener
        that was not registered does nothing.
        """
        self._events.remove(event, listener, self.lang)

    def _emit(self, event: str, payload: Dict[str, Any]) -> None:
        self._events.emit(event, payload)

    def __repr__(self) -> str:
        return "%s(base_url=%r)" % (type(self).__name__, _mask_url(self.base_url))

    def _cache_context(self) -> Dict[str, Any]:
        """Return the client settings that can change a response for the same body.

        Part of the cache key, so cached entries are not shared across different
        endpoints, API keys or header configurations. Providers add their own settings.
        The API key is mixed into the key hash separately (see `cache_key`) and is never
        stored.
        """
        context: Dict[str, Any] = {
            "base_url": self.base_url,
            "headers": _merge_headers(self._extra_headers),
        }
        if self.fixed_headers:  # registered providers only; built-ins keep their keys
            context["fixed_headers"] = _merge_headers(self.fixed_headers)
        return context

    def _headers(
        self, stream: bool, extra: Optional[Dict[str, str]], multipart: bool = False
    ) -> Dict[str, str]:
        h = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream" if stream else "application/json",
            "User-Agent": _user_agent(),
        }
        if multipart:
            del h["Content-Type"]  # httpx adds multipart/form-data with the boundary
        return _merge_headers(h, self._auth_headers(), self._extra_headers, extra or {})

    def _auth_headers(self) -> Dict[str, str]:
        raise NotImplementedError

    def _t(self, msg_id: str, **params: Any) -> str:
        return t(msg_id, self.lang, **params)

    def _hint(self, status: int, body: Any = None) -> Optional[str]:
        if is_insufficient_credits(status, body):
            return self._t("hint_credits")
        if status >= 500:
            return self._t("hint_server")
        if status in (400, 401, 403, 404, 429):
            return self._t("hint_%d" % status)
        return None

    def _random(self) -> float:
        # `random` is looked up at call time so patching it in the shell's module works.
        return random.random()

    def _retry_delay(self, attempt: int, retry_after: Optional[str]) -> float:
        return retry_delay(attempt, retry_after, self.retry_after_max, lambda: self._random())

    def _retry_machine(self) -> RetryMachine:
        """A fresh retry policy for one call, from the client's current settings."""
        return RetryMachine(
            self.max_retries, self.retry_after_max, delay_fn=lambda a, r: self._retry_delay(a, r)
        )

    def _prepare_retry(
        self,
        method: str,
        path: str,
        stream: bool,
        attempt: int,
        reason: str,
        status_code: Optional[int],
        request_id: Optional[str],
        retry_after: Optional[str] = None,
        delay: Optional[float] = None,
    ) -> float:
        """Emit the ``retry`` event and return the delay the shell must now sleep."""
        if delay is None:
            delay = self._retry_delay(attempt, retry_after)
        self._emit(
            "retry",
            retry_payload(
                self.provider,
                method,
                path,
                stream,
                attempt,
                self.max_retries,
                delay,
                reason,
                status_code,
                request_id,
            ),
        )
        return delay

    def _call_meta(
        self,
        method: str,
        path: str,
        stream: bool,
        started: float,
        attempt: int,
        resp: Optional[httpx.Response],
    ) -> _CallMeta:
        return _CallMeta(
            method=method,
            path=path,
            stream=stream,
            started=started,
            request_id=None if resp is None else request_id_of(resp.headers),
            retries=attempt,
            status_code=None if resp is None else resp.status_code,
            latency=time.monotonic() - started,
        )

    def _emit_request_error(self, meta: _CallMeta, code: str) -> None:
        self._emit(
            "request_error",
            {
                "provider": self.provider,
                "method": meta.method,
                "path": meta.path,
                "stream": meta.stream,
                "attempt": meta.retries,
                "retries": meta.retries,
                "status_code": meta.status_code,
                "request_id": meta.request_id,
                "latency": meta.latency,
                "code": code,
            },
        )

    def _emit_connection_error(
        self,
        exc: BaseException,
        *,
        method: str,
        path: str,
        stream: bool,
        attempt: int,
        request_id: Optional[str],
        status_code: Optional[int],
        latency: float,
        code: str,
    ) -> None:
        self._emit(
            "connection_error",
            {
                "provider": self.provider,
                "method": method,
                "path": path,
                "stream": stream,
                "attempt": attempt,
                "retries": attempt,
                "status_code": status_code,
                "request_id": request_id,
                "latency": latency,
                "code": code,
                "reason": _transport_reason(exc),
            },
        )

    def _validate_json_response(self, resp: httpx.Response, meta: _CallMeta) -> Dict[str, Any]:
        """Check a buffered non-stream response and return its JSON object.

        Raises `LLMError` (`response_too_large` / `invalid_json_response`) and emits
        `request_error` first. Does not close `resp`; the shell does.
        """
        if len(resp.content) > _MAX_RESPONSE_BYTES:
            self._emit_request_error(meta, "response_too_large")
            raise _too_large(_MAX_RESPONSE_BYTES, self.lang)
        try:
            value = resp.json()
        except ValueError as e:
            self._emit_request_error(meta, "invalid_json_response")
            raise LLMError(
                self._t("invalid_json_response", preview=resp.text[:200]),
                code="invalid_json_response",
            ) from e
        if not isinstance(value, dict):
            # Valid JSON but not an object (array, scalar, null).
            self._emit_request_error(meta, "invalid_json_response")
            raise LLMError(
                self._t("invalid_json_response", preview=resp.text[:200]),
                code="invalid_json_response",
            )
        return value

    def _make_error(self, resp: httpx.Response) -> APIStatusError:
        body = error_body(resp)
        msg = error_message(body)
        message = self._t("api_error", provider=self.provider, status=resp.status_code)
        if msg:
            message += ": " + msg  # the API's own message is not translated
        hint = self._hint(resp.status_code, body)
        if hint:
            message += "\n" + hint
        return status_error_class(resp.status_code, body)(
            message,
            status_code=resp.status_code,
            body=body,
            provider=self.provider,
            request_id=request_id_of(resp.headers),
            headers=dict(resp.headers),
        )


class BaseClient(_ClientCore):
    """Shared raw HTTP layer for the provider clients (synchronous shell)."""

    def _make_client(self, transport: Any) -> httpx.Client:
        return httpx.Client(**self._client_kwargs(transport))

    def close(self) -> None:
        """内部の HTTP クライアントを閉じる。"""
        self._client.close()

    def _cache_lookup(self, body: Dict[str, Any]) -> Optional[ChatResult]:
        """Return the cached result for this request body, or None (miss or cache failure)."""
        if self.cache is None:
            return None
        try:
            key = cache_key(self.provider, body, self._cache_context(), self._api_key)
            if isinstance(self.cache, SQLiteCache):
                return self.cache.get(key, secret=self._api_key)
            return self.cache.get(key)
        except Exception as exc:
            report_io_error(self, self.cache, "cache", "lookup", exc)
            return None

    def _cache_store(self, body: Dict[str, Any], result: ChatResult) -> None:
        """Store a result in the cache, ignoring cache failures."""
        if self.cache is None:
            return
        try:
            key = cache_key(self.provider, body, self._cache_context(), self._api_key)
            if isinstance(self.cache, SQLiteCache):
                self.cache.put(key, self.provider, result, secret=self._api_key)
            else:
                self.cache.put(key, self.provider, result)
        except Exception as exc:
            report_io_error(self, self.cache, "cache", "store", exc)

    def _lookup_chat_cache(self, body: Dict[str, Any]) -> Optional[ChatResult]:
        """Return a cached chat result and emit ``cache_hit``, or None on a miss."""
        cached = self._cache_lookup(body)
        if cached is None:
            return None
        self._emit("cache_hit", cache_hit_payload(self.provider, False, body.get("model"), cached))
        return cached

    def _log_call(
        self, body: Dict[str, Any], response: Any, *, stream: bool = False, cached: bool = False
    ) -> None:
        """Write one record to the log, ignoring log failures."""
        if self.log is None:
            return
        try:
            self.log.write(
                self.provider, body.get("model"), body, response, stream=stream, cached=cached
            )
        except Exception as exc:
            report_io_error(self, self.log, "log", "write", exc)

    def _log_chunks(
        self, body: Dict[str, Any], chunks: Iterator[ChatChunk], cached: bool
    ) -> Iterator[ChatChunk]:
        """Pass chunks through and log the whole stream once it has been read to the end."""
        if self.log is None:
            yield from chunks
            return
        recorder = ChunkLogRecorder(_STREAM_BUFFER_LIMIT)
        for chunk in chunks:
            recorder.observe(chunk)
            yield chunk
        self._log_call(body, recorder.response(), stream=True, cached=cached)

    def _stream_events(
        self, path: str, body: Dict[str, Any], timeout: Optional[float] = None
    ) -> Tuple[Iterator[SSEEvent], bool]:
        """`request_stream()` with the response cache: replay a hit, record a miss.

        A stream is stored only when it was read to the end (or up to its terminal event),
        as a `ChatResult` whose `raw["events"]` holds the SSE events.
        Returns the events and whether they were replayed from the cache.
        The iterator exposes `request_id` and `retries` (and `started` for a live stream).
        """
        cached = self._cache_lookup(body)
        if cached is not None and isinstance(cached.raw.get("events"), list):
            replay = [SSEEvent(e.get("event"), e.get("data", "")) for e in cached.raw["events"]]
            self._emit(
                "cache_hit", cache_hit_payload(self.provider, True, body.get("model"), cached)
            )
            return _ReplayEvents(replay, cached.request_id, cached.retries), True
        events = self.request_stream(path, body, timeout=timeout)
        if self.cache is None:
            return events, False
        recorded = self._record_events(events, body)
        return (
            _TaggedIter(
                recorded,
                request_id=events.request_id,
                retries=events.retries,
                started=events.started,
                method=events.method,
                path=events.path,
                status_code=events.status_code,
            ),
            False,
        )

    def _record_events(self, events: "_EventStream", body: Dict[str, Any]) -> Iterator[SSEEvent]:
        # Parsers stop at the terminal event and close this generator early, so only
        # a terminal event marks the stream complete. EOF without one (a cut-off
        # stream), errors and early stops are not stored.
        recorder = StreamRecorder(_STREAM_BUFFER_LIMIT)
        try:
            for ev in events:
                recorder.observe(ev)
                yield ev
        finally:
            # Close even when the caller stops early, so the response is released now.
            # The latency is measured before closing, as it always was.
            stored = recorder.finish(events.started, events.request_id, events.retries)
            close = getattr(events, "close", None)
            if close is not None:
                close()
            if stored is not None:
                self._cache_store(body, stored)

    def __enter__(self) -> "BaseClient":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # --- 生レイヤー -----------------------------------------------------------

    def request(
        self,
        path: str,
        body: Optional[Dict[str, Any]] = None,
        *,
        method: str = "POST",
        headers: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = None,
        files: Optional[Dict[str, Tuple[str, bytes, str]]] = None,
        form_data: Optional[List[Tuple[str, str]]] = None,
    ) -> Dict[str, Any]:
        """Send JSON and return the response JSON (dict) unchanged.

        Response headers are not part of the return value. Listen for the
        ``response`` event, or use ``chat()``, to read ``request_id``.

        To upload a file, pass ``files`` ({field: (filename, bytes, media_type)}) and
        optionally ``form_data`` ([(name, value), ...]; a name may repeat) with
        ``body=None``. The request is then multipart/form-data and the JSON
        ``Content-Type`` is not set (httpx adds the boundary). With ``form_data``
        alone (no ``files``), the fields go as application/x-www-form-urlencoded.
        """
        value, _meta = self._read_json(
            path,
            body,
            method=method,
            headers=headers,
            timeout=timeout,
            files=files,
            form_data=form_data,
        )
        return value

    def _read_json(
        self,
        path: str,
        body: Optional[Dict[str, Any]] = None,
        *,
        method: str = "POST",
        headers: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = None,
        files: Optional[Dict[str, Tuple[str, bytes, str]]] = None,
        form_data: Optional[List[Tuple[str, str]]] = None,
    ) -> Tuple[Dict[str, Any], _CallMeta]:
        """Like ``request()``, but also return call metadata for ``chat()``."""
        resp, meta = self._open(
            method, path, body, headers, timeout, stream=False, files=files, form_data=form_data
        )
        try:
            return self._validate_json_response(resp, meta), meta
        finally:
            resp.close()

    def request_stream(
        self,
        path: str,
        body: Optional[Dict[str, Any]] = None,
        *,
        headers: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> "_EventStream":
        """Send JSON and yield SSE events. HTTP errors are raised by this call.

        The returned stream has ``request_id`` and ``retries`` as soon as this
        returns (response headers have been received). It closes the response
        when read to the end, on error, or on ``close()``. Call ``close()`` to
        stop early (a stream that is dropped without ``close()`` is also closed
        when it is garbage-collected).
        """
        resp, meta = self._open("POST", path, body, headers, timeout, stream=True)
        return _EventStream(self, resp, meta)

    # --- 内部 -----------------------------------------------------------------

    def _sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def _emit_retry(
        self,
        method: str,
        path: str,
        stream: bool,
        attempt: int,
        reason: str,
        status_code: Optional[int],
        request_id: Optional[str],
        retry_after: Optional[str] = None,
        delay: Optional[float] = None,
    ) -> None:
        """Tell listeners, then sleep. The delay in the payload is what we sleep."""
        delay = self._prepare_retry(
            method, path, stream, attempt, reason, status_code, request_id, retry_after, delay
        )
        self._sleep(delay)

    def _open(
        self,
        method: str,
        path: str,
        body: Optional[Dict[str, Any]],
        headers: Optional[Dict[str, str]],
        timeout: Optional[float],
        stream: bool,
        files: Optional[Dict[str, Tuple[str, bytes, str]]] = None,
        form_data: Optional[List[Tuple[str, str]]] = None,
    ) -> Tuple[httpx.Response, _CallMeta]:
        url = self.base_url + "/" + path.lstrip("/")
        multipart = files is not None or form_data is not None
        if multipart and body is not None:
            raise LLMConfigError(self._t("invalid_multipart_body"), code="invalid_option")
        content = (
            None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        )
        kwargs: Dict[str, Any] = {}
        if timeout is not None:
            kwargs["timeout"] = httpx.Timeout(timeout, connect=self._connect_timeout)
        if multipart:
            # httpx builds the multipart body (with its own boundary) for every attempt;
            # the parts are bytes, so each retry can resend them.
            fields: Dict[str, List[str]] = {}
            for field, value in form_data or []:
                fields.setdefault(field, []).append(value)
            kwargs["data"] = fields
            kwargs["files"] = files or {}
        started = time.monotonic()
        attempt = 0
        machine = self._retry_machine()
        while True:
            try:
                req = self._client.build_request(
                    method,
                    url,
                    content=content,
                    headers=self._headers(stream, headers, multipart=multipart),
                    **kwargs,
                )
            except httpx.InvalidURL as e:
                raise LLMConfigError(
                    self._t("invalid_url", url=_mask_url(url)), code="invalid_url"
                ) from e
            resp = None
            try:
                # Always send with stream=True so Content-Length can be checked before
                # a non-stream body is read.
                resp = self._client.send(req, stream=True)
                if resp.status_code >= 400 or not stream:
                    try:
                        if _declared_too_large(resp):
                            raise _too_large(_MAX_RESPONSE_BYTES, self.lang)
                        buffer = _ResponseBuffer(self.lang)
                        for chunk in resp.iter_bytes():
                            buffer.add(chunk)
                        resp._content = buffer.content()
                    except LLMError:
                        meta = self._call_meta(method, path, stream, started, attempt, resp)
                        resp.close()
                        self._emit_request_error(meta, "response_too_large")
                        raise
            except httpx.RequestError as e:
                if resp is not None:
                    resp.close()
                decision = machine.on_transport_error(
                    _is_retryable_transport_error(e, self.retry_read_timeout),
                    _transport_reason(e),
                )
                if decision is not None:
                    self._emit_retry(
                        method, path, stream, decision.attempt, decision.reason, None, None,
                        delay=decision.delay,
                    )
                    attempt = machine.attempt
                    continue
                latency = time.monotonic() - started
                if isinstance(e, httpx.TimeoutException):
                    err: APIConnectionError = APITimeoutError(
                        self._t("timeout"),
                        code="timeout",
                        provider=self.provider,
                        request_id=None,
                        retries=attempt,
                        latency=latency,
                    )
                else:
                    err = APIConnectionError(
                        self._t("connection_error", detail=e),
                        code="connection_error",
                        provider=self.provider,
                        request_id=None,
                        retries=attempt,
                        latency=latency,
                    )
                self._emit_connection_error(
                    e,
                    method=method,
                    path=path,
                    stream=stream,
                    attempt=attempt,
                    request_id=None,
                    status_code=None,
                    latency=latency,
                    code=err.code or "connection_error",
                )
                raise err from e

            if resp.status_code < 400:
                meta = self._call_meta(method, path, stream, started, attempt, resp)
                self._emit(
                    "response",
                    {
                        "provider": self.provider,
                        "method": method,
                        "path": path,
                        "stream": stream,
                        "attempt": attempt,
                        "retries": attempt,
                        "status_code": resp.status_code,
                        "request_id": meta.request_id,
                        "latency": meta.latency,
                        "cached": False,
                    },
                )
                return resp, meta
            decision = machine.on_status(
                resp.status_code, error_body(resp), resp.headers.get("retry-after")
            )
            if decision is not None:
                retry_after = resp.headers.get("retry-after")
                status_code = resp.status_code
                request_id = request_id_of(resp.headers)
                resp.close()
                self._emit_retry(
                    method, path, stream, decision.attempt, decision.reason, status_code,
                    request_id, retry_after, delay=decision.delay,
                )
                attempt = machine.attempt
                continue
            try:
                err_status = self._make_error(resp)
                err_status.retries = attempt
                err_status.latency = time.monotonic() - started
                self._emit(
                    "http_error",
                    {
                        "provider": self.provider,
                        "method": method,
                        "path": path,
                        "stream": stream,
                        "attempt": attempt,
                        "retries": attempt,
                        "status_code": resp.status_code,
                        "request_id": err_status.request_id,
                        "latency": err_status.latency,
                    },
                )
                raise err_status
            finally:
                resp.close()


class _EventStream:
    """SSE events of one streaming response. Owns the `httpx.Response`.

    Closes the response when read to the end, on error, or on `close()`. Also closes
    it from `__del__`, for streams dropped without ever being read (a plain
    generator's `finally` would not run then).

    `request_id` and `retries` are available as soon as the stream is returned.
    A terminal SSE event followed by `close()` emits `stream_end`.
    """

    def __init__(self, client: BaseClient, resp: httpx.Response, meta: _CallMeta) -> None:
        self._client = client
        self._resp = resp
        self._sse = iter_sse(_iter_sse_lines(resp, client.lang), client.lang)
        self._meta = meta
        self.request_id = meta.request_id
        self.retries = meta.retries
        self.started = meta.started
        self.method = meta.method
        self.path = meta.path
        self.status_code = meta.status_code
        self._closed = False
        self._terminal = False
        self._errored = False
        self._end_emitted = False

    def __iter__(self) -> "_EventStream":
        return self

    def __next__(self) -> SSEEvent:
        if self._closed:
            raise StopIteration
        try:
            ev = next(self._sse)
        except StopIteration:
            self.close()
            raise
        except httpx.RequestError as e:
            self._fail_read(e)
        except LLMError as e:
            self._errored = True
            self.close()
            note_request_error(self._client, self, e.code)
            raise
        except BaseException:
            self._errored = True
            self.close()
            raise
        if _is_terminal_event(ev):
            self._terminal = True
        return ev

    def _fail_read(self, exc: httpx.RequestError) -> None:
        """Convert a mid-stream transport error, emit `connection_error`, and raise."""
        self._errored = True
        latency = time.monotonic() - self.started
        self.close()
        if isinstance(exc, httpx.TimeoutException):
            err: APIConnectionError = APITimeoutError(
                self._client._t("stream_timeout"),
                code="timeout",
                provider=self._client.provider,
                request_id=self.request_id,
                retries=self.retries,
                latency=latency,
            )
        else:
            err = APIConnectionError(
                self._client._t("stream_connection_error", detail=exc),
                code="connection_error",
                provider=self._client.provider,
                request_id=self.request_id,
                retries=self.retries,
                latency=latency,
            )
        self._client._emit_connection_error(
            exc,
            method=self.method,
            path=self.path,
            stream=True,
            attempt=self.retries,
            request_id=self.request_id,
            status_code=self.status_code,
            latency=latency,
            code=err.code or "connection_error",
        )
        raise err from exc

    def close(self) -> None:
        """Close the stream and the response. Safe to call more than once.

        Best-effort cleanup: errors from closing are suppressed so httpx exceptions
        never leak and never mask the error that triggered the close. After a
        terminal SSE event, the first close emits `stream_end`.
        """
        if self._closed:
            return
        self._closed = True
        try:
            self._sse.close()
        except Exception:
            pass
        try:
            self._resp.close()
        except Exception:
            pass
        if self._terminal and not self._errored and not self._end_emitted:
            self._end_emitted = True
            self._client._emit(
                "stream_end",
                {
                    "provider": self._client.provider,
                    "request_id": self.request_id,
                    "retries": self.retries,
                    "latency": time.monotonic() - self.started,
                    "stream": True,
                    "complete": True,
                },
            )

    def __del__(self) -> None:
        # Last resort for a stream dropped without close(). Never raise from __del__.
        if getattr(self, "_closed", True):
            return
        try:
            self.close()
        except Exception:
            pass
