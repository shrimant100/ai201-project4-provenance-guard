import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
LLM_MODEL = "llama-3.3-70b-versatile"
LOG_FILE = "logs/audit.jsonl"

MIN_TEXT_LEN = 10
MAX_TEXT_LEN = 10_000
MIN_APPEAL_REASON_LEN = 20

# Combined confidence thresholds (M4+)
AI_THRESHOLD = 0.80
HUMAN_THRESHOLD = 0.24

# Rate limits (M5) — documented in README.md
SUBMIT_RATE_LIMIT = "10 per minute;100 per day"
APPEAL_RATE_LIMIT = "5 per day"

APPEAL_CONFIRMATION = (
    "Your appeal has been received and is pending human review."
)
