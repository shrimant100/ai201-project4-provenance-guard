from config import AI_THRESHOLD, HUMAN_THRESHOLD

LABEL_AI = (
    "This work shows strong patterns consistent with AI-generated text. "
    "If you wrote this yourself, you can request a human review."
)

LABEL_HUMAN = (
    "This work appears to be human-written based on our analysis. "
    "No further action is needed."
)

LABEL_UNCERTAIN = (
    "We couldn't confidently determine whether this work is human-written or "
    "AI-generated. This doesn't mean anything is wrong — our tools aren't perfect. "
    "You can request a human review if you'd like."
)


def label_for_confidence(confidence: float) -> str:
    if confidence >= AI_THRESHOLD:
        return LABEL_AI
    if confidence <= HUMAN_THRESHOLD:
        return LABEL_HUMAN
    return LABEL_UNCERTAIN
