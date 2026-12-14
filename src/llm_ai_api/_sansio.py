"""Sans-I/O core (internal): pure functions, constants and state machines.

Nothing here sends a request, sleeps or touches a file. The sync and async HTTP layers
(`_http.py`, `_async_http.py`) are thin shells, built on the shared `_http._ClientCore`,
that perform the I/O and feed what they observe into these objects. `_http` re-exports
every name that used to live there.

The `httpx` import is only used to classify exception types (no I/O happens here).
"""

from __future__ import annotations

import json
import math
import random
import time
import urllib.parse
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx

from .errors import LLMConfigError, LLMError, is_insufficient_credits
from .lang import t
from .types import ChatChunk, ChatResult, SSEEvent, Usage

_RETRY_STATUS = {408, 409, 429}
_DEFAULT_RETRY_AFTER_MAX = 60.0
# Independent budgets for cache events and log chunks.
_STREAM_BUFFER_LIMIT = 16 * 1024 * 1024

_MAX_RESPONSE_BYTES = 64 * 1024 * 1024  # largest non-stream response body that is accepted
_MAX_SSE_LINE_BYTES = 16 * 1024 * 1024  # longest single SSE line that is accepted
_MAX_SSE_EVENT_BYTES = 16 * 1024 * 1024  # retained event name and data

# Transport errors raised before the request reached the server: always safe to retry.
_CONNECT_STAGE_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


# --- sizes -----------------------------------------------------------------------


def _stream_item_size(value: Any) -> int:
    try:
        return len(json.dumps(value, ensure_ascii=False).encode("utf-8"))
    except UnicodeEncodeError:
        return len(json.dumps(value, ensure_ascii=True).encode("utf-8"))


def _too_large(limit: int, lang: Optional[str]) -> LLMError:
    return LLMError(t("response_too_large", lang, limit=limit), code="response_too_large")


# --- retry classification and delay ------------------------------------------------


def _transport_reason(exc: BaseException) -> str:
    """Short reason tag for a transport failure. Not a translated message."""
    if isinstance(exc, httpx.ReadTimeout):
        return "read_timeout"
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
        return "connect"
    if isinstance(exc, httpx.TimeoutException):
        return "timeout"
    return "transport"


def _is_retryable_transport_error(exc: Exception, retry_read_timeout: bool) -> bool:
    """Whether a transport error may be retried without risking a duplicate request.

    Generation requests are not idempotent, so by default only connection-stage
    failures (the request provably never reached the server) are retried. A read
    timeout is retried only when `retry_read_timeout` is on; other errors after the
    request was sent (write errors, read errors, protocol errors, ...) never are.
    """
    if isinstance(exc, _CONNECT_STAGE_ERRORS):
        return True
    return retry_read_timeout and isinstance(exc, httpx.ReadTimeout)


def _check_retry_after_max(value: Any, lang: Optional[str]) -> float:
    """Validate `retry_after_max` at configuration time: a finite number >= 0.

    A negative or NaN cap would otherwise reach `time.sleep()` / `asyncio.sleep()` on
    the first `retry-after` response and fail there instead of at setup.
    """
    try:
        ok = math.isfinite(value) and value >= 0
    except TypeError:
        ok = False
    if not ok:
        raise LLMConfigError(
            t("invalid_option", lang, name="retry_after_max", value=value),
            code="invalid_option",
        )
    return value


def _retry_after_delay(retry_after: Optional[str], cap: float) -> Optional[float]:
    """Parse seconds or an HTTP date, returning None for invalid delays."""
    if not retry_after:
        return None
    try:
        delay = float(retry_after)
    except ValueError:
        try:
            date = parsedate_to_datetime(retry_after)
            if date.tzinfo is None:
                return None
            delay = date.timestamp() - time.time()
        except (ValueError, TypeError, OverflowError, OSError):
            return None
    if not math.isfinite(delay) or delay < 0:
        return None
    return min(delay, cap)


