import re
import statistics

_WORD_PATTERN = re.compile(r"[a-zA-Z']+")
_SENTENCE_SPLIT = re.compile(r"[.!?]+")


def _clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, value))


def _normalize(value: float, low: float, high: float, *, invert: bool = False) -> float:
    if high <= low:
        return 0.5
    scaled = _clamp((value - low) / (high - low))
    return 1.0 - scaled if invert else scaled


def _words(text: str) -> list[str]:
    return _WORD_PATTERN.findall(text.lower())


def _sentence_word_counts(text: str) -> list[int]:
    sentences = [s.strip() for s in _SENTENCE_SPLIT.split(text) if s.strip()]
    return [len(_words(s)) for s in sentences if _words(s)]


def score_text(text: str) -> float:
    """
    Return stylometry_score in [0.0, 1.0] — higher = more AI-like structural uniformity.
    """
    words = _words(text)
    if len(words) < 3:
        return 0.5

    counts = _sentence_word_counts(text)

    # 1. Sentence-length variance — uniform lengths suggest AI
    if len(counts) >= 2:
        variance = statistics.pvariance(counts)
    else:
        variance = 0.0
    variance_score = _normalize(variance, low=2.0, high=45.0, invert=True)

    # 2. Type-token ratio — very stable mid-range diversity suggests AI polish
    ttr = len(set(words)) / len(words)
    ttr_score = 1.0 - min(abs(ttr - 0.58) / 0.58, 1.0)

    # 3. Punctuation density — evenly punctuated prose reads more machine-regular
    punct_chars = sum(1 for ch in text if ch in ",.;:!?-—\"'()")
    punct_density = punct_chars / max(len(text), 1)
    punct_score = _normalize(punct_density, low=0.015, high=0.09)

    # 4. Average word length — slightly longer, uniform words lean formal/AI
    avg_word_len = sum(len(w) for w in words) / len(words)
    word_len_score = _normalize(avg_word_len, low=3.6, high=5.4)

    return (variance_score + ttr_score + punct_score + word_len_score) / 4.0
