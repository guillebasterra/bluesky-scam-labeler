"""Stage 2: a vision LLM judges the three A2 criteria and returns strict JSON.

One `Judge` interface, one backend per provider (Gemini free tier by default,
local Ollama as the free/unlimited alternative). Results are cached on disk
(`labeler/cache.py`) so every post is judged at most once per model and prompt
version, and a cached run reproduces without an API key.

Failures never silently drop a post: 429/5xx are retried with backoff, then
the fallback model is tried; if everything fails the result carries an
`error` and the pipeline applies no label.
"""

import json
import logging
import os
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Callable, List, Optional, Tuple

from labeler.cache import JudgmentCache, cache_key
from labeler.loader import MAX_IMAGES, Post

logger = logging.getLogger(__name__)

# Bump on any prompt or schema change (and log it in results/ITERATION_LOG.md).
PROMPT_VERSION = "v1"

PROVIDER_GEMINI = "gemini"
PROVIDER_OLLAMA = "ollama"
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
DEFAULT_GEMINI_FALLBACK = "gemini-3.5-flash-lite"
DEFAULT_OLLAMA_MODEL = "qwen2.5vl:7b"
GEMINI_THINKING_LEVEL = "LOW"  # 3.8 Flash thinks by default; low keeps latency down

REQUEST_TIMEOUT_SECONDS = 60
TIMEOUT_STATUS_CODE = 504  # client-side timeouts are reported (and retried) like a gateway timeout
RETRYABLE_STATUS_CODES = {429, 500, 503, 504}
DAILY_QUOTA_MARKERS = ("perday", "per day", "daily")
MAX_ATTEMPTS_PER_MODEL = 3
BACKOFF_SECONDS = 2.0

CRITERIA_FIELDS = (
    "depicts_political_figure",
    "likely_manipulated_or_fabricated",
    "financial_ask",
    "claims_endorsement",
)

JUDGMENT_SCHEMA = {
    "type": "object",
    "properties": {
        "depicts_political_figure": {"type": "boolean"},
        "figure_name": {"type": ["string", "null"]},
        "likely_manipulated_or_fabricated": {"type": "boolean"},
        "financial_ask": {"type": "boolean"},
        "claims_endorsement": {"type": "boolean"},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "rationale": {"type": "string"},
    },
    "required": [*CRITERIA_FIELDS, "figure_name", "confidence", "rationale"],
}

PROMPT_INSTRUCTIONS = """\
You are assisting a Trust & Safety labeler on Bluesky. Decide whether this post matches a policy
on political deepfake investment scams. Judge only what is in the post and its images. Answer
each question independently.

1. depicts_political_figure: Does an image recognizably show a real political figure? Political
   figures are current or former elected officials, candidates, appointed officials, and people
   mainly known for political commentary (creators, TV hosts, activists). Celebrities with no
   political role do NOT count. Put the person's name in figure_name (null if none).

2. likely_manipulated_or_fabricated: Is that image AI-generated or AI-edited, OR is a real photo
   composited into fabricated branded material (a fake ad, fake broadcast or news graphic, fake
   official announcement, or fake promo, where the image itself impersonates a media artifact)?
   Answer false for an unedited photo whose fake claim appears only in the post text, and for a
   plain quote card (real photo plus overlaid quote text, with no ad, broadcast or official
   framing). Answer false if no political figure is shown.

3. financial_ask: Does the post (text, image or alt text) promote an investment or a payment
   (crypto giveaway, airdrop, token or coin presale, trading platform, government-backed scheme)
   AND tell the reader how to act (link, QR code, wallet address, app download, "DM us")? News or
   commentary about crypto with no ask is false. Donation or petition links are false.

4. claims_endorsement: Is the figure presented as endorsing or backing the offer, or does the post
   claim government backing? Answer true if the post presents the figure as behind an offer they
   are very unlikely to be connected to (e.g. a third-party giveaway using their name). Answer false
   if no endorsement is claimed or the figure genuinely promotes something they are tied to.

confidence: your confidence (0 to 1) in the overall judgment.
rationale: 1-3 sentences citing the specific evidence (what the image shows, the quoted ask).

Respond with JSON only, matching the schema."""


class JudgmentParseError(ValueError):
    """The model's output wasn't valid JSON matching the schema."""


