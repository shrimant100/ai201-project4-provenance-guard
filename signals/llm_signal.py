import re

from groq import APIConnectionError, APITimeoutError, Groq, PermissionDeniedError, RateLimitError

from config import GROQ_API_KEY, LLM_MODEL

if not GROQ_API_KEY:
    raise RuntimeError("GROQ_API_KEY is not set — check .env in the project root")

_client = Groq(api_key=GROQ_API_KEY, timeout=10.0, max_retries=0)

_SYSTEM_PROMPT = """You are an expert at distinguishing human-written creative text from AI-generated text.

Assess how likely the submitted text was produced by an AI language model versus written by a human author.

Respond using exactly this format (no markdown, no extra text):
SCORE: [float between 0.0 and 1.0]
REASONING: [one sentence explaining your assessment]

Score semantics:
- 0.0 = very confident the text is human-written
- 1.0 = very confident the text is AI-generated
- 0.5 = genuinely uncertain

Look for human signals: idiosyncratic voice, personal specificity, uneven rhythm, colloquialisms.
Look for AI signals: uniform tone, generic transitions, balanced paragraph structure, filler phrases."""

_SCORE_PATTERN = re.compile(r"^SCORE:\s*([\d.]+)\s*$", re.IGNORECASE | re.MULTILINE)


def _parse_score(raw: str) -> float:
    match = _SCORE_PATTERN.search(raw)
    if not match:
        return 0.5
    try:
        score = float(match.group(1))
    except ValueError:
        return 0.5
    return max(0.0, min(1.0, score))


def score_text(text: str) -> float:
    """Return llm_score in [0.0, 1.0] — higher means more AI-like."""
    try:
        response = _client.chat.completions.create(
            model=LLM_MODEL,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": f"Analyze this text:\n\n{text}"},
            ],
            temperature=0.2,
            timeout=10.0,
        )
    except RateLimitError as exc:
        raise RuntimeError(
            "Groq rate limit exceeded — wait a minute and retry. "
            "Check console.groq.com/dashboard/logs for 429 entries."
        ) from exc
    except PermissionDeniedError as exc:
        raise RuntimeError(
            "Groq returned 403 (Cloudflare block / error 1010). "
            "Try a different network, disable VPN, or contact Groq support."
        ) from exc
    except (APIConnectionError, APITimeoutError) as exc:
        raise RuntimeError(
            "Could not reach Groq within 10s — network or Cloudflare may be blocking this client."
        ) from exc
    raw = response.choices[0].message.content or ""
    return _parse_score(raw)
