"""M4 verification — run: python test_m4.py"""

from scoring import attribution_from_confidence, combine_scores
from signals.llm_signal import score_text as llm_score_text
from signals.stylometry import score_text as stylometry_score_text

SAMPLES = {
    "clearly_ai": (
        "The integration of artificial intelligence into contemporary workflows represents "
        "a transformative paradigm shift. Furthermore, organizations must leverage synergistic "
        "approaches to optimize outcomes while navigating an increasingly complex digital ecosystem."
    ),
    "clearly_human": (
        "ok so i finally tried that new ramen place on 4th street last night and honestly?? "
        "the broth was insane like stupid good. my friend got the spicy miso and i got tonkotsu "
        "and we just sat there slurping for like twenty minutes"
    ),
    "formal_human": (
        "The Federal Reserve's dual mandate requires balancing price stability against maximum "
        "employment, yet the transmission mechanism through which monetary policy affects asset "
        "prices remains contested among economists who disagree sharply about the role of "
        "expectations and the slope of the Phillips curve in the post-2008 environment."
    ),
    "edited_ai": (
        "Remote work offers flexibility and eliminates commutes, which many employees value. "
        "However, it can reduce spontaneous collaboration and weaken team cohesion over time. "
        "Organizations should weigh these tradeoffs carefully when designing hybrid policies."
    ),
}


def evaluate(label: str, text: str) -> dict:
    llm = llm_score_text(text)
    stylo = stylometry_score_text(text)
    confidence = combine_scores(llm, stylo)
    attribution = attribution_from_confidence(confidence)
    return {
        "label": label,
        "llm_score": round(llm, 4),
        "stylometry_score": round(stylo, 4),
        "confidence": round(confidence, 4),
        "attribution": attribution,
    }


def main() -> None:
    print(f"{'case':<16} {'llm':>6} {'stylo':>6} {'conf':>6}  attribution")
    print("-" * 52)
    for name, text in SAMPLES.items():
        row = evaluate(name, text)
        print(
            f"{row['label']:<16} {row['llm_score']:>6.2f} "
            f"{row['stylometry_score']:>6.2f} {row['confidence']:>6.2f}  {row['attribution']}"
        )


if __name__ == "__main__":
    main()
