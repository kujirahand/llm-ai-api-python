"""Async HTTP layer (internal): httpx.AsyncClient, SSE reading, retries.

The async counterpart of `_http.BaseClient`. It is not exported; the public async API
is `LLM.aask()` / `achat()` / `aask_stream()` / `achat_stream()`.

The sync and async clients share one implementation of everything that does no I/O:
`_sansio` holds the pure helpers and state machines (retry policy, stream recorders,
size limits), and `_http._ClientCore` holds the state, headers, event emission, retry
bookkeeping, error construction and JSON validation. `_AsyncBaseClient` is a thin shell on
top: the `_aopen()` request loop, `asyncio.sleep`, cache/log file I/O in a worker thread,
and the async streams. Cancellation (`asyncio.CancelledError`) is never converted.

Streams are plain classes implementing `__anext__` / `aclose` rather than async
generators, so closing them never needs an `await` inside a generator's `finally`.
httpx exceptions are converted to package exceptions here and never escape.
"""

from __future__ import annotations

import asyncio
import json
import random
import time
import warnings
from typing import Any, AsyncIterable, AsyncIterator, Callable, Dict, List, Mapping, Optional, Tuple

import httpx

from . import _http
from ._events import (
    EventDispatcher,
    _CallMeta,
    cache_hit_payload,
    note_request_error,
    note_stream_error,
    request_id_of,
    retry_payload,
)
from ._http import (  # noqa: F401  (some names are kept importable from this module)
    ChunkLogRecorder,
    RetryMachine,
    StreamRecorder,
    retry_delay,
    _DEFAULT_RETRY_AFTER_MAX,
    _check_retry_after_max,
    _is_retryable_transport_error,
    _mask_url,
    _merge_headers,
    _is_terminal_event,
    _missing_key_error,
    _retry_after_delay,
    _should_retry_status,
    _transport_reason,
    _SSEDecoder,
    _user_agent,
    apply_header_options,
    error_body,
    error_message,
)
from ._connection import build_httpx_kwargs, resolve_connection
from .cache import CACHE_NOT_SET, SQLiteCache, cache_key, resolve_cache
from .errors import (
    APIConnectionError,
    APIStatusError,
    APIStreamError,
    APITimeoutError,
    LLMConfigError,
    LLMError,
    is_insufficient_credits,
    status_error_class,
)
from .lang import t
from .log import LOG_NOT_SET, resolve_log
from .types import ChatChunk, ChatResult, SSEEvent


async def _aiter_sse_lines(resp: httpx.Response, lang: Optional[str]) -> AsyncIterator[str]:
    lines = _http._SSELines(lang, resp.encoding or "utf-8")
    async for chunk in resp.aiter_bytes():
        for line in lines.feed(chunk):
            yield line
    for line in lines.flush():
        yield line


async def aiter_sse(
    lines: AsyncIterable[str], lang: Optional[str] = None
) -> AsyncIterator[SSEEvent]:
    """Async version of `iter_sse()`: yield SSE events from an async iterable of lines."""
    decoder = _SSEDecoder(lang)
    async for line in lines:
        ev = decoder.feed(line)
        if ev is not None:
            yield ev
    ev = decoder.flush()
    if ev is not None:
        yield ev


async def _close_quietly(it: Any) -> None:
    """Call `it.aclose()` if it exists, ignoring errors (best-effort cleanup)."""
    aclose = getattr(it, "aclose", None)
    if aclose is None:
        return
    try:
        await aclose()
    except Exception:
        pass


