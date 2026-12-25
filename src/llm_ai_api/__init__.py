"""OpenAI / OpenRouter / Claude の API を呼び出す、薄くて壊れにくい HTTP ラッパー。"""

__version__ = "0.6.5"

from . import models
from .anthropic import AnthropicClient
from ._connection import get_connection, set_connection
from .cache import SQLiteCache, clear_cache, get_cache, set_cache
from .errors import (
    APIConnectionError,
    APIStatusError,
    APIStreamError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    InsufficientCreditsError,
    InternalServerError,
    LLMConfigError,
    LLMError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
    StructuredOutputError,
)
from .google import GoogleClient
from .grok import GrokClient
from .llm import LLM, llm
from .lmstudio import LMStudioClient
from .log import JSONLLog, get_log, set_log
from .lang import get_language, set_language
from .muse import MuseClient
from .ollama import OllamaClient
from .openai import OpenAIClient
from ._providers import register_provider
from .openrouter import OpenRouterClient
from .strata import StrataClient
from .types import ChatChunk, ChatResult, EmbeddingResult, SSEEvent, ToolCall, Usage

__all__ = [
    "__version__",
    "llm",
    "register_provider",
    "models",
    "clear_cache",
    "SQLiteCache",
    "set_cache",
    "get_cache",
    "JSONLLog",
    "set_log",
    "get_log",
    "set_connection",
    "get_connection",
    "set_language",
    "get_language",
    "LLM",
    "OpenAIClient",
    "OpenRouterClient",
    "GrokClient",
    "MuseClient",
    "AnthropicClient",
    "GoogleClient",
    "LMStudioClient",
    "OllamaClient",
    "StrataClient",
    "ChatResult",
    "ChatChunk",
    "EmbeddingResult",
    "SSEEvent",
    "Usage",
    "ToolCall",
    "LLMError",
    "LLMConfigError",
    "APIConnectionError",
    "APITimeoutError",
    "APIStatusError",
    "BadRequestError",
    "AuthenticationError",
    "PermissionDeniedError",
    "NotFoundError",
    "RateLimitError",
    "InsufficientCreditsError",
    "InternalServerError",
    "APIStreamError",
    "StructuredOutputError",
]
