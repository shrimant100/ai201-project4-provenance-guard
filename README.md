# Provenance Guard

**AI201 Project 4** — A backend API that classifies creative text as human-written or AI-generated using two independent detection signals, returns a calibrated confidence score, shows a plain-language transparency label, accepts appeals, and logs every decision.

Use this README as the **canonical reference** for your portfolio demo walkthrough.

---

## Table of contents

1. [What it does](#1-what-it-does)
2. [Setup](#2-setup)
3. [Architecture](#3-architecture)
4. [Detection signals](#4-detection-signals)
5. [Confidence scoring](#5-confidence-scoring)
6. [Transparency labels](#6-transparency-labels)
7. [Demo walkthrough (step-by-step)](#7-demo-walkthrough-step-by-step)
8. [Appeals workflow](#8-appeals-workflow)
9. [Rate limiting](#9-rate-limiting)
10. [Audit log](#10-audit-log)
11. [Known limitations](#11-known-limitations)
12. [Spec reflection](#12-spec-reflection)
13. [AI usage during development](#13-ai-usage-during-development)
14. [Project structure](#14-project-structure)

---



## 1. What it does

When a creator submits text on a writing platform:

1. The system runs **two independent signals** (LLM judge + stylometric heuristics).
2. Signals combine into a **confidence score** on `[0.0, 1.0]` (0 = human, 1 = AI).
3. The score maps to an **attribution** (`human`, `ai`, `uncertain`) and a **transparency label** shown to the user.
4. Every decision is **logged** to `logs/audit.jsonl`.
5. Creators can **appeal** a classification; the status moves to `under_review`.

Design principle: **false AI accusations are worse than missed AI** — asymmetric thresholds and a wide uncertain band protect human creators.

---



## 2. Setup



### Step 1 — Clone and enter the project

```powershell
cd ai201-project4-provenance-guard
```



### Step 2 — Virtual environment and dependencies

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```



### Step 3 — Groq API key

Create `.env` in the project root:

```
GROQ_API_KEY=your_key_here
```

Get a key at [console.groq.com](https://console.groq.com). Verify connectivity:

```powershell
python diagnose_groq.py   # Test 2 (SDK) should print "SDK OK"
```



### Step 4 — Start the server

```powershell
python app.py
```

Server runs at `http://127.0.0.1:5000`.

> **Note:** There is no homepage. `GET /` returns 404. Use `/submit`, `/appeal`, and `/log`.

---



## 3. Architecture

### Submission flow

```
POST /submit  (text + optional creator_id)
      │
      ▼
┌─────────────┐
│ Rate limiter│──429──► reject
└──────┬──────┘
       │
       ├──────────────────┬──────────────────┐
       ▼                  ▼                  │
┌─────────────┐   ┌──────────────┐          │
│ Groq LLM    │   │ Stylometric  │          │
│ judge       │   │ heuristics   │          │
└──────┬──────┘   └──────┬───────┘          │
       │                 │                  │
       └────────┬────────┘                  │
                ▼                           │
       ┌─────────────────┐                  │
       │ Confidence      │                  │
       │ combiner        │                  │
       └────────┬────────┘                  │
                ▼                           │
       ┌─────────────────┐                  │
       │ Label selector  │                  │
       └────────┬────────┘                  │
                ▼                           │
       ┌─────────────────┐                  │
       │ Audit log       │  append JSONL    │
       │ (audit.jsonl)   │                  │
       └────────┬────────┘                  │
                ▼                           │
       JSON response                        │
       (content_id, attribution,            │
        confidence, label, status)          │
```

### Appeal flow

```
POST /appeal  (content_id + creator_reasoning)
      │
      ▼
┌─────────────┐
│ Rate limiter│──429──► reject
└──────┬──────┘
       ▼
┌─────────────┐
│ Validate    │──400──► reject (missing/short reasoning)
│ input       │
└──────┬──────┘
       ▼
┌─────────────────────────┐
│ Lookup original           │──404──► reject (unknown content_id)
│ classification in log   │──409──► reject (appeal already filed)
└──────┬──────────────────┘
       ▼
┌─────────────────────────┐
│ Append appeal record    │  status: under_review
│ to audit log            │  (original scores + reasoning preserved)
└──────┬──────────────────┘
       ▼
 JSON confirmation
 (no automatic re-classification — human review offline)
```




| Component              | File                    |
| ---------------------- | ----------------------- |
| Flask routes           | `app.py`                |
| Signal 1               | `signals/llm_signal.py` |
| Signal 2               | `signals/stylometry.py` |
| Combiner + attribution | `scoring.py`            |
| Transparency labels    | `labels.py`             |
| Audit log              | `audit.py`              |
| Constants              | `config.py`             |




### Why these two signals?


| Signal           | Captures                                                            | Misses                                  |
| ---------------- | ------------------------------------------------------------------- | --------------------------------------- |
| **LLM judge**    | Semantic/stylistic patterns — generic AI phrasing vs personal voice | Heavily edited AI; formal human writing |
| **Stylometrics** | Structural regularity — sentence variance, vocabulary spread        | Short text; experimental poetry         |


One semantic + one structural signal gives independent evidence. In production I'd add a third signal (e.g., metadata/provenance chain) and fine-tune stylometry bounds on a labeled corpus.

---



## 4. Detection signals



### Signal 1: LLM judge (Groq `llama-3.3-70b-versatile`)

- **Output:** `llm_score` ∈ `[0.0, 1.0]`
- **Prompt:** Asks the model to reply with `SCORE: 0.XX` + optional reasoning
- **Parses** via regex; fallback `0.5` if unparseable



### Signal 2: Stylometric heuristics (pure Python)

Four metrics, each normalized to `[0.0, 1.0]`, then averaged:

1. **Sentence-length variance** (inverted) — uniform lengths → AI-like
2. **Type-token ratio** — stable mid-range diversity → AI-like
3. **Punctuation density**
4. **Average word length**

- **Output:** `stylometry_score` ∈ `[0.0, 1.0]`

Run standalone verification:

```powershell
python test_m4.py
```

---



## 5. Confidence scoring



### Combination formula

```
base = 0.6 * llm_score + 0.4 * stylometry_score
disagreement = abs(llm_score - stylometry_score)

if disagreement > 0.35:
    confidence = 0.5 + (base - 0.5) * (1 - disagreement)
else:
    confidence = base
```



### Why this formula

The combiner has two jobs: **merge independent evidence** when signals agree, and **back off to uncertainty** when they don't.

**1. Weighted average (**`0.6` **LLM +** `0.4` **stylometry)**

The two signals measure different things. The LLM judge reads *meaning and tone* — generic phrasing, lack of personal voice, polished corporate language. Stylometrics read *structure* — sentence-length uniformity, vocabulary spread, punctuation patterns. Neither is ground truth on its own.

The LLM gets slightly more weight because semantic judgment is usually the stronger signal for "does this read like AI wrote it?" Stylometrics act as an independent sanity check: if the LLM says AI but the sentence structure is wildly irregular, that's worth noticing. The 60/40 split reflects "trust semantics a bit more, but don't ignore structure."

**2. Disagreement dampening (threshold** `0.35`**)**

When `|llm_score − stylometry_score| > 0.35`, at least one signal is probably wrong, or the text is genuinely ambiguous — e.g. formal human prose the LLM flags as polished, or AI text a human heavily edited so structure looks natural.

A plain average would still produce a mid-to-high score and might tip into an AI label. Instead, the dampening term shrinks the distance from `0.5`:

```
confidence = 0.5 + (base − 0.5) × (1 − disagreement)
```

- If `base = 0.74` but disagreement is `0.38`, confidence drops to ~`0.65` (uncertain), not a confident AI call.
- The `(1 − disagreement)` factor means **larger disagreement → stronger pull toward 0.5**. Independent evidence contradicting itself is treated as "we don't know," not as a vote for whichever signal scored higher.

**3. Fits the false-accusation design**

This pairs with the asymmetric thresholds below: AI requires `≥ 0.80`, human only `≤ 0.24`. Disagreement dampening keeps borderline cases in the uncertain band; a high-confidence AI label only appears when **both** signals agree strongly — which is when a confident accusation is most justified.

### Thresholds (not a binary flip at 0.5)


| Confidence  | Attribution | Label variant         |
| ----------- | ----------- | --------------------- |
| ≥ 0.80      | `ai`        | High-confidence AI    |
| 0.25 – 0.79 | `uncertain` | Uncertain             |
| ≤ 0.24      | `human`     | High-confidence human |




### Example 1 — High-confidence human

**Text:**

> My grandmother kept every ticket stub in a shoebox under her bed — train to Chicago, 1962, the one where she met Frank and spilled coffee on her blue dress. She told me that story every Sunday until I could recite it in her voice.


| llm_score | stylometry_score | confidence | attribution |
| --------- | ---------------- | ---------- | ----------- |
| 0.0       | 0.23             | **~0.09**  | `human`     |


```
base = 0.6 × 0.0 + 0.4 × 0.23 ≈ 0.09
disagreement = |0.0 − 0.23| = 0.23  (< 0.35, so no dampening)
confidence ≈ 0.09  →  still human (≤ 0.24)
```

**Label shown:** *"This work appears to be human-written based on our analysis. No further action is needed."*

### Example 2 — Uncertain (signals disagree)

**Text:**

> In today's rapidly evolving digital landscape, it is important to note that effective communication serves as a cornerstone of meaningful connection. Furthermore, leveraging best practices can help individuals navigate complex challenges with clarity and purpose.


| llm_score | stylometry_score | confidence | attribution |
| --------- | ---------------- | ---------- | ----------- |
| 0.90      | 0.52             | **0.66**   | `uncertain` |


**Label shown:** *"We couldn't confidently determine whether this work is human-written or AI-generated…"*

The LLM reads this as strongly AI-like (`0.90`), but stylometrics only score `0.52`. Disagreement dampening pulls confidence to `0.66` — **uncertain**, not a false AI accusation. This is the M4 combiner working as designed (same text scored `0.90` / `ai` under M3's LLM-only placeholder).

### Example 3 — High-confidence AI (signals agree)

**Text:**

> Remote work improves employee flexibility and work-life balance for many professionals. Remote work reduces daily commuting time and associated transportation costs significantly. Remote work expands access to talent pools beyond traditional geographic boundaries. Remote work requires intentional communication practices to maintain team cohesion over time.


| llm_score | stylometry_score | confidence | attribution |
| --------- | ---------------- | ---------- | ----------- |
| 0.90      | 0.66             | **~0.81**  | `ai`        |


```
base = 0.6 × 0.90 + 0.4 × 0.66 ≈ 0.80
disagreement = |0.90 − 0.66| = 0.24  (< 0.35, so no dampening)
confidence ≈ 0.81  →  ai (≥ 0.80)
```

**Label shown:** *"This work shows strong patterns consistent with AI-generated text. If you wrote this yourself, you can request a human review."*

Both signals agree: the LLM flags generic, polished prose; stylometrics see parallel sentence structure (similar length and rhythm across all four sentences). With agreement and a high combined score, the system can confidently assign the AI label — unlike Example 2, where the LLM alone would have over-accused.

Compare: `python test_m4.py` shows clearly AI at `0.77` (uncertain — stylometry only `0.57`), clearly human at `0.24`, and two borderline cases at `0.72–0.73`.

---

## 6. Transparency labels

Exact text returned in the `"label"` field of `POST /submit`:

### High-confidence AI (confidence ≥ 0.80)

```
This work shows strong patterns consistent with AI-generated text. If you wrote this yourself, you can request a human review.
```



### High-confidence human (confidence ≤ 0.24)

```
This work appears to be human-written based on our analysis. No further action is needed.
```



### Uncertain (0.25 – 0.79)

```
We couldn't confidently determine whether this work is human-written or AI-generated. This doesn't mean anything is wrong — our tools aren't perfect. You can request a human review if you'd like.
```

Labels are non-accusatory; even the AI variant offers an appeal path.

---

## 7. Demo walkthrough (step-by-step)

Follow this script during your portfolio recording (~5–8 minutes).

### Step 1 — Intro (30 sec)

> "Provenance Guard is a content attribution API for creative writing platforms. It uses two independent signals, returns a confidence score instead of a binary label, shows transparency text to creators, and logs every decision."

### Step 2 — Start the server

```powershell
python app.py
```

Show terminal: *Running on http://127.0.0.1:5000*.

### Step 3 — Submit human-like text

Use `submit.json` (lighthouse paragraph) or `submit3.json` (grandmother story):

```powershell
curl.exe -s -X POST http://127.0.0.1:5000/submit -H "Content-Type: application/json" --data-binary "@submit3.json"
```

**Point out:** low `confidence`, `attribution: human`, human label text, `content_id` for appeals.

### Step 4 — Submit uncertain and high-confidence AI text

Uncertain (Example 2 — `submit2.json`):

```powershell
curl.exe -s -X POST http://127.0.0.1:5000/submit -H "Content-Type: application/json" --data-binary "@submit2.json"
```

**Point out:** LLM high but combined score in uncertain band — safer than a false AI accusation.

High-confidence AI (Example 3 — paste inline or use a JSON file with the parallel "Remote work…" text from §5):

```powershell
curl.exe -s -X POST http://127.0.0.1:5000/submit -H "Content-Type: application/json" -d "{\"text\": \"Remote work improves employee flexibility and work-life balance for many professionals. Remote work reduces daily commuting time and associated transportation costs significantly. Remote work expands access to talent pools beyond traditional geographic boundaries. Remote work requires intentional communication practices to maintain team cohesion over time.\", \"creator_id\": \"demo-ai\"}"
```

**Point out:** both signals agree → `confidence ≥ 0.80`, `attribution: ai`.

### Step 5 — Show the audit log

```powershell
curl.exe -s http://127.0.0.1:5000/log
```

Or open **`http://127.0.0.1:5000/log`** in the browser.

**Point out:** `llm_score`, `stylometry_score`, `confidence`, `label_text`, `content_preview` on each classification entry.

### Step 6 — Submit an appeal

Copy a `content_id` from Step 3 or 4 into `appeal.json`, then:

```powershell
curl.exe -s -X POST http://127.0.0.1:5000/appeal -H "Content-Type: application/json" --data-binary "@appeal.json"
```

**Point out:** `status: under_review`, confirmation message.

Refresh `/log` — show new `"event_type": "appeal"` entry with `creator_reasoning`.

### Step 7 — Rate limiting (optional, 30 sec)

```powershell
1..12 | ForEach-Object {
  curl.exe -s -o NUL -w "%{http_code}`n" -X POST http://127.0.0.1:5000/submit `
    -H "Content-Type: application/json" `
    -d "{\"text\": \"Rate limit test submission number $_ for testing only.\", \"creator_id\": \"ratelimit-test\"}"
}
```

Expect ~10× `200`, then `429`.

### Step 8 — Wrap up (30 sec)

> "Every decision is auditable, creators can appeal, and the system defaults to uncertainty rather than falsely accusing human writers."

---

## 8. Appeals workflow


| Step       | Behavior                                                                  |
| ---------- | ------------------------------------------------------------------------- |
| Input      | `content_id` + `creator_reasoning` (min 20 chars; `reason` also accepted) |
| Lookup     | Original classification from audit log                                    |
| Duplicate  | Returns `409` if appeal already filed                                     |
| Missing ID | Returns `404`                                                             |
| Log        | Appends appeal record with original scores + reasoning                    |
| Status     | `under_review` — no auto re-classification                                |


**Example request** (`appeal.json`):

```json
{
  "content_id": "8dfcb8c5-c861-4029-9ad3-cf474a065df7",
  "creator_reasoning": "I wrote this myself from personal experience."
}
```

---



## 9. Rate limiting


| Endpoint       | Limit                         | Reasoning                                                                   |
| -------------- | ----------------------------- | --------------------------------------------------------------------------- |
| `POST /submit` | **10/minute; 100/day** per IP | A writer might submit ~5–10 drafts per session; cap prevents Groq API abuse |
| `POST /appeal` | **5/day** per IP              | Appeals need human review; prevents queue flooding                          |


Implemented with **Flask-Limiter** (`storage_uri="memory://"`).

---



## 10. Audit log

**Path:** `logs/audit.jsonl` — append-only, one JSON object per line.

**Classification entry fields:** `timestamp`, `event_type`, `content_id`, `creator_id`, `attribution`, `confidence`, `llm_score`, `stylometry_score`, `label_text`, `status`, `appeal_filed`, `content_preview`

**Appeal entry fields:** `content_id`, `original_attribution`, `original_confidence`, `original_llm_score`, `original_stylometry_score`, `creator_reasoning`, `status`

### Sample entries (from live testing)

```json
{"timestamp": "2026-06-30T02:24:21.961314Z", "event_type": "classification", "content_id": "1d8fa301-deed-41be-9bd9-97b0c98919b1", "creator_id": "test-user-3", "attribution": "human", "confidence": 0.0, "llm_score": 0.0, "status": "classified", "content_preview": "My grandmother kept every ticket stub in a shoebox..."}
{"timestamp": "2026-07-01T14:15:43.197279Z", "event_type": "classification", "content_id": "8dfcb8c5-c861-4029-9ad3-cf474a065df7", "attribution": "uncertain", "confidence": 0.655, "llm_score": 0.9, "stylometry_score": 0.523, "label_text": "We couldn't confidently determine whether this work is human-written or AI-generated...", "status": "classified", "appeal_filed": false}
{"timestamp": "2026-07-01T14:17:22.453220Z", "event_type": "appeal", "content_id": "8dfcb8c5-c861-4029-9ad3-cf474a065df7", "original_attribution": "uncertain", "original_confidence": 0.655, "original_llm_score": 0.9, "original_stylometry_score": 0.523, "creator_reasoning": "I wrote this myself from personal experience.", "status": "under_review"}
```

---



## 11. Known limitations

**Formal human writing misclassified as AI-like by the LLM signal.**

Academic or policy prose (complex syntax, neutral tone, no personal anecdotes) can score high on `llm_score` even when human-written — because the LLM signal looks for *semantic* patterns of AI polish, not authorship ground truth. Stylometrics partially counterbalance this (Example 2: LLM `0.90` + stylometry `0.52` → uncertain, not AI), but a text where *both* signals see uniformity (e.g., a human sonnet in strict meter) could still land mid-high.

**Mitigation in this system:** wide uncertain band + appeals path. **Production fix:** labeled fine-tuning set, human-in-the-loop review queue for scores in `[0.25, 0.79]`.

---



## 12. Spec reflection

**How the spec helped:** Writing `planning.md` before code — especially the combination rule, asymmetric thresholds, and three verbatim labels — made implementation straightforward. The M3→M5 milestone breakdown meant each Flask route was built incrementally and testable.

**Where implementation diverged:** M3 used `llm_score` directly as placeholder confidence; after M4 the same AI-like text dropped from `0.90`/`ai` to `0.66`/`uncertain`. That divergence was intentional — the spec's disagreement dampening produced safer behavior than the single-signal prototype. Rate limits were set to `10/min; 100/day` (M5 guide) rather than the `20/hr` initially drafted in planning.

---



## 13. AI usage during development



### Instance 1 — M3 Flask + Groq signal scaffolding

- **Directed:** "Implement M3: Flask `POST /submit`, Groq LLM judge, audit log, `GET /log` per planning.md."
- **Produced:** `app.py`, `signals/llm_signal.py`, `audit.py`, `config.py` skeleton with placeholder confidence.
- **Revised:** Added explicit `.env` path loading, 10s Groq timeout with `max_retries=0`, `diagnose_groq.py` for connectivity debugging, and PowerShell-friendly JSON file testing after inline `curl -d` failed.



### Instance 2 — M4 stylometry + confidence combiner

- **Directed:** "Implement M4: second signal, combine scores per planning.md combination rule."
- **Produced:** `signals/stylometry.py`, updated `scoring.py`, wired both signals into `app.py`, `test_m4.py` with four benchmark texts.
- **Revised:** Tuned stylometry normalization bounds after first run showed formal human text scoring `llm=0.80` but combining to `0.73`/uncertain — kept as-is because it matched the false-positive protection design; documented as intentional in planning.md.

---



## 14. Project structure

```
ai201-project4-provenance-guard/
├── app.py                 ← Flask routes + rate limiter
├── config.py              ← API key, thresholds, limits
├── labels.py              ← transparency label text
├── scoring.py             ← combine_scores + attribution
├── audit.py               ← JSONL log read/write/lookup
├── signals/
│   ├── llm_signal.py      ← Signal 1 (Groq)
│   └── stylometry.py      ← Signal 2 (heuristics)
├── logs/audit.jsonl       ← audit trail
├── planning.md            ← design spec (written before code)
├── test_groq.py           ← Groq connectivity test
├── test_m4.py             ← four-sample scoring test
├── diagnose_groq.py       ← urllib vs SDK diagnostic
├── submit.json            ← demo: human-like text
├── submit2.json           ← demo: AI-like text
├── submit3.json           ← demo: personal human story
├── appeal.json            ← demo: appeal template
└── requirements.txt
```

---



## Quick reference — API


| Route     | Method | Body                                                  |
| --------- | ------ | ----------------------------------------------------- |
| `/submit` | POST   | `{ "text": "...", "creator_id": "optional" }`         |
| `/appeal` | POST   | `{ "content_id": "...", "creator_reasoning": "..." }` |
| `/log`    | GET    | —                                                     |


**Response (**`/submit`**):** `{ content_id, attribution, confidence, label, status }`

**Response (**`/appeal`**):** `{ content_id, status, message }`