def _should_retry_status(status_code: int, body: Any = None) -> bool:
    """Return True when this HTTP status should be retried, unless it is a credit error."""
    if not (status_code in _RETRY_STATUS or status_code >= 500):
        return False
    return not is_insufficient_credits(status_code, body)


def retry_delay(
    attempt: int,
    retry_after: Optional[str],
    cap: float,
    rand: Optional[Callable[[], float]] = None,
) -> float:
    """Seconds to wait before retry number `attempt` (0-based).

    A valid `retry-after` wins (capped at `cap`); otherwise exponential backoff from
    0.5 s up to 8 s with jitter. `rand` defaults to `random.random`.
    """
    delay = _retry_after_delay(retry_after, cap)
    if delay is None:
        r = (rand or random.random)()
        delay = min(8.0, 0.5 * (2 ** attempt)) * (0.75 + r / 2)
    return delay


@dataclass(frozen=True)
class RetryDecision:
    """A decision to retry: wait `delay` seconds; `reason` is the event reason tag.

    `attempt` is the 0-based number of the attempt that just failed.
    """

    delay: float
    reason: str
    attempt: int


class RetryMachine:
    """Retry policy for one call. `attempt` counts the retries decided so far.

    Feed it each failed attempt; it returns a `RetryDecision` (and advances `attempt`)
    or None when the failure must be raised. The shell sleeps and emits events.
    `delay_fn(attempt, retry_after)` can replace the delay computation (the clients
    pass their `_retry_delay` method); `rand` replaces `random.random` for it.
    """

    def __init__(
        self,
        max_retries: int,
        retry_after_max: float = _DEFAULT_RETRY_AFTER_MAX,
        *,
        rand: Optional[Callable[[], float]] = None,
        delay_fn: Optional[Callable[[int, Optional[str]], float]] = None,
    ) -> None:
        self.max_retries = max_retries
        self.retry_after_max = retry_after_max
        self._rand = rand
        self._delay_fn = delay_fn
        self.attempt = 0

    def _decide(self, reason: str, retry_after: Optional[str]) -> RetryDecision:
        attempt = self.attempt
        if self._delay_fn is not None:
            delay = self._delay_fn(attempt, retry_after)
        else:
            delay = retry_delay(attempt, retry_after, self.retry_after_max, self._rand)
        self.attempt += 1
        return RetryDecision(delay, reason, attempt)

    def on_status(
        self, status_code: int, body: Any = None, retry_after: Optional[str] = None
    ) -> Optional[RetryDecision]:
        """An HTTP error response arrived (body already parsed)."""
        if self.attempt >= self.max_retries or not _should_retry_status(status_code, body):
            return None
        return self._decide("status", retry_after)

    def on_transport_error(self, transport_retryable: bool, reason: str) -> Optional[RetryDecision]:
        """A transport failure. `transport_retryable` comes from `_is_retryable_transport_error`."""
        if self.attempt >= self.max_retries or not transport_retryable:
            return None
        return self._decide(reason, None)


# --- error text and display --------------------------------------------------------


def error_message(body: Any) -> Optional[str]:
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            msg = err.get("message")
            if isinstance(msg, str):
                return msg
        if isinstance(err, str):
            return err
        msg = body.get("message")
        if isinstance(msg, str):
            return msg
    elif isinstance(body, str) and body:
        return body
    return None


def _mask_url(url: str) -> str:
    """Return `url` safe for display: userinfo becomes `***`, query and fragment are dropped.

    The API key is never part of the URL; this protects credentials a user may have
    embedded in a custom base URL. If the URL cannot be parsed, returns `"***"`.
    """
    try:
        parts = urllib.parse.urlsplit(url)
        netloc = parts.netloc
        if "@" in netloc:
            netloc = "***@" + netloc.rpartition("@")[2]
        return urllib.parse.urlunsplit((parts.scheme, netloc, parts.path, "", ""))
    except ValueError:
        return "***"


def _user_agent() -> str:
    from . import __version__

    return "llm-ai-api-python/" + __version__


# --- headers and configuration -------------------------------------------------------


