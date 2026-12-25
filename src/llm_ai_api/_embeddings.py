"""Embedding helpers (internal): argument checks, request body, response parsing.

No I/O; `LLM.embed()` and `LLM.aembed()` share these functions.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .errors import LLMConfigError, LLMError
from .lang import t
from .openai import _usage_from
from .types import EmbeddingResult

EMBEDDINGS_PATH = "/embeddings"


def build_embedding_body(
    client: Any, provider: str, model: str, value: Any, dimensions: Any, extra: Any
) -> Tuple[Dict[str, Any], int]:
    """Check the arguments of `embed()`; return the request body and the vector count.

    `extra` wins. The count is fixed here, before sending: a list in `extra` is shared
    with the caller, who may change it while the request is in flight.
    """
    lang = client.lang
    if not client.supports_embeddings:
        raise LLMConfigError(
            t("unsupported_embeddings", lang, provider=provider), code="unsupported_modality"
        )
    texts: Any = value
    valid = isinstance(value, str)
    if not valid and isinstance(value, Sequence):
        texts = list(value)
        valid = bool(texts) and all(isinstance(text, str) for text in texts)
    if not valid:
        raise LLMConfigError(t("invalid_embed_input", lang), code="invalid_option")
    if extra is not None and not isinstance(extra, dict):
        raise LLMConfigError(t("invalid_embed_extra", lang), code="invalid_option")
    body: Dict[str, Any] = {"model": model, "input": texts}
    if dimensions is not None:
        body["dimensions"] = dimensions
    body.update(extra or {})
    return body, _expected_count(body.get("input"))


def _expected_count(value: Any) -> int:
    """Number of vectors for the `input` that was sent (`extra` may have replaced it)."""
    if isinstance(value, (list, tuple)) and value and not isinstance(value[0], int):
        return len(value)
    return 1  # a string, or one array of token ids


def _is_finite_number(value: Any) -> bool:
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # an int too large for a float
        return False


def _ordered_vectors(data: Any, expected: int) -> Optional[List[List[float]]]:
    """Return the vectors in input order, or None when the response does not match."""
    if not isinstance(data, list) or len(data) != expected:
        return None
    ordered: List[Optional[List[float]]] = [None] * expected
    size: Optional[int] = None
    for position, item in enumerate(data):
        if not isinstance(item, dict):
            return None
        index = item.get("index")
        if index is None:  # some compatible servers omit it
            index = position
        vector = item.get("embedding")
        if type(index) is not int or not 0 <= index < expected or ordered[index] is not None:
            return None
        if (
            not isinstance(vector, list)
            or not vector
            or not all(_is_finite_number(number) for number in vector)
        ):
            return None
        if size is None:
            size = len(vector)
        elif len(vector) != size:  # vectors of different sizes cannot be compared
            return None
        ordered[index] = vector
    return ordered  # type: ignore[return-value]  # every slot was filled exactly once


def parse_embedding_response(
    response: Dict[str, Any], expected: int, lang: Optional[str] = None
) -> EmbeddingResult:
    """Build an `EmbeddingResult`, checking that there is one vector per input."""
    vectors = _ordered_vectors(response.get("data"), expected)
    if vectors is None:
        raise LLMError(
            t("invalid_embeddings_response", lang, expected=expected),
            code="invalid_json_response",
        )
    model = response.get("model")
    return EmbeddingResult(
        embeddings=vectors,
        model=model if isinstance(model, str) else None,
        usage=_usage_from(response.get("usage")),
        raw=response,
    )
