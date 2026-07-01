from config import AI_THRESHOLD, HUMAN_THRESHOLD

DISAGREEMENT_THRESHOLD = 0.35
LLM_WEIGHT = 0.6
STYLOMETRY_WEIGHT = 0.4


def combine_scores(llm_score: float, stylometry_score: float) -> float:
    """Merge both signals into a single confidence score on [0.0, 1.0]."""
    base = LLM_WEIGHT * llm_score + STYLOMETRY_WEIGHT * stylometry_score
    disagreement = abs(llm_score - stylometry_score)

    if disagreement > DISAGREEMENT_THRESHOLD:
        confidence = 0.5 + (base - 0.5) * (1 - disagreement)
    else:
        confidence = base

    return _clamp(confidence)


def attribution_from_confidence(confidence: float) -> str:
    if confidence >= AI_THRESHOLD:
        return "ai"
    if confidence <= HUMAN_THRESHOLD:
        return "human"
    return "uncertain"


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))
