"""Common interface for `llm("provider:model")`."""

from __future__ import annotations

import asyncio
import os
from typing import (
    Any,
    AsyncIterator,
    Callable,
    Dict,
    Iterator,
    List,
    Optional,
    Sequence,
    TypeVar,
    Union,
)

from ._async_http import _AsyncBaseClient
from ._http import BaseClient, _check_retry_after_max
from ._model_list import ModelPages
from ._embeddings import EMBEDDINGS_PATH, build_embedding_body, parse_embedding_response
from ._media import (
    check_audio,
    check_images,
    check_prompt_for_images,
    image_messages,
    resolve_audio,
    resolve_images,
    transcription_form,
)
from ._providers import ASYNC_PROVIDERS, PROVIDER_PAIRS, PROVIDERS, lookup, provider_names
from ._structured import inject_schema_extra, interpret_schema, parse_structured_result
from ._tools import build_tool_results, inject_tools_extra, interpret_tools
from .errors import LLMConfigError, LLMError
from .lang import t
from .types import ChatResult, EmbeddingResult

# Live read-only views of the provider registry (_providers.py): name or alias ->
# (sync, async) classes. Kept under their old private names; nothing is declared here.
_PROVIDER_PAIRS = PROVIDER_PAIRS
_PROVIDERS = PROVIDERS
# Internal async clients, created lazily by LLM.aask() / achat() / aask_stream() / achat_stream().
_ASYNC_PROVIDERS = ASYNC_PROVIDERS

# Client attributes that LLM.set_config() can change after construction.
_RETRY_SETTINGS = ("max_retries", "retry_read_timeout", "retry_after_max")


class _Unset:
    """Type of `UNSET`: "this argument was not passed" (as opposed to an explicit `None`)."""

    _instance: "Optional[_Unset]" = None

    def __new__(cls) -> "_Unset":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self) -> str:
        return "UNSET"

    def __bool__(self) -> bool:
        return False


UNSET = _Unset()

_T = TypeVar("_T")


def _pick(value: Union[_T, _Unset], default: _T) -> _T:
    """Return `default` only when `value` was not passed; an explicit `None` is kept."""
    return default if isinstance(value, _Unset) else value


def parse_model_spec(spec: str, lang: Optional[str] = None) -> "tuple[str, str]":
    """Split a specification such as `llm("openai:gpt-6-luna")` at its first colon."""
    provider, sep, model = spec.partition(":")
    provider = provider.strip().lower()
    model = model.strip()
    if not sep or not provider or not model:
        raise LLMConfigError(t("invalid_model_spec", lang, spec=spec), code="invalid_model_spec")
    if lookup(provider) is None:
        raise LLMConfigError(
            t("unknown_provider", lang, provider=provider, supported=", ".join(provider_names())),
            code="unknown_provider",
        )
    return provider, model


