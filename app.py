import uuid

from flask import Flask, jsonify, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

from audit import (
    append_entry,
    find_classification,
    get_recent_log,
    has_appeal,
    utc_now_iso,
)
from config import (
    APPEAL_CONFIRMATION,
    APPEAL_RATE_LIMIT,
    MAX_TEXT_LEN,
    MIN_APPEAL_REASON_LEN,
    MIN_TEXT_LEN,
    SUBMIT_RATE_LIMIT,
)
from labels import label_for_confidence
from scoring import attribution_from_confidence, combine_scores
from signals.llm_signal import score_text as llm_score_text
from signals.stylometry import score_text as stylometry_score_text

app = Flask(__name__)

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri="memory://",
)


def _validate_text(data: dict) -> tuple[str | None, tuple | None]:
    if not data or "text" not in data:
        return None, (jsonify({"error": "Missing required field: text"}), 400)
    text = data.get("text", "")
    if not isinstance(text, str) or not text.strip():
        return None, (jsonify({"error": "text must be a non-empty string"}), 400)
    text = text.strip()
    if len(text) < MIN_TEXT_LEN:
        return None, (
            jsonify({"error": f"text must be at least {MIN_TEXT_LEN} characters"}),
            400,
        )
    if len(text) > MAX_TEXT_LEN:
        return None, (
            jsonify({"error": f"text must be at most {MAX_TEXT_LEN} characters"}),
            400,
        )
    return text, None


@app.post("/submit")
@limiter.limit(SUBMIT_RATE_LIMIT)
def submit():
    data = request.get_json(silent=True) or {}
    text, error = _validate_text(data)
    if error:
        return error

    creator_id = data.get("creator_id") or "anonymous"
    if not isinstance(creator_id, str):
        creator_id = "anonymous"

    content_id = str(uuid.uuid4())

    try:
        llm_score = llm_score_text(text)
    except Exception:
        return jsonify({"error": "Classification service unavailable"}), 500

    stylometry_score = stylometry_score_text(text)
    confidence = combine_scores(llm_score, stylometry_score)
    attribution = attribution_from_confidence(confidence)
    label = label_for_confidence(confidence)

    append_entry(
        {
            "timestamp": utc_now_iso(),
            "event_type": "classification",
            "content_id": content_id,
            "creator_id": creator_id,
            "attribution": attribution,
            "confidence": confidence,
            "llm_score": llm_score,
            "stylometry_score": stylometry_score,
            "label_text": label,
            "status": "classified",
            "appeal_filed": False,
            "content_preview": text[:300],
        }
    )

    return jsonify(
        {
            "content_id": content_id,
            "attribution": attribution,
            "confidence": round(confidence, 4),
            "label": label,
            "status": "classified",
        }
    )


@app.post("/appeal")
@limiter.limit(APPEAL_RATE_LIMIT)
def appeal():
    data = request.get_json(silent=True) or {}
    content_id = data.get("content_id")
    creator_reasoning = data.get("creator_reasoning") or data.get("reason")

    if not content_id or not isinstance(content_id, str):
        return jsonify({"error": "Missing required field: content_id"}), 400
    if not creator_reasoning or not isinstance(creator_reasoning, str):
        return jsonify({"error": "Missing required field: creator_reasoning"}), 400
    creator_reasoning = creator_reasoning.strip()
    if len(creator_reasoning) < MIN_APPEAL_REASON_LEN:
        return jsonify(
            {
                "error": (
                    f"creator_reasoning must be at least "
                    f"{MIN_APPEAL_REASON_LEN} characters"
                )
            }
        ), 400

    original = find_classification(content_id)
    if original is None:
        return jsonify({"error": "content_id not found"}), 404
    if has_appeal(content_id):
        return jsonify({"error": "Appeal already submitted for this content_id"}), 409

    append_entry(
        {
            "timestamp": utc_now_iso(),
            "event_type": "appeal",
            "content_id": content_id,
            "original_attribution": original.get("attribution"),
            "original_confidence": original.get("confidence"),
            "original_llm_score": original.get("llm_score"),
            "original_stylometry_score": original.get("stylometry_score"),
            "creator_reasoning": creator_reasoning,
            "status": "under_review",
        }
    )

    return jsonify(
        {
            "content_id": content_id,
            "status": "under_review",
            "message": APPEAL_CONFIRMATION,
        }
    )


@app.get("/log")
def log():
    return jsonify({"entries": get_recent_log()})


if __name__ == "__main__":
    app.run(debug=True, port=5000)