def _merge_headers(*groups: Dict[str, str]) -> Dict[str, str]:
    """Merge header names case-insensitively, with later values winning."""
    return {name.lower(): value for group in groups for name, value in group.items()}


def _missing_key_error(provider: str, env: str, lang: Optional[str]) -> LLMConfigError:
    """The error for a required API key that is nowhere to be found (sync and async)."""
    if not env:  # a registered provider without api_key_env
        return LLMConfigError(
            t("missing_api_key_no_env", lang, provider=provider), code="missing_api_key"
        )
    return LLMConfigError(
        t("missing_api_key", lang, provider=provider, env=env), code="missing_api_key"
    )


def apply_header_options(
    options: Tuple[Tuple[str, str], ...], values: Dict[str, Any], headers: Dict[str, str]
) -> None:
    """Turn declared constructor options (e.g. `app_url`) into headers.

    An unknown option raises `TypeError` like any unexpected keyword argument. A header
    the caller already passed (any letter case) is kept.
    """
    known = dict(options)
    for name in values:
        if name not in known:
            raise TypeError("__init__() got an unexpected keyword argument %r" % name)
    for name, header in options:
        value = values.get(name)
        if value and not any(k.lower() == header.lower() for k in headers):
            headers[header] = value


def build_auth_header(header: str, scheme: str, key: Optional[str]) -> Dict[str, str]:
    """`{header: "<scheme> <key>"}`, or the bare key when `scheme` is empty; `{}` without a key."""
    if not key:
        return {}
    return {header: "%s %s" % (scheme, key) if scheme else key}


# --- streams -------------------------------------------------------------------------


def _is_terminal_event(ev: SSEEvent) -> bool:
    """Whether `ev` successfully ends a stream, as the provider parsers see it.

    `[DONE]` (OpenAI style) is unambiguous. For Anthropic the parser decides by
    the payload's `type`, falling back to the event name: a stream can end with
    `data: {"type": "message_stop"}` and no `event:` line at all, while a
    `message_stop` event whose payload is invalid JSON or an error is a failure,
    not a successful end. Only a successful end may mark a recorded stream as
    complete (a failed stream is never stored in the cache).
    """
    if ev.data.strip() == "[DONE]":  # the OpenAI-style parser strips too
        return True
    if not ev.data:
        # No payload: the parser falls back to the event name.
        return ev.event == "message_stop"
    try:
        raw = ev.json()
    except LLMError:
        return False
    if not isinstance(raw, dict):
        return False
    return (raw.get("type") or ev.event) == "message_stop"


class _StreamAccumulator:
    """Collect the chunks of one stream into a `ChatResult` (internal).

    Subclasses (one per API format) implement `_observe()` and `_usage()`.
    `build()` returns None until `complete()` is called at the terminal event,
    so a stream that failed or was closed early never produces a result.

    Retained text and event JSON are capped at `max_retained_bytes` (UTF-8 bytes, events
    measured as `json.dumps(..., ensure_ascii=False)` output with its default separators).
    Past the cap nothing more is kept and `build()` returns
    None, since a partial result would pass for the whole response. Delivery of the
    chunks themselves is not affected.
    """

    max_retained_bytes = 16 * 1024 * 1024

    def __init__(self) -> None:
        self._retained = 0
        self._overflow = False
        self._texts: List[str] = []
        self._events: List[Dict[str, Any]] = []
        self.model: Optional[str] = None
        self.stop_reason: Optional[str] = None
        self._latency: Optional[float] = None
        self._completed = False
        self._built: Optional[ChatResult] = None

    def add(self, chunk: ChatChunk) -> None:
        """Take in one chunk (text and raw event JSON)."""
        if self._overflow:
            return
        text = chunk.text or ""
        if not self._reserve(len(text.encode("utf-8"))):
            return
        self._texts.append(text)
        self.add_event(chunk.raw)

    def add_event(self, raw: Dict[str, Any]) -> None:
        """Record one stream event that produced no chunk (for example a ping)."""
        if self._overflow:
            return
        try:
            size = len(json.dumps(raw, ensure_ascii=False).encode("utf-8"))
        except (TypeError, ValueError):
            size = 0
        if not self._reserve(size):
            return
        self._events.append(raw)
        self._observe(raw)

    def _reserve(self, size: int) -> bool:
        """Count `size` retained bytes; past the cap, drop everything and stop collecting."""
        self._retained += size
        if self._retained > self.max_retained_bytes:
            self._overflow = True
            self._texts = []
            self._events = []
            return False
        return True

    def complete(self, started: Optional[float] = None) -> None:
        """Record the terminal event. `started` (monotonic) gives the latency, if known."""
        if self._completed:
            return
        self._completed = True
        if started is not None:
            self._latency = time.monotonic() - started

    def build(self, request_id: Optional[str], retries: int) -> Optional[ChatResult]:
        """Return the `ChatResult` once complete (the same object every time), else None."""
        if not self._completed or self._overflow:
            return None
        if self._built is None:
            self._built = ChatResult(
                text="".join(self._texts),
                model=self.model,
                stop_reason=self.stop_reason,
                usage=self._usage(),
                raw={"events": self._events},
                request_id=request_id,
                latency=self._latency,
                retries=retries,
            )
        return self._built

    def _observe(self, raw: Dict[str, Any]) -> None:
        raise NotImplementedError

    def _usage(self) -> Optional[Usage]:
        raise NotImplementedError