class BackendError(Exception):
    """A provider call failed; `code` is the HTTP status when known."""

    def __init__(self, message: str, code: Optional[int] = None):
        super().__init__(message)
        self.code = code

    @property
    def retryable(self) -> bool:
        """Worth retrying the same model after a pause."""
        return self.code in RETRYABLE_STATUS_CODES and not self.daily_quota_exhausted

    @property
    def daily_quota_exhausted(self) -> bool:
        """A 429 caused by the free tier's daily cap: retrying today won't help."""
        message = str(self).lower().replace(" ", "")
        return self.code == 429 and any(marker.replace(" ", "") in message for marker in DAILY_QUOTA_MARKERS)


class CallFailed(Exception):
    """Every model and attempt failed."""

    def __init__(self, message: str, attempts: int):
        super().__init__(message)
        self.attempts = attempts


@dataclass
class ModelResponse:
    """Raw output of one successful provider call."""

    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    thought_tokens: int = 0


@dataclass
class JudgeResult:
    """Stage 2 outcome for one post, with everything the eval needs to report."""

    judgment: Optional[dict]
    provider: str
    model_requested: str
    model_used: Optional[str]
    prompt_version: str
    cache_hit: bool = False
    fallback_used: bool = False
    attempts: int = 0  # provider calls made in *this* run (0 on a cache hit)
    llm_latency_s: Optional[float] = None  # latency of the original call (also on cache hits)
    input_tokens: int = 0
    output_tokens: int = 0
    thought_tokens: int = 0
    raw_text: Optional[str] = None
    error: Optional[str] = None

    @property
    def meets_all_criteria(self) -> bool:
        """True only for a valid judgment with all four criteria true."""
        return self.judgment is not None and meets_all_criteria(self.judgment)

    def to_dict(self) -> dict:
        """Plain-dict form for decisions.jsonl."""
        return asdict(self)


# ---------------------------------------------------------------------------
# Prompt and output handling (pure functions, unit-tested)
# ---------------------------------------------------------------------------


def build_prompt(post: Post) -> str:
    """Instructions plus every piece of text the post shows, labeled by where it came from."""
    sections = [PROMPT_INSTRUCTIONS, "", "POST TEXT:", post.text or "(none)"]
    images = post.images[:MAX_IMAGES]
    sections += ["", f"IMAGES: {len(images)} attached, in order."]
    for index, alt in enumerate(post.alt_texts[:MAX_IMAGES], start=1):
        sections.append(f"Image {index} alt text: {alt or '(none)'}")
    if post.embedded_texts:
        sections += ["", "LINK CARD / QUOTED POST TEXT:", *post.embedded_texts]
    if post.links:
        sections += ["", "LINKS:", *post.links]
    return "\n".join(sections)


def strip_code_fence(text: str) -> str:
    """Remove a ```json ... ``` wrapper some models add despite instructions."""
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.split("\n", 1)[1] if "\n" in stripped else ""
        stripped = stripped.rsplit("```", 1)[0]
    return stripped.strip()


def parse_judgment(text: str) -> dict:
    """Parse and validate model output against JUDGMENT_SCHEMA.

    Raises JudgmentParseError on anything malformed, so a bad response is
    never mistaken for a verdict.
    """
    try:
        data = json.loads(strip_code_fence(text))
    except json.JSONDecodeError as error:
        raise JudgmentParseError(f"not JSON: {error}") from error
    if not isinstance(data, dict):
        raise JudgmentParseError("top level is not an object")
    for field_name in CRITERIA_FIELDS:
        if not isinstance(data.get(field_name), bool):
            raise JudgmentParseError(f"{field_name} must be a boolean")
    if data.get("figure_name") is not None and not isinstance(data["figure_name"], str):
        raise JudgmentParseError("figure_name must be a string or null")
    confidence = data.get("confidence")
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
        raise JudgmentParseError("confidence must be a number in [0, 1]")
    if not isinstance(data.get("rationale"), str):
        raise JudgmentParseError("rationale must be a string")
    return {key: data.get(key) for key in JUDGMENT_SCHEMA["properties"]}


def meets_all_criteria(judgment: dict) -> bool:
    """The label decision: all four criteria true."""
    return all(judgment[field_name] for field_name in CRITERIA_FIELDS)


