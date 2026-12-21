#!/usr/bin/python3
"""Client for interacting with OpenAI Responses API using direct HTTP requests."""

import json
import logging
import os
import time
from functools import wraps
from typing import Any, Callable, Dict, List, Optional, Tuple, TypeVar

import requests

import clients.lib
import constants
from clients.keys import load_key
from clients.types import Response
from util.telemetry import LLMUsage

# Configure logging
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(filename)s:%(lineno)d - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

# Model identifiers
TEST_MODEL = "gpt-5.4-mini"
PROD_MODEL = "gpt-4o-2024-11-20"
DEFAULT_MODEL = TEST_MODEL
DEFAULT_TIMEOUT = 50
API_BASE = "https://api.openai.com/v1"


F = TypeVar("F", bound=Callable[..., Any])


def is_gpt5_nano_or_mini_model(model: str) -> bool:
    """Return whether the model is a GPT-5 cheap-tier (nano/mini-class) variant.

    gpt-5.6-luna and gpt-6-luna are mini-class on price and performance despite
    not carrying a "-mini" suffix, so they are matched explicitly.
    """
    if model.startswith(("gpt-5.6-luna", "gpt-6-luna")):
        return True
    return model.startswith("gpt-5") and (model.endswith("-nano") or model.endswith("-mini"))


# Valid reasoning effort values by model family.
# gpt-5.4-*, gpt-5.6-luna and gpt-6-luna support: "none", "low", "medium", "high"
# Other reasoning models (o1, o3, gpt-5.x non-5.4) support: "minimal", "low", "medium", "high"
_GPT54_VALID_EFFORTS = frozenset(["none", "low", "medium", "high"])
_DEFAULT_VALID_EFFORTS = frozenset(["minimal", "low", "medium", "high"])

# The luna models additionally accept "xhigh" and "max" at the API level, but this
# product deliberately does not use them: they are rejected rather than clamped
# down to "high" so a caller asking for more reasoning fails loudly instead of
# silently getting less than it requested.
_DISALLOWED_EFFORTS = frozenset(["xhigh", "max"])


# Full-size models we use for hard retries, not bulk work.  Their API default
# effort spent most of a short translation answer's output tokens on reasoning,
# so they run at "low", the lowest level these models accept.
_LOW_EFFORT_MODEL_PREFIXES = ("gpt-6.2-sol", "gpt-6.1-terra")


def _uses_gpt54_effort_scale(model: str) -> bool:
    """Return whether the model uses the gpt-5.4-style effort scale (supports "none")."""
    return model.startswith(("gpt-5.4", "gpt-5.6-luna", "gpt-6-luna"))


def reasoning_effort_for_model(model: str, requested_effort: str) -> Optional[str]:
    """Return the appropriate reasoning effort string for a model, or None to omit reasoning.

    gpt-5.4-series and the luna models support "none" (disables reasoning), "low",
    "medium", "high"; "minimal" is mapped to "low" for them.
    Other models support "minimal", "low", "medium", "high".
    Returns None if effort is "none" for models without a "none" level
    (best-effort disable).

    "xhigh" and "max" are rejected for every model even where the API accepts
    them; see _DISALLOWED_EFFORTS.

    Raises ValueError for invalid effort values.
    """
    if requested_effort in _DISALLOWED_EFFORTS:
        raise ValueError(
            f"Reasoning effort '{requested_effort}' is not used in this product "
            f"(requested for model '{model}'). Use at most 'high'."
        )

    if _uses_gpt54_effort_scale(model):
        valid = _GPT54_VALID_EFFORTS
        effort = "low" if requested_effort == "minimal" else requested_effort
    else:
        valid = _DEFAULT_VALID_EFFORTS
        effort = requested_effort

    if effort not in valid:
        raise ValueError(
            f"Invalid reasoning effort '{requested_effort}' for model '{model}'. "
            f"Valid values: {sorted(valid)}"
        )
    return effort


