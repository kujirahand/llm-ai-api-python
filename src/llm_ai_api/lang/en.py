"""English messages. This is the fallback catalog: every message ID must exist here."""

MESSAGES = {
    # 設定
    "missing_api_key": (
        "No API key found for {provider}. "
        "Pass api_key=... or set the {env} environment variable."
    ),
    "invalid_model_spec": (
        'Specify the model as "provider:model" (e.g. "openai:gpt-6-luna"): {spec!r}'
    ),
    "invalid_log": "Invalid log setting: {detail}",
    "invalid_cache": "Invalid cache setting: {detail}",
    "invalid_connection": "Invalid connection setting: {detail}",
    "invalid_url": "Invalid URL: {url}",
    "invalid_messages": "Messages must be a non-empty list of dictionaries.",
    "invalid_media": "Invalid images= argument: {reason}",
    "media_reason_not_list": "pass a list of images, even for a single image.",
    "media_reason_bad_item": "each image must be a file path, bytes, or an http(s) URL string (got {kind}).",
    "media_reason_needs_text": "images= can only be used when the prompt is a string; put the image parts into the messages yourself.",
    "media_reason_unknown_type": "cannot tell the image type (supported: PNG, JPEG, GIF, WEBP): {source}",
    "media_reason_read_error": "cannot read the image file: {source}",
    "invalid_audio": "Invalid audio input: {reason}",
    "media_reason_bad_audio": "the audio must be a file path or bytes (got {kind}).",
    "media_reason_unknown_audio": "cannot tell the audio type (supported: WAV, MP3, FLAC, OGG, WEBM, M4A): {source}",
    "media_reason_audio_read_error": "cannot read the audio file: {source}",
    "media_reason_bad_extra": "extra[{key!r}] cannot be sent as a form field (got {kind}); use a string, number, bool, or a list of them.",
    "media_reason_bad_extra_arg": "extra must be a dict (got {kind}).",
    "unsupported_modality": "{provider} does not support {modality} through this library; only OpenAI does. Use the raw layer (client.request) if the API offers it.",
    "invalid_multipart_body": "body must be None when files= or form_data= is given.",
    "invalid_option": "{name} must be a finite number of 0 or more: {value!r}",
    "invalid_schema": "schema= must be a JSON Schema dict or a pydantic-v2-compatible model.",
    "invalid_schema_cyclic": "The schema contains a circular reference.",
    "invalid_schema_too_deep": "The schema exceeds the maximum nesting depth ({limit}).",
    "invalid_tools": "Invalid tools= or tool_results() argument.",
    "invalid_event": "Unknown event {event!r}. Known events: {known}.",
    "invalid_listener": "An event listener must be callable.",
    "unknown_provider": "Unknown provider: {provider!r} (supported: {supported})",
    "invalid_provider": "Invalid register_provider() argument: {detail}",
    "provider_exists": "Provider name {name!r} is already taken. Built-in names and aliases can never be replaced; pass replace=True to replace a provider you registered yourself.",
    "missing_api_key_no_env": "No API key found for {provider}. Pass api_key=....",
    "cache_dir_not_set": "Set cache_dir=... or the LLM_AI_API_CACHE_DIR environment variable to choose the cache directory.",
    # Commands (claude-code / codex / agy)
    "cli_not_found": "The `{command}` command was not found. Install it, and check that it is on PATH.",
    "cli_not_logged_in": "`{command}` is not logged in. Run `{login}`.",
    "cli_not_subscription": "Stopped because `{command}` is not logged in with a subscription account, so API charges could apply. Run `{login}`.",
    "cli_login_unknown": "Could not read the login status of `{command}`. Update the command, or run `{login}`.",
    "cli_timeout": "`{command}` did not finish in time. Try a larger timeout=.",
    "cli_error": "`{command}` failed: {detail}",
    "unsupported_option": "{provider} runs a command and does not support {what}. Use an API provider for this.",
    # 通信
    "timeout": "The request timed out. Try a larger timeout=, or check your network.",
    "connection_error": "Could not connect to the API: {detail}",
    "stream_timeout": "Reading the stream timed out.",
    "stream_connection_error": "Reading the stream failed: {detail}",
    "unclosed_stream": "A stream was garbage-collected without being closed; call aclose() when you stop early.",
    "invalid_json_response": "The response was not valid JSON: {preview!r}",
    "unsupported_models": "Model listing is not supported for provider {provider}.",
    "invalid_models_response": "The models response must contain a list in {field!r} (received {kind}).",
    "models_page_limit": "Model listing exceeded the pagination limit ({limit} pages).",
    "models_item_limit": "Model listing exceeded the item limit ({limit} items).",
    "unsupported_embeddings": "{provider} does not support embeddings through this library. Use a provider with an OpenAI-compatible /embeddings endpoint.",
    "invalid_embed_input": "embed() input must be a string or a non-empty list of strings.",
    "invalid_embed_extra": "embed() extra must be a dict.",
    "invalid_embeddings_response": "The embeddings response did not match the input: expected {expected} vector(s) of finite numbers, all the same size, one per input.",
    "invalid_transcription_response": "The transcription response did not contain a string 'text' field (keys and types: {shape}).",
    "response_too_large": "The response is larger than the size limit ({limit} bytes)",
    # API エラー
    "api_error": "{provider} API error (HTTP {status})",
    "stream_incomplete": "{provider} stream ended without a terminal event",
    "stream_error": "{provider} stream error",
    "output_refused": "{provider} refused the structured output. Review the input, or try a different model.",
    "output_incomplete": "{provider} did not finish the structured output. Increase max_tokens, or shorten the input, and try again.",
    "invalid_structured_output": "The response from {provider} could not be read as structured output. Check the schema and whether the model supports structured output.",
    "hint_400": (
        "Hint: parameters this library knows the model rejects are omitted before "
        "the request. If this is still HTTP 400, check the request and remove the "
        "other parameters you sent. Some models reject values such as temperature "
        "even at their defaults."
    ),
    "hint_401": "Hint: check that the API key is correct and has not expired or been revoked.",
    "hint_403": "Hint: this API key may not have permission to use this model or feature.",
    "hint_404": "Hint: check the model name and the base URL.",
    "hint_429": "Hint: rate limit or quota exceeded. Wait a while and retry, or check your plan and billing.",
    "hint_credits": "Hint: check your billing and credit settings.",
    "hint_server": "Hint: the service may be having trouble. Wait a while and retry.",
}