class LLM:
    """Provider-independent interface that does not keep conversation history."""

    def __init__(
        self,
        spec: str,
        *,
        system: Optional[str] = None,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        extra: Optional[Dict[str, Any]] = None,
        **client_options: Any,
    ) -> None:
        provider, model = parse_model_spec(spec, client_options.get("lang"))
        entry = lookup(provider)
        if entry is None:  # unregistered between parsing and here; cannot happen today
            raise LLMConfigError(
                t("unknown_provider", client_options.get("lang"), provider=provider,
                  supported=", ".join(provider_names())),
                code="unknown_provider",
            )
        self.provider = entry.name  # an alias such as "claude" resolves to its canonical name
        self.model = model
        self.system = system
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.extra = extra
        self.client: BaseClient = entry.sync(**client_options)
        # Kept to create the async client on first use (see _get_async_client). The
        # class is fixed now, so a later register_provider(replace=True) cannot change it.
        self._client_options = dict(client_options)
        self._async_class = entry.async_
        self._async_client_instance: Optional[_AsyncBaseClient] = None

    def __repr__(self) -> str:
        return "LLM(%r)" % ("%s:%s" % (self.provider, self.model))

    def close(self) -> None:
        """Close the synchronous client, not the async client; use `aclose()` after async use."""
        self.client.close()

    def set_config(
        self,
        *,
        max_retries: Union[int, _Unset] = UNSET,
        retry_read_timeout: Union[bool, _Unset] = UNSET,
        retry_after_max: Union[float, _Unset] = UNSET,
    ) -> None:
        """Change only supplied retry settings on the sync and existing async clients.

        An async client created later uses the current settings.
        """
        changes = {
            "max_retries": max_retries,
            "retry_read_timeout": retry_read_timeout,
            "retry_after_max": retry_after_max,
        }
        if not isinstance(retry_after_max, _Unset):
            # Validate before applying anything, so a bad value changes nothing.
            _check_retry_after_max(retry_after_max, self.client.lang)
        clients: List[Any] = [self.client]
        if self._async_client_instance is not None:
            clients.append(self._async_client_instance)
        for name, value in changes.items():
            if isinstance(value, _Unset):
                continue
            for client in clients:
                setattr(client, name, value)

    def __enter__(self) -> "LLM":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def _validate_messages(self, messages: Any) -> None:
        if not isinstance(messages, list) or not messages or not all(
            isinstance(message, dict) for message in messages
        ):
            raise LLMConfigError(t("invalid_messages", self.client.lang), code="invalid_messages")

    def _prompt_messages(
        self, prompt: Union[str, List[Dict[str, Any]]], images: Any = None
    ) -> List[Dict[str, Any]]:
        items = check_images(images, self.client.lang)
        if items:
            check_prompt_for_images(prompt, self.client.lang)
            resolved = resolve_images(items, self.client.lang)
            return image_messages(self.client.api_format, prompt, resolved)  # type: ignore[arg-type]
        if isinstance(prompt, str):
            return [{"role": "user", "content": prompt}]
        self._validate_messages(prompt)
        return list(prompt)

    async def _aprompt_messages(
        self, prompt: Union[str, List[Dict[str, Any]]], images: Any = None
    ) -> List[Dict[str, Any]]:
        items = check_images(images, self.client.lang)
        if not items:
            return self._prompt_messages(prompt)
        check_prompt_for_images(prompt, self.client.lang)
        # Only the file reads go to a worker thread; building the parts is cheap.
        resolved = await asyncio.to_thread(resolve_images, items, self.client.lang)
        return image_messages(self.client.api_format, prompt, resolved)  # type: ignore[arg-type]

    def _prepare(
        self,
        messages: List[Dict[str, Any]],
        system: Union[Optional[str], _Unset],
        max_tokens: Union[Optional[int], _Unset],
        temperature: Union[Optional[float], _Unset],
        extra: Union[Optional[Dict[str, Any]], _Unset],
    ) -> Dict[str, Any]:
        # Per-call arguments override the defaults given to llm(). An explicit None turns
        # the default off for this call; UNSET (not passed) keeps it.
        system = _pick(system, self.system)
        merged: Optional[Dict[str, Any]] = None
        if isinstance(extra, _Unset):
            merged = dict(self.extra) if self.extra else None
        elif extra is not None:  # shallow merge on top of the defaults
            merged = dict(self.extra or {})
            merged.update(extra)
        msgs = list(messages)
        if system is not None:
            msgs.insert(0, {"role": "system", "content": system})
        return {
            "model": self.model,
            "messages": msgs,
            "max_tokens": _pick(max_tokens, self.max_tokens),
            "temperature": _pick(temperature, self.temperature),
            "extra": merged,
        }

    def chat(
        self,
        messages: List[Dict[str, Any]],
        *,
        system: Union[Optional[str], _Unset] = UNSET,
        max_tokens: Union[Optional[int], _Unset] = UNSET,
        temperature: Union[Optional[float], _Unset] = UNSET,
        extra: Union[Optional[Dict[str, Any]], _Unset] = UNSET,
        schema: Any = None,
        tools: Any = None,
        timeout: Optional[float] = None,
    ) -> ChatResult:
        """Send messages and return a `ChatResult`, including stop reason and raw data.

        `timeout` in seconds overrides the client timeout for this call only; `None`
        uses the client setting. It is per operation, not a total deadline; retries
        extend it.

        `schema` (a JSON Schema dict or a pydantic-v2-compatible model class)
        requests structured output; the decoded, validated value is stored in
        `ChatResult.parsed` (see docs/structured.md). When the response contains
        tool calls, it is returned as is without validation (`parsed` stays None).

        `tools` is a list of `{"name", "description", "parameters"}` dicts, mapped to
        the provider's format (see docs/tools.md). Calls come back in `ChatResult.tool_calls`.
        """
        structured = interpret_schema(schema, self.client.lang)
        normalized = interpret_tools(tools, self.client.lang)
        kw = self._prepare(messages, system, max_tokens, temperature, extra)
        kw["extra"] = inject_schema_extra(self.client.api_format, kw["extra"], structured)
        kw["extra"] = inject_tools_extra(self.client.api_format, kw["extra"], normalized)
        result = self.client.chat(timeout=timeout, **kw)  # type: ignore[attr-defined]
        if result.tool_calls:
            return result
        return parse_structured_result(
            result, self.provider, structured, self.client.lang, api_format=self.client.api_format
        )

    def tool_results(self, outputs: Any) -> List[Dict[str, Any]]:
        """Build tool-result messages in this provider's format.

        `outputs` is a sequence of `(call_or_id, output)` or `(call_or_id, output, is_error)`,
        where `call_or_id` is a `ToolCall`, an id string, or None. A non-string `output`
        is JSON-encoded. Append the returned messages to the history after `result.message`.
        """
        return build_tool_results(self.client.api_format, outputs, self.client.lang)

    def ask(
        self,
        prompt: Union[str, List[Dict[str, Any]]],
        *,
        system: Union[Optional[str], _Unset] = UNSET,
        max_tokens: Union[Optional[int], _Unset] = UNSET,
        temperature: Union[Optional[float], _Unset] = UNSET,
        extra: Union[Optional[Dict[str, Any]], _Unset] = UNSET,
        images: Optional[Sequence[Union[str, bytes, os.PathLike]]] = None,
        timeout: Optional[float] = None,
    ) -> str:
        """Send a prompt or message history and return only the answer text.

        A list is treated as `chat()` messages and is not modified. `timeout` is
        the same as in `chat()`. `images` (a list of file paths, bytes, or http(s)
        URLs; string prompts only) is added to the user message in the provider's
        format (docs/multimodal.md).
        """
        msgs = self._prompt_messages(prompt, images)
        return self.chat(
            msgs,
            system=system,
            max_tokens=max_tokens,
            temperature=temperature,
            extra=extra,
            timeout=timeout,
        ).text

    def _transcribe_form(
        self, file: Any, extra: Optional[Dict[str, Any]]
    ) -> List[Any]:
        """Check the arguments of `transcribe()` (no I/O); return the form fields."""
        lang = self.client.lang
        if not self.client.supports_audio:
            raise LLMConfigError(
                t("unsupported_modality", lang, provider=self.provider, modality="audio"),
                code="unsupported_modality",
            )
        check_audio(file, lang)
        return transcription_form(self.model, extra, lang)

    def _transcript_text(self, response: Any) -> str:
        text = response.get("text") if isinstance(response, dict) else None
        if not isinstance(text, str):
            shape = (
                {key: type(value).__name__ for key, value in response.items()}
                if isinstance(response, dict)
                else type(response).__name__
            )
            raise LLMError(
                t("invalid_transcription_response", self.client.lang, shape=shape),
                code="invalid_json_response",
            )
        return text

    def transcribe(
        self,
        file: Union[str, bytes, "os.PathLike[str]"],
        *,
        extra: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> str:
        """Transcribe audio (a file path or bytes) and return the text. OpenAI only.

        Sends multipart/form-data to `/audio/transcriptions`. `extra` keys become form
        fields. Not cached or logged; use `client.request(files=...)` for the full
        response (docs/multimodal.md).
        """
        fields = self._transcribe_form(file, extra)
        part = resolve_audio(file, self.client.lang)
        response = self.client.request(
            "/audio/transcriptions",
            files={"file": part},
            form_data=fields,
            timeout=timeout,
        )
        return self._transcript_text(response)

    def embed(
        self,
        input: Union[str, Sequence[str]],
        *,
        dimensions: Optional[int] = None,
        extra: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> EmbeddingResult:
        """Convert text (a string or a list of strings) into embedding vectors.

        Sends `/embeddings` once; `dimensions` is sent only when given and `extra` is
        merged last. The defaults given to `llm()` (`system`, `extra`, ...) are for chat
        and are not used. Not cached or logged (docs/embeddings.md).
        """
        body, expected = build_embedding_body(
            self.client, self.provider, self.model, input, dimensions, extra
        )
        response = self.client.request(EMBEDDINGS_PATH, body, timeout=timeout)
        return parse_embedding_response(response, expected, self.client.lang)

    def models(self, *, raw: bool = False, timeout: Optional[float] = None) -> List[Any]:
        """List the provider's model IDs, or raw model objects when ``raw`` is true.

        Uses the configured API key and ``base_url``. Not cached or logged.
        ``timeout`` (seconds) overrides the client setting for these requests.
        """
        pages = ModelPages(self.provider, self.client, raw)
        while pages.path is not None:
            response = self.client.request(pages.path, None, method="GET", headers=pages.headers, timeout=timeout)
            pages.accept(response)
        return pages.items

    def chat_stream(
        self,
        messages: List[Dict[str, Any]],
        *,
        system: Union[Optional[str], _Unset] = UNSET,
        max_tokens: Union[Optional[int], _Unset] = UNSET,
        temperature: Union[Optional[float], _Unset] = UNSET,
        extra: Union[Optional[Dict[str, Any]], _Unset] = UNSET,
        timeout: Optional[float] = None,
    ) -> Iterator[str]:
        """Send messages and yield text deltas. `timeout` matches `chat()`
        (for a stream it is the time to wait for the next data).

        The returned iterator has `request_id` and `retries` as soon as `chat_stream()`
        returns (response headers have already been received). Read the iterator
        to the end, or call `close()`, to release the connection. Dropping it
        also closes the response when it is garbage-collected.
        """
        kw = self._prepare(messages, system, max_tokens, temperature, extra)
        chunks = self.client.stream_chat(timeout=timeout, **kw)  # type: ignore[attr-defined]
        return _TextStream(chunks)

    def ask_stream(
        self,
        prompt: Union[str, List[Dict[str, Any]]],
        *,
        system: Union[Optional[str], _Unset] = UNSET,
        max_tokens: Union[Optional[int], _Unset] = UNSET,
        temperature: Union[Optional[float], _Unset] = UNSET,
        extra: Union[Optional[Dict[str, Any]], _Unset] = UNSET,
        images: Optional[Sequence[Union[str, bytes, os.PathLike]]] = None,
        timeout: Optional[float] = None,
    ) -> Iterator[str]:
        """Send a prompt or message history and yield text deltas through `chat_stream()`.
        A list is treated as messages and is not modified. `images` works as in `ask()`.
        """
        msgs = self._prompt_messages(prompt, images)
        return self.chat_stream(
            msgs,
            system=system,
            max_tokens=max_tokens,
            temperature=temperature,
            extra=extra,
            timeout=timeout,
        )

    def stream(
        self,
        prompt: Union[str, List[Dict[str, Any]]],
        *,
        system: Union[Optional[str], _Unset] = UNSET,
        max_tokens: Union[Optional[int], _Unset] = UNSET,
        temperature: Union[Optional[float], _Unset] = UNSET,
        extra: Union[Optional[Dict[str, Any]], _Unset] = UNSET,
        images: Optional[Sequence[Union[str, bytes, os.PathLike]]] = None,
        timeout: Optional[float] = None,
    ) -> Iterator[str]:
        """Deprecated: use `ask_stream()`. Kept as an alias that delegates to it."""
        return self.ask_stream(
            prompt,
            images=images,
            system=system,
            max_tokens=max_tokens,
            temperature=temperature,
            extra=extra,
            timeout=timeout,
        )

    # --- async ---------------------------------------------------------------

    def _get_async_client(self) -> _AsyncBaseClient:
        """Return the internal async client, creating it on first use."""
        if self._async_client_instance is None:
            options = dict(self._client_options)
            # Mirror the sync client: reuse the settings it resolved at
            # construction instead of resolving the raw options again, which
            # could pick up global changes made after llm() (set_cache() and
            # friends) and would build separate cache/log instances.
            options["base_url"] = self.client.base_url
            options["cache"] = self.client.cache
            options["connection"] = self.client.connection
            options["log"] = self.client.log
            options["api" + "_key"] = getattr(self.client, "_api" + "_key")  # resolved key
            # Current retry settings, including changes made by set_config().
            for name in _RETRY_SETTINGS:
                options[name] = getattr(self.client, name)
            client = self._async_class(**options)
            client._api_key = self.client._api_key  # retain even an absent optional key
            # One listener list for sync and async calls on this LLM.
            client._events = self.client._events
            self._async_client_instance = client
        return self._async_client_instance

    def add_event_listener(self, event: Optional[str], listener: Callable[..., Any]) -> None:
        """Register ``listener`` for ``event``, or for every event when ``event`` is None.

        ``listener(event, payload)`` is called synchronously with a plain dict,
        including from ``aask`` / ``achat`` / ``aask_stream`` / ``achat_stream`` (on the event loop thread,
        so a listener should not block). ``Exception`` raised by a listener is
        discarded and does not affect the request, retries, or later listeners.
        ``BaseException`` (cancellation, keyboard interrupt) is not caught.

        The same function can be registered more than once; each registration is
        called, in registration order. Listeners on this ``LLM`` are shared by
        the sync client and the async client. ``m.client.add_event_listener``
        registers on that same list.

        Unknown event names raise ``LLMConfigError`` (``code="invalid_event"``).
        A listener that is not callable raises ``LLMConfigError``
        (``code="invalid_listener"``).

        Events (payloads never include the API key, auth headers, or bodies):

        - ``retry``: a failed attempt will be retried. Keys: ``provider``,
          ``method``, ``path``, ``stream``, ``attempt`` (0-based index of the
          attempt that failed), ``retries`` (same number: retries already
          finished before that attempt), ``max_retries``, ``delay`` (seconds
          to sleep), ``reason`` (``status``, ``connect``, ``timeout``,
          ``read_timeout``, ``transport``), ``status_code``, ``request_id``.
        - ``connection_error``: a transport failure that will not be retried,
          including a drop while reading a stream. Keys: those of ``retry``
          except ``max_retries`` and ``delay``, plus ``latency`` (seconds) and
          ``code`` (``timeout`` or ``connection_error``).
        - ``response``: an HTTP response with status < 400 was accepted.
          ``latency`` is time-to-body for a normal call and time-to-headers
          for a stream. ``cached`` is False.
        - ``http_error``: a final HTTP error (raised as ``APIStatusError``).
        - ``request_error``: the library rejected the body (``code`` is
          ``response_too_large`` or ``invalid_json_response``).
        - ``stream_error``: an error event in the stream (raised as
          ``APIStreamError``). Keys: ``provider``, ``request_id``, ``retries``,
          ``latency``, ``stream``, ``code``.
        - ``stream_end``: a live stream was closed after a terminal SSE event.
          Keys: ``provider``, ``request_id``, ``retries``, ``latency`` (until
          close), ``stream``, ``complete``.
        - ``cache_hit``: ``chat`` / ``stream_chat`` (and the async twins) served
          a stored response. No ``response`` event is emitted. Keys:
          ``provider``, ``stream``, ``model``, ``request_id``, ``retries``,
          ``latency`` (the stored values), ``cached``.
        """
        self.client.add_event_listener(event, listener)

    def remove_event_listener(self, event: Optional[str], listener: Callable[..., Any]) -> None:
        """Remove one registration of ``listener`` for ``event``.

        ``event`` must match the value passed to ``add_event_listener`` (``None``
        only removes an all-events registration). An unknown event name raises
        ``LLMConfigError`` (``code="invalid_event"``). Removing a listener that
        was not registered does nothing. Comparison is by identity.
        """
        self.client.remove_event_listener(event, listener)

    async def achat(
        self,
        messages: List[Dict[str, Any]],
        *,
        system: Union[Optional[str], _Unset] = UNSET,
        max_tokens: Union[Optional[int], _Unset] = UNSET,
        temperature: Union[Optional[float], _Unset] = UNSET,
        extra: Union[Optional[Dict[str, Any]], _Unset] = UNSET,
        schema: Any = None,
        tools: Any = None,
        timeout: Optional[float] = None,
    ) -> ChatResult:
        """Async `chat()`: send messages and return a `ChatResult`.

        `timeout` (seconds) overrides the client timeout for this call only (`None` keeps
        the client's setting). It is a per-operation timeout, not a total deadline: retries
        extend it. Use `asyncio.wait_for()` for a hard deadline.

        `schema` works as in `chat()`: the validated value lands in `ChatResult.parsed`
        (docs/structured.md). `tools` works as in `chat()` (docs/tools.md).
        """
        structured = interpret_schema(schema, self.client.lang)
        normalized = interpret_tools(tools, self.client.lang)
        kw = self._prepare(messages, system, max_tokens, temperature, extra)
        kw["extra"] = inject_schema_extra(self.client.api_format, kw["extra"], structured)
        kw["extra"] = inject_tools_extra(self.client.api_format, kw["extra"], normalized)
        result = await self._get_async_client().achat(timeout=timeout, **kw)  # type: ignore[attr-defined]
        if result.tool_calls:
            return result
        return parse_structured_result(
            result, self.provider, structured, self.client.lang, api_format=self.client.api_format
        )

    async def atranscribe(
        self,
        file: Union[str, bytes, "os.PathLike[str]"],
        *,
        extra: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> str:
        """Async `transcribe()`; the file is read in a worker thread."""
        fields = self._transcribe_form(file, extra)
        part = await asyncio.to_thread(resolve_audio, file, self.client.lang)
        response = await self._get_async_client().request(
            "/audio/transcriptions",
            files={"file": part},
            form_data=fields,
            timeout=timeout,
        )
        return self._transcript_text(response)

    async def aembed(
        self,
        input: Union[str, Sequence[str]],
        *,
        dimensions: Optional[int] = None,
        extra: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> EmbeddingResult:
        """Async version of :meth:`embed`."""
        body, expected = build_embedding_body(
            self.client, self.provider, self.model, input, dimensions, extra
        )
        response = await self._get_async_client().request(
            EMBEDDINGS_PATH, body, timeout=timeout
        )
        return parse_embedding_response(response, expected, self.client.lang)

    async def amodels(self, *, raw: bool = False, timeout: Optional[float] = None) -> List[Any]:
        """Async version of :meth:`models`."""
        client = self._get_async_client()
        pages = ModelPages(self.provider, client, raw)
        while pages.path is not None:
            response = await client.request(pages.path, None, method="GET", headers=pages.headers, timeout=timeout)
            pages.accept(response)
        return pages.items

    async def aask(
        self,
        prompt: Union[str, List[Dict[str, Any]]],
        *,
        system: Union[Optional[str], _Unset] = UNSET,
        max_tokens: Union[Optional[int], _Unset] = UNSET,
        temperature: Union[Optional[float], _Unset] = UNSET,
        extra: Union[Optional[Dict[str, Any]], _Unset] = UNSET,
        images: Optional[Sequence[Union[str, bytes, os.PathLike]]] = None,
        timeout: Optional[float] = None,
    ) -> str:
        """Async `ask()`: send a prompt or message history and return answer text.

        A list is treated as `chat()` messages and is not modified.
        `timeout` is the same as in `achat()`. `images` works as in `ask()`; files
        are read in a worker thread.
        """
        msgs = await self._aprompt_messages(prompt, images)
        result = await self.achat(
            msgs,
            system=system,
            max_tokens=max_tokens,
            temperature=temperature,
            extra=extra,
            timeout=timeout,
        )
        return result.text

    def astream(
        self,
        prompt: Union[str, List[Dict[str, Any]]],
        *,
        system: Union[Optional[str], _Unset] = UNSET,
        max_tokens: Union[Optional[int], _Unset] = UNSET,
        temperature: Union[Optional[float], _Unset] = UNSET,
        extra: Union[Optional[Dict[str, Any]], _Unset] = UNSET,
        images: Optional[Sequence[Union[str, bytes, os.PathLike]]] = None,
        timeout: Optional[float] = None,
    ) -> AsyncIterator[str]:
        """Deprecated: use `aask_stream()`. Kept as an alias that delegates to it."""
        return self.aask_stream(
            prompt,
            images=images,
            system=system,
            max_tokens=max_tokens,
            temperature=temperature,
            extra=extra,
            timeout=timeout,
        )

    def aask_stream(
        self,
        prompt: Union[str, List[Dict[str, Any]]],
        *,
        system: Union[Optional[str], _Unset] = UNSET,
        max_tokens: Union[Optional[int], _Unset] = UNSET,
        temperature: Union[Optional[float], _Unset] = UNSET,
        extra: Union[Optional[Dict[str, Any]], _Unset] = UNSET,
        images: Optional[Sequence[Union[str, bytes, os.PathLike]]] = None,
        timeout: Optional[float] = None,
    ) -> AsyncIterator[str]:
        """Async `ask_stream()`: send a prompt or message history and iterate answer text deltas.

        A list is treated as messages and is not modified. Uses `achat_stream()`
        (use `async for`, no `await`). `images` works as in `ask()`; the arguments
        are checked now, but files are read at the first iteration (in a worker thread).
        """
        items = check_images(images, self.client.lang)
        if not items:
            return self.achat_stream(
                self._prompt_messages(prompt),
                system=system,
                max_tokens=max_tokens,
                temperature=temperature,
                extra=extra,
                timeout=timeout,
            )
        check_prompt_for_images(prompt, self.client.lang)
        return _AsyncTextStream(
            self, [], system, max_tokens, temperature, extra, timeout, media=(prompt, items)
        )

    def achat_stream(
        self,
        messages: List[Dict[str, Any]],
        *,
        system: Union[Optional[str], _Unset] = UNSET,
        max_tokens: Union[Optional[int], _Unset] = UNSET,
        temperature: Union[Optional[float], _Unset] = UNSET,
        extra: Union[Optional[Dict[str, Any]], _Unset] = UNSET,
        timeout: Optional[float] = None,
    ) -> AsyncIterator[str]:
        """Async `chat_stream()`: return an async iterator of answer text deltas.

        Use it directly with `async for` (no `await`). The request starts at the first
        iteration, so connection and HTTP errors are raised there. `request_id` and
        `retries` are set once that iteration has received the response headers,
        before the first text delta is yielded (they stay None if the call fails
        before headers). Call `aclose()` on the returned iterator to stop a stream
        early. `timeout` is the same as in `achat()` (for a stream it is the time
        to wait for the next data).
        """
        return _AsyncTextStream(self, messages, system, max_tokens, temperature, extra, timeout)

    async def aclose(self) -> None:
        """Close both the async client (if it was created) and the sync client.

        Safe to call more than once. A closed `LLM` cannot be used again; create a new
        one with `llm()` (for example, one per `asyncio.run()`).
        """
        try:
            if self._async_client_instance is not None:
                await self._async_client_instance.aclose()
        finally:
            # Close the sync client even if closing the async client is cancelled.
            self.client.close()

    async def __aenter__(self) -> "LLM":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.aclose()


class _TextStream:
    """Iterator of non-empty text deltas returned by `LLM.chat_stream()` / `ask_stream()`.

    `request_id` and `retries` are copied from the underlying chunk iterator,
    which already has them when `chat_stream()` returns.
    """

    def __init__(self, chunks: Any) -> None:
        self._chunks = chunks
        self.request_id = getattr(chunks, "request_id", None)
        self.retries = getattr(chunks, "retries", 0) or 0
        self._closed = False

    def __iter__(self) -> "_TextStream":
        return self

    @property
    def result(self) -> Optional[ChatResult]:
        """The `ChatResult` of the whole stream once it was read to the end, else None."""
        return getattr(self._chunks, "result", None)

    def __next__(self) -> str:
        if self._closed:
            raise StopIteration
        while True:
            chunk = next(self._chunks)
            if getattr(chunk, "text", None):
                return chunk.text

    def close(self) -> None:
        """Stop the stream and close the response. Safe to call more than once."""
        if self._closed:
            return
        self._closed = True
        close = getattr(self._chunks, "close", None)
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


class _AsyncTextStream:
    """Async iterator returned by `LLM.achat_stream()` / `aask_stream()`; yields non-empty text deltas.

    The request is sent at the first `__anext__()`, not when the stream is created.
    """

    def __init__(
        self,
        owner: LLM,
        messages: List[Dict[str, Any]],
        system: Union[Optional[str], _Unset],
        max_tokens: Union[Optional[int], _Unset],
        temperature: Union[Optional[float], _Unset],
        extra: Union[Optional[Dict[str, Any]], _Unset],
        timeout: Optional[float] = None,
        media: Optional[Any] = None,
    ) -> None:
        self._owner = owner
        self._media = media  # (prompt, images) whose files are read at the first iteration
        self._args = (messages, system, max_tokens, temperature, extra)
        self._timeout = timeout
        self._chunks: Any = None
        self._done = False
        # Filled once the first iteration has received response headers.
        self.request_id: Optional[str] = None
        self.retries: int = 0

    def __aiter__(self) -> "_AsyncTextStream":
        return self

    @property
    def result(self) -> Optional[ChatResult]:
        """The `ChatResult` of the whole stream once it was read to the end, else None."""
        return getattr(self._chunks, "result", None)

    async def __anext__(self) -> str:
        if self._done:
            raise StopAsyncIteration
        try:
            if self._chunks is None:
                if self._media is not None:
                    msgs = await self._owner._aprompt_messages(*self._media)
                    self._args = (msgs,) + self._args[1:]
                kw = self._owner._prepare(*self._args)
                client = self._owner._get_async_client()
                self._chunks = await client.stream_chat(timeout=self._timeout, **kw)  # type: ignore[attr-defined]
                self.request_id = getattr(self._chunks, "request_id", None)
                self.retries = getattr(self._chunks, "retries", 0) or 0
            while True:
                chunk = await self._chunks.__anext__()
                if chunk.text:
                    return chunk.text
        except StopAsyncIteration:
            self._done = True
            raise
        except BaseException:
            # Errors and asyncio.CancelledError: release the response, then propagate.
            self._done = True
            await self._close_chunks()
            raise

    async def _close_chunks(self) -> None:
        if self._chunks is not None:
            await self._chunks.aclose()

    async def aclose(self) -> None:
        """Stop the stream and close the response. Safe to call more than once."""
        self._done = True
        await self._close_chunks()


def llm(spec: str, **options: Any) -> LLM:
    """Create an `LLM` from a specification, for example `llm("openai:gpt-6-luna")`."""
    return LLM(spec, **options)