def measure_completion(func: F) -> Callable[..., tuple[Any, float]]:
    """Decorator to measure completion API call duration."""

    @wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> tuple[Any, float]:
        start_time = time.time()
        result = func(*args, **kwargs)
        duration_ms = (time.time() - start_time) * 1000
        return result, duration_ms

    return wrapper


def build_responses_request(
    model: str,
    prompt: str,
    *,
    context: Optional[str] = None,
    json_schema: Optional[Any] = None,
    brief: bool = False,
    max_tokens: Optional[int] = None,
    messages: Optional[List[clients.lib.ChatMessage]] = None,
) -> Dict[str, Any]:
    """Build the Responses API request body ``OpenAIClient.generate_chat`` sends.

    Shared with the Batch API path, so a batched request is the live request by
    construction rather than by a copy kept in step by hand.

    Returns:
        The request body; ``max_output_tokens`` is the resolved output-token limit.
    """
    # gpt-5 and gpt-6 models don't support custom temperature (only default value of 1)
    is_gpt5_model = model.startswith(("gpt-5", "gpt-6"))
    is_gpt5_nano_or_mini = is_gpt5_nano_or_mini_model(model)

    token_limit = clients.lib.resolve_output_tokens(
        model, brief=brief, requested=max_tokens, backend_default=4096
    )
    request_kwargs: Dict[str, Any] = {
        "model": model,
        # The Responses API accepts either a string or a list of role/content
        # message items; consecutive same-role messages are permitted.
        "input": messages if messages else prompt,
    }

    # Add instructions (system message) if context provided
    if context:
        request_kwargs["instructions"] = context

    # Only set temperature for models that support it
    if not is_gpt5_model:
        request_kwargs["temperature"] = 0.35

    # The Responses API takes max_output_tokens for every model, reasoning
    # or not.
    request_kwargs["max_output_tokens"] = token_limit

    # Set reasoning and text parameters for GPT-5 nano and mini variants
    if is_gpt5_nano_or_mini:
        effort = reasoning_effort_for_model(
            model, "none" if _uses_gpt54_effort_scale(model) else "minimal"
        )
        request_kwargs["reasoning"] = {"effort": effort}
        # Only set text verbosity if not overridden by JSON schema below
        if not json_schema:
            request_kwargs["text"] = {"verbosity": "low"}
    elif model.startswith(_LOW_EFFORT_MODEL_PREFIXES):
        request_kwargs["reasoning"] = {"effort": reasoning_effort_for_model(model, "low")}

    # If JSON schema provided, configure for structured response
    if json_schema:
        if isinstance(json_schema, clients.lib.Schema):
            schema_obj = json_schema
        else:
            schema_obj = clients.lib.schema_from_dict(json_schema)

        clean_schema = clients.lib.to_openai_schema(schema_obj)

        # Lower temperature for structured output (only for models that support it)
        if not is_gpt5_model:
            request_kwargs["temperature"] = 0.15

        # Use text.format for structured outputs in Responses API
        text_config: Dict[str, Any] = {
            "format": {
                "type": "json_schema",
                "name": "Details",
                "description": "N/A",
                "strict": True,
                "schema": clean_schema,
            }
        }

        # For GPT-5 nano and mini variants, also include verbosity
        if is_gpt5_nano_or_mini:
            text_config["verbosity"] = "low"

        request_kwargs["text"] = text_config

    return request_kwargs


def parse_responses_output(response_data: Dict[str, Any]) -> Tuple[str, Optional[str]]:
    """Return ``(output_text, reasoning_summary)`` from a Responses API response body.

    Missing pieces come back as ``""`` / ``None``; the caller decides whether an
    empty or incomplete response is an error.
    """
    response_content = ""
    reasoning_text: Optional[str] = None
    if response_data.get("output"):
        for output_item in response_data["output"]:
            item_type = output_item.get("type")
            if item_type == "reasoning":
                # Capture reasoning summary if present
                summary_parts = []
                for content_item in output_item.get("summary", []):
                    if content_item.get("type") == "summary_text":
                        summary_parts.append(content_item.get("text", ""))
                if summary_parts:
                    reasoning_text = "\n".join(summary_parts)
            elif item_type == "message" and not response_content:
                for content_item in output_item.get("content", []):
                    if content_item.get("type") == "output_text":
                        response_content = content_item.get("text", "")
                        break
    return response_content, reasoning_text


