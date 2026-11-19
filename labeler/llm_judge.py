"""Stage 2: a vision LLM judges the three A2 criteria and returns strict JSON.

One `Judge` interface, one backend per provider (Gemini free tier by default,
local Ollama as the free/unlimited alternative). Results are cached on disk
(`labeler/cache.py`) so every post is judged at most once per model and prompt
version, and a cached run reproduces without an API key.

Free-tier safety: calls are paced under LLM_MAX_RPM and counted per day in
cache/usage.json. Failures never silently drop a post: 429/5xx are retried
with backoff (then a fallback model, if configured). A 429 that persists
raises QuotaExhausted so the caller can stop cleanly or switch provider;
any other failure gives a result with `error` set and no label.
"""

import json
import logging
import os
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Callable, List, Optional, Tuple

from labeler.cache import JudgmentCache, cache_key
from labeler.loader import MAX_IMAGES, Post, image_mime_type  # noqa: F401 (re-exported)
from labeler.usage import DEFAULT_MAX_RPM, DailyUsage, RateLimiter

logger = logging.getLogger(__name__)

# Bump on any prompt or schema change (and log it in results/ITERATION_LOG.md).
PROMPT_VERSION = "v1"

PROVIDER_GEMINI = "gemini"
PROVIDER_OLLAMA = "ollama"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"  # one model for all evaluated runs (plan §2)
DEFAULT_GEMINI_FALLBACK = None  # a second Gemini model would mix models within a run
DEFAULT_OLLAMA_MODEL = "qwen2.5vl:7b"
GEMINI_THINKING_LEVEL = "LOW"  # thinking models (e.g. 3.8 Flash) think by default; low keeps latency down

REQUEST_TIMEOUT_SECONDS = 60
TIMEOUT_STATUS_CODE = 504  # client-side timeouts are reported (and retried) like a gateway timeout
RETRYABLE_STATUS_CODES = {429, 500, 503, 504}
DAILY_QUOTA_MARKERS = ("perday", "per day", "daily")
MAX_ATTEMPTS_PER_MODEL = 5  # 503 'high demand' spells can last ~30s on the free tier (dev-v1 lost syn-pos-034 at 3)
BACKOFF_SECONDS = 2.0
RATE_LIMIT_BACKOFF_SECONDS = 15.0  # 429s back off longer: per-minute windows need time to clear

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


@dataclass
class CallStats:
    """Counts and timing for the provider calls behind one judgment."""

    attempts: int = 0
    attempt_latencies_s: List[float] = field(default_factory=list)  # pure API time of every attempt
    backoff_s: float = 0.0  # sleeps between retries
    pacing_wait_s: float = 0.0  # waits imposed by the RPM limiter

    @property
    def retry_overhead_s(self) -> float:
        """Time lost to failed attempts and backoff (excludes the successful call and pacing)."""
        failed = sum(self.attempt_latencies_s[:-1]) if self.attempt_latencies_s else 0.0
        return failed + self.backoff_s


class CallFailed(Exception):
    """Every model and attempt failed with a non-quota error."""

    def __init__(self, message: str, stats: CallStats):
        super().__init__(message)
        self.stats = stats


class QuotaExhausted(Exception):
    """The provider's quota is used up (a 429 that persisted after backoff, or a daily cap).

    Raised instead of returning "no label", so the caller can stop cleanly (the
    next run resumes from cache) or switch to another provider and say so.
    """

    def __init__(self, message: str, provider: str, model: str):
        super().__init__(message)
        self.provider = provider
        self.model = model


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
    """Stage 2 outcome for one post, with everything the eval needs to report.

    `model_used` is the model that actually answered; the cache is keyed by it.
    Timing fields describe the original call, so they are also known on cache hits:
    `call_latency_s` is the pure API time of the successful attempt, and retry
    overhead (failed attempts + backoff) and RPM pacing waits are kept separately.
    """

    judgment: Optional[dict]
    provider: str
    model_requested: str
    model_used: Optional[str]
    prompt_version: str
    cache_hit: bool = False
    fallback_used: bool = False
    attempts: int = 0  # provider calls made in *this* run (0 on a cache hit)
    call_latency_s: Optional[float] = None
    attempt_latencies_s: List[float] = field(default_factory=list)
    retry_overhead_s: float = 0.0
    pacing_wait_s: float = 0.0
    total_latency_s: Optional[float] = None  # call + retry overhead + pacing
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
# Judge: cache + pacing + retries + fallback around a backend
# ---------------------------------------------------------------------------