class StreamRecorder:
    """Collect SSE events for the response cache within a size budget.

    `observe(ev)` records the event (until the budget is exceeded, after which
    everything is dropped for good) and returns whether `ev` is a terminal event.
    `finish()` builds the `ChatResult` to store, or None unless a terminal event was
    seen and the whole stream was retained. Whether to call `finish()` at the terminal
    event (async) or when the stream closes (sync) is up to the shell.
    """

    def __init__(self, limit: Optional[int] = None) -> None:
        self._limit = _STREAM_BUFFER_LIMIT if limit is None else limit
        self._recorded: List[Dict[str, Any]] = []
        self._size = 0
        self.recording = True
        self.complete = False  # a terminal event has been observed

    def observe(self, ev: SSEEvent) -> bool:
        if not self.recording:
            # Past the budget nothing is stored, so the terminal check (which
            # may parse JSON) is skipped too.
            return False
        item = {"event": ev.event, "data": ev.data}
        self._size += _stream_item_size(item)
        if self._size > self._limit:
            self._recorded.clear()
            self.recording = False
            return False
        self._recorded.append(item)
        terminal = _is_terminal_event(ev)
        if terminal:
            self.complete = True
        return terminal

    def finish(
        self, started: Optional[float], request_id: Optional[str], retries: int
    ) -> Optional[ChatResult]:
        """The result to store, or None. `started` (monotonic) gives the latency, if known."""
        if not (self.complete and self.recording):
            return None
        stored = ChatResult("", None, None, None, {"events": self._recorded})
        stored.request_id = request_id
        stored.retries = retries
        stored.latency = None if started is None else time.monotonic() - started
        return stored


class ChunkLogRecorder:
    """Collect chunks for the input/output log within a size budget.

    Past the budget the collected data is dropped and `response()` reports
    `truncated`. Delivery of the chunks themselves is not affected.
    """

    def __init__(self, limit: Optional[int] = None) -> None:
        self._limit = _STREAM_BUFFER_LIMIT if limit is None else limit
        self._texts: List[str] = []
        self._raws: List[Any] = []
        self._size = 0
        self.recording = True

    def observe(self, chunk: ChatChunk) -> None:
        if not self.recording:
            return
        self._size += _stream_item_size([chunk.text or "", chunk.raw])
        if self._size > self._limit:
            self._texts.clear()
            self._raws.clear()
            self.recording = False
        else:
            self._texts.append(chunk.text or "")
            self._raws.append(chunk.raw)

    def response(self) -> Dict[str, Any]:
        """The `response` value for the log record of a fully read stream."""
        if self.recording:
            return {"text": "".join(self._texts), "chunks": self._raws}
        return {"text": None, "chunks": None, "truncated": True}
