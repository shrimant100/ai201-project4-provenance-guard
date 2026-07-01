"""Run from project root: python test_groq.py"""

from config import GROQ_API_KEY, LLM_MODEL
from signals.llm_signal import score_text

SAMPLE = (
    "The old lighthouse stood against the grey Atlantic morning, "
    "its beam cutting through salt fog while gulls argued on the rocks below."
)


def main() -> None:
    print(f"Model: {LLM_MODEL}")
    print(f"Key loaded: {bool(GROQ_API_KEY)} (len={len(GROQ_API_KEY or '')})")
    print("Calling Groq...")
    score = score_text(SAMPLE)
    print(f"llm_score={score}")


if __name__ == "__main__":
    main()