def image_mime_type(image: bytes) -> str:
    """Sniff an image's MIME type from its magic bytes (CDN images are JPEG)."""
    if image.startswith(b"\x89PNG"):
        return "image/png"
    if image.startswith(b"GIF8"):
        return "image/gif"
    if image[:4] == b"RIFF" and image[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


# ---------------------------------------------------------------------------
# Backends
# ---------------------------------------------------------------------------


class GeminiBackend:
    """Google Gemini API (free tier via an AI Studio key). The client is created lazily,
    so fully cached runs work without a key."""

    provider = PROVIDER_GEMINI

    def __init__(self, api_key: Optional[str]):
        self.api_key = api_key
        self._client = None

    def client(self):
        """Create the genai client on first use."""
        if self._client is None:
            if not self.api_key:
                raise BackendError("GEMINI_API_KEY is not set (needed for uncached posts)")
            from google import genai
            from google.genai import types

            http_options = types.HttpOptions(timeout=REQUEST_TIMEOUT_SECONDS * 1000)  # milliseconds
            self._client = genai.Client(api_key=self.api_key, http_options=http_options)
        return self._client

    def generate(self, model: str, prompt: str, images: List[bytes]) -> ModelResponse:
        """One generate_content call with JSON output and low thinking."""
        from google.genai import errors, types

        contents = [prompt] + [
            types.Part.from_bytes(data=image, mime_type=image_mime_type(image)) for image in images
        ]
        config = types.GenerateContentConfig(
            temperature=0,
            response_mime_type="application/json",
            response_json_schema=JUDGMENT_SCHEMA,
            thinking_config=types.ThinkingConfig(thinking_level=GEMINI_THINKING_LEVEL),
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        try:
            response = self.client().models.generate_content(model=model, contents=contents, config=config)
        except errors.APIError as error:
            raise BackendError(str(error), code=error.code) from error
        except Exception as error:  # httpx timeouts / connection resets surface as plain exceptions
            if "timeout" in type(error).__name__.lower() or "timed out" in str(error).lower():
                raise BackendError(f"timed out after {REQUEST_TIMEOUT_SECONDS}s", code=TIMEOUT_STATUS_CODE) from error
            raise BackendError(f"{type(error).__name__}: {error}") from error
        usage = response.usage_metadata
        return ModelResponse(
            text=response.text or "",
            model=model,
            input_tokens=(usage.prompt_token_count or 0) if usage else 0,
            output_tokens=(usage.candidates_token_count or 0) if usage else 0,
            thought_tokens=(usage.thoughts_token_count or 0) if usage else 0,
        )


class OllamaBackend:
    """A local open-weights vision model served by Ollama (free, unlimited, slower)."""

    provider = PROVIDER_OLLAMA

    def generate(self, model: str, prompt: str, images: List[bytes]) -> ModelResponse:
        """One chat call with the JSON schema as the output format."""
        import ollama

        message = {"role": "user", "content": prompt, "images": images}
        try:
            response = ollama.chat(
                model=model, messages=[message], format=JUDGMENT_SCHEMA, options={"temperature": 0}
            )
        except ollama.ResponseError as error:
            raise BackendError(str(error), code=error.status_code) from error
        except ConnectionError as error:
            raise BackendError(f"Ollama not reachable: {error}") from error
        return ModelResponse(
            text=response.message.content or "",
            model=model,
            input_tokens=response.prompt_eval_count or 0,
            output_tokens=response.eval_count or 0,
        )


# ---------------------------------------------------------------------------
# Judge: cache + retries + fallback around a backend
# ---------------------------------------------------------------------------


class Judge:
    """Judge posts with a backend, caching results and retrying/falling back on errors."""

    def __init__(
        self,
        backend,
        model: str,
        fallback_model: Optional[str] = None,
        cache: Optional[JudgmentCache] = None,
        max_attempts: int = MAX_ATTEMPTS_PER_MODEL,
        backoff_s: float = BACKOFF_SECONDS,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.perf_counter,
    ):
        self.backend = backend
        self.model = model
        self.fallback_model = fallback_model
        self.cache = cache
        self.max_attempts = max_attempts
        self.backoff_s = backoff_s
        self.sleep = sleep
        self.clock = clock

    @property
    def provider(self) -> str:
        return self.backend.provider

    @classmethod
    def from_env(cls, cache: Optional[JudgmentCache] = None) -> "Judge":
        """Build the judge configured in .env (LLM_PROVIDER, LLM_MODEL, LLM_FALLBACK_MODEL...)."""
        provider = os.getenv("LLM_PROVIDER", PROVIDER_GEMINI).strip().lower()
        cache = cache if cache is not None else JudgmentCache()
        if provider == PROVIDER_OLLAMA:
            return cls(OllamaBackend(), os.getenv("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL), cache=cache)
        if provider != PROVIDER_GEMINI:
            raise ValueError(f"Unknown LLM_PROVIDER {provider!r} (use gemini or ollama)")
        return cls(
            GeminiBackend(os.getenv("GEMINI_API_KEY")),
            model=os.getenv("LLM_MODEL", DEFAULT_GEMINI_MODEL),
            fallback_model=os.getenv("LLM_FALLBACK_MODEL", DEFAULT_GEMINI_FALLBACK) or None,
            cache=cache,
        )

    def judge(self, post: Post) -> JudgeResult:
        """Return the cached judgment, or call the model (with retries and fallback)."""
        key = cache_key(post, self.model, PROMPT_VERSION)
        cached = self.cache.get(key) if self.cache else None
        if cached is not None:
            return self.result_from_cache(cached)

        start = self.clock()
        try:
            response, attempts, fallback_used = self.call_with_fallback(build_prompt(post), post.images[:MAX_IMAGES])
        except CallFailed as failure:
            logger.error("Stage 2 failed for %s: %s", post.source_id, failure)
            return self.error_result(str(failure), attempts=failure.attempts)
        latency = self.clock() - start

        result = JudgeResult(
            judgment=None,
            provider=self.provider,
            model_requested=self.model,
            model_used=response.model,
            prompt_version=PROMPT_VERSION,
            fallback_used=fallback_used,
            attempts=attempts,
            llm_latency_s=round(latency, 3),
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            thought_tokens=response.thought_tokens,
            raw_text=response.text,
        )
        try:
            result.judgment = parse_judgment(response.text)
        except JudgmentParseError as error:
            logger.error("Unparseable Stage 2 output for %s: %s", post.source_id, error)
            result.error = f"parse: {error}"
            return result  # not cached: a rerun may succeed
        if self.cache:
            self.cache.put(key, self.cache_entry(post, result))
        return result

    def call_with_fallback(self, prompt: str, images: List[bytes]) -> Tuple[ModelResponse, int, bool]:
        """Try the primary model, then the fallback. Returns (response, attempts, fallback_used)."""
        models = [self.model] + ([self.fallback_model] if self.fallback_model else [])
        attempts, errors = 0, []
        for index, model in enumerate(models):
            response, used, error = self.call_with_retries(model, prompt, images)
            attempts += used
            if response is not None:
                return response, attempts, index > 0
            errors.append(f"{model}: {error}")
            if index + 1 < len(models):
                logger.warning("Falling back from %s to %s: %s", model, models[index + 1], error)
        raise CallFailed("; ".join(errors), attempts)

    def call_with_retries(
        self, model: str, prompt: str, images: List[bytes]
    ) -> Tuple[Optional[ModelResponse], int, Optional[BackendError]]:
        """Call one model, retrying retryable errors with exponential backoff."""
        last_error = None
        for attempt in range(self.max_attempts):
            try:
                return self.backend.generate(model, prompt, images), attempt + 1, None
            except BackendError as error:
                last_error = error
                if not error.retryable or attempt + 1 == self.max_attempts:
                    return None, attempt + 1, error
                delay = self.backoff_s * 2**attempt
                logger.warning("%s returned %s; retrying in %.0fs", model, error.code, delay)
                self.sleep(delay)
        return None, self.max_attempts, last_error

    def result_from_cache(self, entry: dict) -> JudgeResult:
        """Rebuild a result from a cache entry (tokens and latency of the original call)."""
        return JudgeResult(
            judgment=entry["judgment"],
            provider=entry["provider"],
            model_requested=entry["model_requested"],
            model_used=entry["model_used"],
            prompt_version=entry["prompt_version"],
            cache_hit=True,
            fallback_used=entry["fallback_used"],
            attempts=0,
            llm_latency_s=entry["llm_latency_s"],
            input_tokens=entry["input_tokens"],
            output_tokens=entry["output_tokens"],
            thought_tokens=entry["thought_tokens"],
            raw_text=entry["raw_text"],
        )

    def cache_entry(self, post: Post, result: JudgeResult) -> dict:
        """What gets committed to cache/: the verdict plus provenance."""
        entry = result.to_dict()
        for transient in ("cache_hit", "attempts", "error"):
            entry.pop(transient)
        entry["source_id"] = post.source_id
        entry["created_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return entry

    def error_result(self, message: str, attempts: int) -> JudgeResult:
        """A failed judgment: no verdict, so the pipeline applies no label."""
        return JudgeResult(
            judgment=None,
            provider=self.provider,
            model_requested=self.model,
            model_used=None,
            prompt_version=PROMPT_VERSION,
            attempts=attempts,
            error=message,
        )