# Fields of a cached entry that describe the original call (restored on cache hits).
CACHED_RESULT_FIELDS = (
    "judgment", "provider", "model_requested", "model_used", "prompt_version", "fallback_used",
    "call_latency_s", "attempt_latencies_s", "retry_overhead_s", "pacing_wait_s", "total_latency_s",
    "input_tokens", "output_tokens", "thought_tokens", "raw_text",
)


class Judge:
    """Judge posts with one backend: cache first, then paced calls with retries and fallback."""

    def __init__(
        self,
        backend,
        model: str,
        fallback_model: Optional[str] = None,
        cache: Optional[JudgmentCache] = None,
        rate_limiter: Optional[RateLimiter] = None,
        usage: Optional[DailyUsage] = None,
        max_attempts: int = MAX_ATTEMPTS_PER_MODEL,
        backoff_s: float = BACKOFF_SECONDS,
        rate_limit_backoff_s: float = RATE_LIMIT_BACKOFF_SECONDS,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.perf_counter,
    ):
        self.backend = backend
        self.model = model
        self.fallback_model = fallback_model
        self.cache = cache
        self.rate_limiter = rate_limiter
        self.usage = usage
        self.max_attempts = max_attempts
        self.backoff_s = backoff_s
        self.rate_limit_backoff_s = rate_limit_backoff_s
        self.sleep = sleep
        self.clock = clock

    @property
    def provider(self) -> str:
        return self.backend.provider

    @property
    def models(self) -> List[str]:
        """Models in the order they are tried."""
        return [self.model] + ([self.fallback_model] if self.fallback_model else [])

    @classmethod
    def from_env(cls, provider: Optional[str] = None, cache: Optional[JudgmentCache] = None,
                 usage: Optional[DailyUsage] = None) -> "Judge":
        """Build a judge from .env: LLM_PROVIDER (or `provider`), LLM_MODEL, LLM_FALLBACK_MODEL, LLM_MAX_RPM."""
        provider = (provider or os.getenv("LLM_PROVIDER") or PROVIDER_GEMINI).strip().lower()
        cache = cache if cache is not None else JudgmentCache()
        usage = usage if usage is not None else DailyUsage()
        if provider == PROVIDER_OLLAMA:
            return cls(OllamaBackend(), os.getenv("OLLAMA_MODEL") or DEFAULT_OLLAMA_MODEL, cache=cache, usage=usage)
        if provider != PROVIDER_GEMINI:
            raise ValueError(f"Unknown LLM provider {provider!r} (use gemini or ollama)")
        max_rpm = float(os.getenv("LLM_MAX_RPM") or DEFAULT_MAX_RPM)
        return cls(
            GeminiBackend(os.getenv("GEMINI_API_KEY")),
            model=os.getenv("LLM_MODEL") or DEFAULT_GEMINI_MODEL,
            fallback_model=os.getenv("LLM_FALLBACK_MODEL") or DEFAULT_GEMINI_FALLBACK,
            cache=cache,
            rate_limiter=RateLimiter(max_rpm),
            usage=usage,
        )

    def judge(self, post: Post) -> JudgeResult:
        """Return a cached judgment, or call the model(s).

        Raises QuotaExhausted when the quota is used up; any other failure
        becomes a result with `error` set (and no label).
        """
        cached = self.lookup_cache(post)
        if cached is not None:
            return cached

        stats, start = CallStats(), self.clock()
        try:
            response, fallback_used = self.call_with_fallback(build_prompt(post), post.images[:MAX_IMAGES], stats)
        except CallFailed as failure:
            logger.error("Stage 2 failed for %s: %s", post.source_id, failure)
            return self.error_result(str(failure), stats, self.clock() - start)
        result = JudgeResult(
            judgment=None,
            provider=self.provider,
            model_requested=self.model,
            model_used=response.model,
            prompt_version=PROMPT_VERSION,
            fallback_used=fallback_used,
            attempts=stats.attempts,
            call_latency_s=round(stats.attempt_latencies_s[-1], 3),
            attempt_latencies_s=[round(seconds, 3) for seconds in stats.attempt_latencies_s],
            retry_overhead_s=round(stats.retry_overhead_s, 3),
            pacing_wait_s=round(stats.pacing_wait_s, 3),
            total_latency_s=round(self.clock() - start, 3),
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
            self.cache.put(cache_key(post, response.model, PROMPT_VERSION), self.cache_entry(post, result))
        return result

    def lookup_cache(self, post: Post) -> Optional[JudgeResult]:
        """A cached verdict from any of this judge's models (primary first), keyed by answering model."""
        if not self.cache:
            return None
        for model in self.models:
            entry = self.cache.get(cache_key(post, model, PROMPT_VERSION))
            if entry is not None:
                return JudgeResult(**{key: entry[key] for key in CACHED_RESULT_FIELDS}, cache_hit=True)
        return None

    def call_with_fallback(self, prompt: str, images: List[bytes], stats: CallStats) -> Tuple[ModelResponse, bool]:
        """Try each model in turn. Returns (response, fallback_used).

        Raises QuotaExhausted if every model ended on a 429, CallFailed otherwise.
        """
        errors = []
        for index, model in enumerate(self.models):
            response, error = self.call_with_retries(model, prompt, images, stats)
            if response is not None:
                return response, index > 0
            errors.append((model, error))
            if index + 1 < len(self.models):
                logger.warning("Falling back from %s to %s: %s", model, self.models[index + 1], error)
        summary = "; ".join(f"{model}: {error}" for model, error in errors)
        if all(error.code == 429 for _model, error in errors):
            raise QuotaExhausted(summary, self.provider, errors[-1][0])
        raise CallFailed(summary, stats)

    def call_with_retries(
        self, model: str, prompt: str, images: List[bytes], stats: CallStats
    ) -> Tuple[Optional[ModelResponse], Optional[BackendError]]:
        """Call one model (paced, counted), retrying retryable errors with exponential backoff."""
        for attempt in range(self.max_attempts):
            if self.rate_limiter:
                stats.pacing_wait_s += self.rate_limiter.wait()
            start = self.clock()
            try:
                response = self.backend.generate(model, prompt, images)
            except BackendError as error:
                self.count_attempt(model, stats, self.clock() - start)
                if not error.retryable or attempt + 1 == self.max_attempts:
                    return None, error
                base = self.rate_limit_backoff_s if error.code == 429 else self.backoff_s
                delay = base * 2**attempt
                logger.warning("%s returned %s; retrying in %.0fs", model, error.code, delay)
                self.sleep(delay)
                stats.backoff_s += delay
                continue
            self.count_attempt(model, stats, self.clock() - start)
            return response, None
        raise AssertionError("unreachable")  # pragma: no cover

    def count_attempt(self, model: str, stats: CallStats, seconds: float) -> None:
        """Record one API attempt: its pure latency, and the daily usage counter."""
        stats.attempts += 1
        stats.attempt_latencies_s.append(seconds)
        if self.usage:
            self.usage.record(self.provider, model)

    def cache_entry(self, post: Post, result: JudgeResult) -> dict:
        """What gets committed to cache/: the verdict, the answering model, and call timing."""
        entry = {key: getattr(result, key) for key in CACHED_RESULT_FIELDS}
        entry["first_source_id"] = post.source_id
        entry["created_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return entry

    def error_result(self, message: str, stats: CallStats, total_seconds: float) -> JudgeResult:
        """A failed judgment: no verdict, so the pipeline applies no label."""
        return JudgeResult(
            judgment=None,
            provider=self.provider,
            model_requested=self.model,
            model_used=None,
            prompt_version=PROMPT_VERSION,
            attempts=stats.attempts,
            attempt_latencies_s=[round(seconds, 3) for seconds in stats.attempt_latencies_s],
            retry_overhead_s=round(stats.retry_overhead_s, 3),
            pacing_wait_s=round(stats.pacing_wait_s, 3),
            total_latency_s=round(total_seconds, 3),
            error=message,
        )