class OpenAIClient:
    """Client for making direct HTTP requests to OpenAI Responses API."""

    def __init__(
        self, timeout: int = DEFAULT_TIMEOUT, debug: bool = False, api_key: Optional[str] = None
    ):
        """Initialize OpenAI client with API key.

        Args:
            timeout: Request timeout in seconds
            debug: Whether to enable debug logging
            api_key: Optional API key to use instead of loading from file.
                     Useful for API server use where keys come from request parameters.
        """
        self.timeout = timeout
        self.debug = debug
        if debug:
            logger.setLevel(logging.DEBUG)
            logger.debug("Initialized OpenAIClient in debug mode")

        # Use provided api_key if given, otherwise load from file
        self.api_key = api_key if api_key else load_key("openai", required=False)
        if self.api_key:
            self.headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            }
        else:
            self.headers = {}

    @measure_completion
    def _create_response(self, **kwargs: Any) -> Dict[str, Any]:
        """Make direct HTTP request to OpenAI responses endpoint."""
        clients.lib.assert_llm_calls_enabled("openai")

        url = f"{API_BASE}/responses"

        if self.debug:
            logger.debug("Making request to %s", url)
            logger.debug("Request data: %s", json.dumps(kwargs, indent=2))

        response = requests.post(url, headers=self.headers, json=kwargs, timeout=self.timeout)

        if response.status_code != 200:
            error_msg = f"Error {response.status_code}: {response.text}"
            logger.error(error_msg)
            raise Exception(error_msg)

        result: Dict[str, Any] = response.json()
        return result

    def warm_model(self, model: str) -> bool:
        """Simulate model warmup (not needed for OpenAI but kept for API compatibility)."""
        if self.debug:
            logger.debug("Model warmup not required for OpenAI: %s", model)
        return True

    def generate_chat(
        self,
        prompt: str,
        model: str = DEFAULT_MODEL,
        brief: bool = False,
        json_schema: Optional[Any] = None,
        context: Optional[str] = None,
        messages: Optional[List[clients.lib.ChatMessage]] = None,
        max_tokens: Optional[int] = None,
    ) -> Response:
        """
        Generate chat response using OpenAI Responses API.

        Args:
            prompt: The main prompt/question (ignored if ``messages`` is given)
            model: Model to use for generation
            max_tokens: Explicit output-token limit, normally from
                ``clients.lib.limit_from_estimate()``. When None the backend
                default applies, which is what every caller got before this
                parameter existed.
            brief: Whether to limit response length
            json_schema: Schema for structured response (if provided, returns JSON)
            context: Optional context to include before the prompt
            messages: Optional provider-neutral message list. The Responses API
                accepts consecutive same-role messages, so these are passed as-is.

        Returns:
            Response containing response_text, structured_data, and usage
            For text responses, structured_data will be empty dict
            For JSON responses, response_text will be empty string

        Raises:
            RuntimeError: If API key is not available
        """
        # Check if API key is available
        if not self.api_key:
            raise RuntimeError("OpenAI API key not available. Please ensure the key file exists.")

        if self.debug:
            logger.debug("Generating chat response")
            logger.debug("Model: %s", model)
            logger.debug("Brief mode: %s", brief)
            logger.debug("Context: %s", context)
            logger.debug("JSON schema: %s", json_schema)

        request_kwargs = build_responses_request(
            model,
            prompt,
            context=context,
            json_schema=json_schema,
            brief=brief,
            max_tokens=max_tokens,
            messages=messages,
        )
        token_limit = request_kwargs["max_output_tokens"]

        response_data, duration_ms = self._create_response(**request_kwargs)

        response_content, reasoning_text = parse_responses_output(response_data)

        if self.debug:
            logger.debug("Response content: %s", response_content)

        # Calculate token usage
        usage_data = response_data.get("usage", {})
        output_tokens = usage_data.get("output_tokens", 0)
        # Unlike Anthropic's, these are a breakdown of input_tokens, not beside it.
        input_details = usage_data.get("input_tokens_details") or {}
        usage = LLMUsage.from_api_response(
            {
                "prompt_tokens": usage_data.get("input_tokens", 0),
                "completion_tokens": output_tokens,
                "cached_tokens": input_details.get("cached_tokens", 0),
                "cache_write_tokens": input_details.get("cache_write_tokens", 0),
                "total_duration": duration_ms,
            },
            model=model,
        )

        # Did generation stop because it ran out of room?
        #
        # Spending the entire budget is the surest signal, and the only one that
        # needs no cooperation from the provider: a response that ended on its
        # own terms stops short of the cap, so landing exactly on it means the
        # cap did the stopping. The status flags are checked too because they
        # name the reason, but they can be absent or unset while the token count
        # cannot lie.
        response_status = response_data.get("status")
        incomplete_details = response_data.get("incomplete_details") or {}
        incomplete_reason = incomplete_details.get("reason")
        hit_token_limit = isinstance(output_tokens, int) and output_tokens >= token_limit
        # With reasoning models the envelope can come back "incomplete" carrying
        # only a reasoning item and no message content at all.
        status_says_truncated = response_status == "incomplete" and (
            incomplete_reason == "max_output_tokens" or not response_content
        )
        truncated = hit_token_limit or status_says_truncated

        # A truncated response is a failed call, not a short one: the JSON is cut
        # mid-array and any prefix that happens to parse is missing data the
        # caller asked for. Raise rather than returning it -- callers merge a
        # returned dict into a success result and would persist the fragment.
        if truncated:
            raise clients.lib.TruncatedResponseError(
                f"OpenAI stopped generating at the {token_limit}-token output limit "
                f"(model={model}, output_tokens={output_tokens}, "
                f"status={response_status!r}, reason={incomplete_reason!r}). "
                f"Raise the limit or split the request."
            )

        # Parse JSON response if schema was provided
        if json_schema:
            try:
                structured_data = json.loads(response_content)
                response_text = ""
            except json.JSONDecodeError as exc:
                # Do not return {"error": ...} here: structured_data is merged
                # into the caller's result dict, so an error payload reads as a
                # successful response with odd keys.
                raise ValueError(
                    f"Failed to parse JSON response from {model}: {response_content!r}"
                ) from exc
        else:
            response_text = response_content
            structured_data = {}

        if self.debug:
            if response_text:
                logger.debug("Response text: %s", response_text)
            elif structured_data:
                logger.debug("Structured data: %s", structured_data)
            else:
                logger.debug("No response text or structured data")
            logger.debug("Usage metrics: %s", usage.to_dict())

        return Response(
            response_text=response_text,
            structured_data=structured_data,
            usage=usage,
            additional_thought=reasoning_text,
        )


# Lazy client instance - only created when first accessed
_client: Optional[OpenAIClient] = None


def _get_client() -> OpenAIClient:
    """Get or create the default client instance."""
    global _client
    if _client is None:
        _client = OpenAIClient(debug=False)
    return _client


# Expose key functions at module level for API compatibility
def warm_model(model: str) -> bool:
    return _get_client().warm_model(model)


def generate_chat(
    prompt: str,
    model: str = DEFAULT_MODEL,
    brief: bool = False,
    json_schema: Optional[Any] = None,
    context: Optional[str] = None,
) -> Response:
    """
    Generate a chat response using OpenAI Responses API.

    Returns:
        Response containing response_text, structured_data, and usage
        For text responses, structured_data will be empty dict
        For JSON responses, response_text will be empty string
    """
    return _get_client().generate_chat(prompt, model, brief, json_schema, context)