class _AsyncBaseClient(_http._ClientCore):
    """Async counterpart of `_http.BaseClient` (raw layer). Internal only.

    The declared attributes, `__init__` (same arguments as `BaseClient`; `transport` is an
    async transport for tests), listeners, headers and retry/error bookkeeping come from
    `_http._ClientCore`. This shell sends with `httpx.AsyncClient`, sleeps with asyncio
    and runs cache/log file I/O in a thread.
    """

    def _make_client(self, transport: Any) -> httpx.AsyncClient:
        return httpx.AsyncClient(**self._client_kwargs(transport))

    def _random(self) -> float:
        # `random` is looked up here at call time so patching it in this module still works.
        return random.random()

    async def aclose(self) -> None:
        """Close the internal HTTP client."""
        await self._client.aclose()

    async def __aenter__(self) -> "_AsyncBaseClient":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.aclose()

    # --- cache and log (same as BaseClient; file I/O runs in a thread) ---------

    async def _acache_lookup(self, body: Dict[str, Any]) -> Optional[ChatResult]:
        if self.cache is None:
            return None
        def lookup() -> Optional[ChatResult]:
            key = cache_key(self.provider, body, self._cache_context(), self._api_key)
            if isinstance(self.cache, SQLiteCache):
                return self.cache.get(key, secret=self._api_key)
            return self.cache.get(key)
        try:
            return await asyncio.to_thread(lookup)
        except Exception as exc:
            _http.report_io_error(self, self.cache, "cache", "lookup", exc)
            return None

    async def _acache_store(self, body: Dict[str, Any], result: ChatResult) -> None:
        if self.cache is None:
            return
        def store() -> None:
            key = cache_key(self.provider, body, self._cache_context(), self._api_key)
            if isinstance(self.cache, SQLiteCache):
                self.cache.put(key, self.provider, result, secret=self._api_key)
            else:
                self.cache.put(key, self.provider, result)
        try:
            await asyncio.to_thread(store)
        except Exception as exc:
            _http.report_io_error(self, self.cache, "cache", "store", exc)

    async def _alog_call(
        self, body: Dict[str, Any], response: Any, *, stream: bool = False, cached: bool = False
    ) -> None:
        if self.log is None:
            return
        try:
            await asyncio.to_thread(
                self.log.write, self.provider, body.get("model"), body, response,
                stream=stream, cached=cached
            )
        except Exception as exc:
            _http.report_io_error(self, self.log, "log", "write", exc)

    def _alog_chunks(
        self, chunks: Any, body: Dict[str, Any], cached: bool
    ) -> "_AsyncLoggedChunks":
        """Pass chunks through and log the whole stream once it has been read to the end."""
        return _AsyncLoggedChunks(self, chunks, body, cached)

    async def _alookup_chat_cache(self, body: Dict[str, Any]) -> Optional[ChatResult]:
        """Return a cached chat result and emit ``cache_hit``, or None on a miss."""
        cached = await self._acache_lookup(body)
        if cached is None:
            return None
        self._emit("cache_hit", cache_hit_payload(self.provider, False, body.get("model"), cached))
        return cached

    async def _astream_events(
        self, path: str, body: Dict[str, Any], timeout: Optional[float] = None
    ) -> Tuple[Any, bool]:
        """`request_stream()` with the response cache: replay a hit, record a miss.

        Returns the events (an async iterator with `aclose()`) and whether they were
        replayed from the cache. The iterator exposes `request_id` and `retries`.
        """
        cached = await self._acache_lookup(body)
        if cached is not None and isinstance(cached.raw.get("events"), list):
            replay = [SSEEvent(e.get("event"), e.get("data", "")) for e in cached.raw["events"]]
            self._emit(
                "cache_hit", cache_hit_payload(self.provider, True, body.get("model"), cached)
            )
            return _ReplayEvents(replay, cached.request_id, cached.retries), True
        events = await self.request_stream(path, body, timeout=timeout)
        if self.cache is None:
            return events, False
        return _AsyncRecordedEvents(self, events, body), False

    # --- raw layer -------------------------------------------------------------

    async def request(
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
        """Send JSON and return the response JSON (dict) as is.

        With `files` / `form_data` the request is multipart/form-data instead (see the
        sync `request()`).
        """
        value, _meta = await self._read_json(
            path,
            body,
            method=method,
            headers=headers,
            timeout=timeout,
            files=files,
            form_data=form_data,
        )
        return value

    async def _read_json(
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
        """Like ``request()``, but also return call metadata for ``achat()``."""
        resp, meta = await self._aopen(
            method, path, body, headers, timeout, stream=False, files=files, form_data=form_data
        )
        try:
            return self._validate_json_response(resp, meta), meta
        finally:
            await resp.aclose()

    async def request_stream(
        self,
        path: str,
        body: Optional[Dict[str, Any]] = None,
        *,
        headers: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> "_AsyncEventStream":
        """Send JSON and return the SSE events. HTTP errors are raised by this call.

        The returned stream has ``request_id`` and ``retries`` as soon as this returns.
        """
        resp, meta = await self._aopen("POST", path, body, headers, timeout, stream=True)
        return _AsyncEventStream(self, resp, meta)

    # --- internals -------------------------------------------------------------

    async def _sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)

    async def _emit_retry(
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
        delay = self._prepare_retry(
            method, path, stream, attempt, reason, status_code, request_id, retry_after, delay
        )
        await self._sleep(delay)

    async def _aopen(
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
                resp = await self._client.send(req, stream=True)
                if resp.status_code >= 400 or not stream:
                    try:
                        if _http._declared_too_large(resp):
                            raise _http._too_large(_http._MAX_RESPONSE_BYTES, self.lang)
                        buffer = _http._ResponseBuffer(self.lang)
                        async for chunk in resp.aiter_bytes():
                            buffer.add(chunk)
                        resp._content = buffer.content()
                    except LLMError:
                        meta = self._call_meta(method, path, stream, started, attempt, resp)
                        await resp.aclose()
                        self._emit_request_error(meta, "response_too_large")
                        raise
            except httpx.RequestError as e:
                if resp is not None:
                    await resp.aclose()
                decision = machine.on_transport_error(
                    _is_retryable_transport_error(e, self.retry_read_timeout),
                    _transport_reason(e),
                )
                if decision is not None:
                    await self._emit_retry(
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
            except BaseException:
                # e.g. asyncio.CancelledError: release the response, never convert it.
                if resp is not None:
                    await resp.aclose()
                raise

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
                await resp.aclose()
                await self._emit_retry(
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
                await resp.aclose()


# The loop keeps only weak references to tasks; hold finalizer closes until they finish.
_PENDING_CLOSES: set = set()


def _schedule_close(resp: Any) -> None:
    """Run `resp.aclose()` as a task on the current loop (called via `call_soon_threadsafe`)."""
    # A task whose loop was closed before it finished never runs its done
    # callback; prune such entries so they are not retained until process exit.
    for old in list(_PENDING_CLOSES):
        try:
            if old.done() or old.get_loop().is_closed():
                _PENDING_CLOSES.discard(old)
        except Exception:
            _PENDING_CLOSES.discard(old)
    task = asyncio.ensure_future(_close_quietly(resp))
    _PENDING_CLOSES.add(task)
    task.add_done_callback(_PENDING_CLOSES.discard)


class _AsyncEventStream:
    """SSE events of one streaming response. Closes the response when done or closed.

    Callers should `aclose()` a stream they stop early. As a last resort, a stream
    garbage-collected while still open schedules `resp.aclose()` on the event loop it
    was created on, or emits a `ResourceWarning` if that loop is gone.

    `request_id` and `retries` are available as soon as the stream is returned.
    `aclose()` after a terminal SSE event emits `stream_end`. The garbage-collection
    path only closes the response; it does not emit (it cannot await listeners).
    """

    def __init__(self, client: _AsyncBaseClient, resp: httpx.Response, meta: _CallMeta) -> None:
        self._client = client
        self._resp = resp
        self._lines = _aiter_sse_lines(resp, client.lang)
        self._events = aiter_sse(self._lines, client.lang)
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
        try:
            self._loop: Optional[asyncio.AbstractEventLoop] = asyncio.get_running_loop()
        except RuntimeError:
            self._loop = None

    def __aiter__(self) -> "_AsyncEventStream":
        return self

    async def __anext__(self) -> SSEEvent:
        if self._closed:
            raise StopAsyncIteration
        try:
            ev = await self._events.__anext__()
        except StopAsyncIteration:
            await self.aclose()
            raise
        except httpx.RequestError as e:
            await self._fail_read(e)
        except LLMError as e:
            self._errored = True
            await self.aclose()
            note_request_error(self._client, self, e.code)
            raise
        except BaseException:
            # Includes asyncio.CancelledError: close the response, then propagate.
            self._errored = True
            await self.aclose()
            raise
        if _is_terminal_event(ev):
            self._terminal = True
        return ev

    async def _fail_read(self, exc: httpx.RequestError) -> None:
        self._errored = True
        latency = time.monotonic() - self.started
        await self.aclose()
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

    async def aclose(self) -> None:
        """Close the stream and the response. Safe to call more than once.

        After a terminal SSE event, the first close emits `stream_end`.
        """
        if self._closed:
            return
        self._closed = True
        # Attempt every close even if an earlier one is cancelled, so the
        # response is not left open.
        try:
            await _close_quietly(self._events)
        finally:
            try:
                await _close_quietly(self._lines)
            finally:
                await _close_quietly(self._resp)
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
        # Safety net for a stream dropped without aclose(). Never raise from here.
        if getattr(self, "_closed", True):
            return
        self._closed = True
        try:
            loop = getattr(self, "_loop", None)
            if loop is not None and not loop.is_closed():
                loop.call_soon_threadsafe(_schedule_close, self._resp)
                return
        except Exception:
            pass
        try:
            client = getattr(self, "_client", None)
            lang = getattr(client, "lang", None)
            warnings.warn(t("unclosed_stream", lang), ResourceWarning, source=self)
        except Exception:
            pass


class _ReplayEvents:
    """Events replayed from the cache. Exposes the stored call metadata."""

    def __init__(self, events: List[SSEEvent], request_id: Optional[str], retries: int) -> None:
        self._it = iter(events)
        self.request_id = request_id
        self.retries = retries
        self.started = None
        self.method = None
        self.path = None
        self.status_code = None

    def __aiter__(self) -> "_ReplayEvents":
        return self

    async def __anext__(self) -> SSEEvent:
        try:
            return next(self._it)
        except StopIteration:
            raise StopAsyncIteration from None

    async def aclose(self) -> None:
        pass


class _AsyncRecordedEvents:
    """Pass events through and store the stream in the cache once it is complete.

    Complete means a terminal event (`[DONE]` / `message_stop`) was received:
    parsers stop there and close the stream early. EOF without a terminal event,
    errors, cancellation and early `aclose()` are not stored.
    """

    def __init__(self, client: _AsyncBaseClient, events: Any, body: Dict[str, Any]) -> None:
        self._client = client
        self._events = events
        self._body = body
        self._recorder = StreamRecorder(_http._STREAM_BUFFER_LIMIT)
        self._stored = False
        self.request_id = getattr(events, "request_id", None)
        self.retries = getattr(events, "retries", 0) or 0
        self.started = getattr(events, "started", None)
        self.method = getattr(events, "method", None)
        self.path = getattr(events, "path", None)
        self.status_code = getattr(events, "status_code", None)

    # Compatibility views of the recorder state (tests and debugging read these).
    @property
    def _recorded(self) -> List[Dict[str, Any]]:
        return self._recorder._recorded

    @property
    def _recording(self) -> bool:
        return self._recorder.recording

    @property
    def _size(self) -> int:
        return self._recorder._size

    def __aiter__(self) -> "_AsyncRecordedEvents":
        return self

    async def _store(self) -> None:
        if self._stored:
            return
        self._stored = True
        stored = self._recorder.finish(self.started, self.request_id, self.retries)
        if stored is not None:
            await self._client._acache_store(self._body, stored)

    async def __anext__(self) -> SSEEvent:
        try:
            ev = await self._events.__anext__()
        except StopAsyncIteration:
            raise
        except BaseException:
            await _close_quietly(self._events)
            raise
        terminal = self._recorder.observe(ev)
        if self._recorder.recording and terminal:
            await self._store()
        return ev

    async def aclose(self) -> None:
        await _close_quietly(self._events)


class _AsyncChunks:
    """Turn events into `ChatChunk`s with `parse(ev) -> (chunk or None, terminal)`."""

    def __init__(
        self,
        events: Any,
        parse: Callable[[SSEEvent], Tuple[Optional[ChatChunk], bool]],
        client: _AsyncBaseClient,
        accumulator: Optional[_http._StreamAccumulator] = None,
    ) -> None:
        self._events = events
        self._parse = parse
        self._client = client
        self._acc = accumulator
        self._done = False
        self.request_id = getattr(events, "request_id", None)
        self.retries = getattr(events, "retries", 0) or 0

    def __aiter__(self) -> "_AsyncChunks":
        return self

    @property
    def result(self) -> Optional[ChatResult]:
        """The `ChatResult` of the whole stream once its terminal event was read, else None."""
        if self._acc is None:
            return None
        return self._acc.build(self.request_id, self.retries)

    async def __anext__(self) -> ChatChunk:
        while True:
            if self._done:
                raise StopAsyncIteration
            try:
                ev = await self._events.__anext__()
            except StopAsyncIteration:
                self._done = True
                error = APIStreamError(
                    self._client._t("stream_incomplete", provider=self._client.provider),
                    code="stream_incomplete",
                )
                note_stream_error(self._client, error, self._events)
                await _close_quietly(self._events)
                raise error
            except BaseException:
                # Transport errors and size limits are already reported by the event stream.
                self._done = True
                await _close_quietly(self._events)
                raise
            try:
                chunk, terminal = self._parse(ev)
            except APIStreamError as e:
                self._done = True
                note_stream_error(self._client, e, self._events)
                await _close_quietly(self._events)
                raise
            except LLMError as e:
                self._done = True
                note_request_error(self._client, self._events, e.code)
                await _close_quietly(self._events)
                raise
            except BaseException:
                self._done = True
                await _close_quietly(self._events)
                raise
            if terminal:
                self._done = True
                await _close_quietly(self._events)
                # Complete only after the event stream has been closed.
                if self._acc is not None:
                    self._acc.complete(getattr(self._events, "started", None))
                raise StopAsyncIteration
            if chunk is not None:
                chunk.request_id = self.request_id
                if self._acc is not None:
                    self._acc.add(chunk)
                return chunk
            if self._acc is not None:
                # The parser skipped this event (for example a ping); it
                # still belongs in the result's raw["events"]. A failure
                # here is handled like a parse failure, not swallowed.
                try:
                    self._acc.add_event(ev.json() if ev.data else {})
                except LLMError as e:
                    self._done = True
                    note_request_error(self._client, self._events, e.code)
                    await _close_quietly(self._events)
                    raise
                except BaseException:
                    self._done = True
                    await _close_quietly(self._events)
                    raise

    async def aclose(self) -> None:
        self._done = True
        await _close_quietly(self._events)


class _AsyncLoggedChunks:
    """Pass chunks through and log the whole stream once it has been read to the end.

    Errors, cancellation and early `aclose()` are not logged.
    """

    def __init__(
        self, client: _AsyncBaseClient, chunks: Any, body: Dict[str, Any], cached: bool
    ) -> None:
        self._client = client
        self._chunks = chunks
        self._body = body
        self._cached = cached
        self._recorder = ChunkLogRecorder(_http._STREAM_BUFFER_LIMIT)
        self._done = False
        self.request_id = getattr(chunks, "request_id", None)
        self.retries = getattr(chunks, "retries", 0) or 0

    # Compatibility views of the recorder state (tests and debugging read these).
    @property
    def _texts(self) -> List[str]:
        return self._recorder._texts

    @property
    def _raws(self) -> List[Any]:
        return self._recorder._raws

    def __aiter__(self) -> "_AsyncLoggedChunks":
        return self

    @property
    def result(self) -> Optional[ChatResult]:
        """The `ChatResult` of the whole stream (delegated to the chunks), else None."""
        return getattr(self._chunks, "result", None)

    async def __anext__(self) -> ChatChunk:
        if self._done:
            raise StopAsyncIteration
        try:
            chunk = await self._chunks.__anext__()
        except StopAsyncIteration:
            self._done = True
            await self._client._alog_call(
                self._body, self._recorder.response(), stream=True, cached=self._cached,
            )
            raise
        except BaseException:
            self._done = True
            await _close_quietly(self._chunks)
            raise
        if self._client.log is not None:
            self._recorder.observe(chunk)
        return chunk

    async def aclose(self) -> None:
        self._done = True
        await _close_quietly(self._chunks)
