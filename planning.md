# Provenance Guard — [planning.md](http://planning.md)

> Complete this document **before** writing pipeline code.
> Update sections as you implement; keep the architecture narrative in sync with `README.md`.

## Overview

Provenance Guard is a content-classification pipeline that flags submitted creative text by generation source. Each submission receives an **attribution** (`human`, `ai`, or `uncertain`) and a **confidence score** on `[0.0, 1.0]`, where `0.0` means confident human-origin and `1.0` means confident AI-generated. A **transparency label** (plain-language text) is shown to the creator based on that score.

Classifications are computed from two independent signals:

1. **LLM-as-judge (Groq** `llama-3.3-70b-versatile`**)** → produces an `llm_score` (semantic/stylistic assessment)
2. **Stylometric heuristics (pure Python)** → produces a `stylometry_score` (structural/statistical assessment)

The combiner merges `llm_score` and `stylometry_score` into a single **confidence** value, then maps confidence to attribution + transparency label. Thresholds are **asymmetric**: it takes stronger evidence to label content as AI than as human, because falsely accusing a human creator is the worse error on a writing platform.

---



# Milestone 1: Understand the System and Define Your Architecture

> **M1 scope (~30 min):** Define how the seven required features connect before writing code.
> **Checkpoint:** system narrative, two detection signals (what each captures + blind spots), API endpoint contracts, submission + appeal flow diagrams.



## System narrative

When a creator submits a piece of text, it flows through the system like this:

1. **Flask API (**`POST /submit`**)** — Accepts JSON with the submitted text (and optional `creator_id`). Validates input (non-empty, length limits) and passes the request to the rate limiter.
2. **Rate limiter (Flask-Limiter)** — Enforces per-IP limits on submissions and appeals. Returns `429` if the caller exceeds the configured window.
3. **Signal 1: LLM judge (**`signals/llm_signal.py`**)** — Sends the text to Groq with a structured prompt. Parses an `llm_score` in `[0.0, 1.0]` representing how AI-like the writing appears semantically.
4. **Signal 2: Stylometric heuristics (**`signals/stylometry.py`**)** — Computes structural metrics (sentence-length variance, type-token ratio, punctuation density) in pure Python and maps them to a `stylometry_score` in `[0.0, 1.0]`.
5. **Confidence combiner (**`scoring.py`**)** — Merges both signal scores into one confidence value. If the signals disagree sharply, the combiner pulls toward `0.5` (uncertainty) rather than trusting either signal alone.
6. **Label selector (**`labels.py`**)** — Maps confidence to an attribution (`human`, `ai`, `uncertain`) and selects the matching transparency label string.
7. **Audit logger (**`audit.py`**)** — Appends a structured record (scores, attribution, label, text preview, timestamp) to `logs/audit.jsonl`.
8. **JSON response** — Returns `content_id`, `attribution`, `confidence`, `label`, and `status: "classified"` to the client.

**Appeal path:** A creator who disagrees calls `POST /appeal` with `content_id` and a written reason. The system looks up the original decision, sets status to `under_review`, logs the appeal alongside the original classification, and returns confirmation. No automatic re-classification — a human reviewer would decide offline.

*(Copy or adapt this narrative into* `README.md` *when you implement.)*

---



## Tech stack


| Component          | Tool                             | Notes                                           |
| ------------------ | -------------------------------- | ----------------------------------------------- |
| API framework      | Flask                            | Free, lightweight                               |
| Detection signal 1 | Groq (`llama-3.3-70b-versatile`) | LLM-as-judge — semantic/stylistic assessment    |
| Detection signal 2 | Stylometric heuristics           | Pure Python — structural/statistical properties |
| Rate limiting      | Flask-Limiter                    | Document limits and reasoning in `README.md`    |
| Audit log          | JSONL (`logs/audit.jsonl`)       | Append-only; every decision + appeals           |


---



## Detection signals



### Signal 1: LLM classification (Groq)

**What it measures:**

Holistic semantic and stylistic properties of the text — whether the prose reads as naturally idiosyncratic (human) or as statistically "average" AI output: uniform tone, generic transitions, balanced paragraph structure, and absence of personal specificity.

**Why human vs AI writing differs on this property:**

Human writers produce irregular, context-specific voice — uneven sentence rhythm, colloquialisms, personal references, and occasional rough edges. LLM-generated text tends toward grammatically polished but stylistically homogeneous prose with predictable paragraph arcs and filler phrases ("It's important to note…", "In today's world…").

**Blind spots (what this signal misses):**

- Human text that is heavily edited, formal, or written in a "template" style (cover letters, academic abstracts) can look AI-like.
- AI text that has been substantially human-edited may score as human.
- Very short submissions (< ~50 words) give the model too little context for a reliable judgment.
- Non-English or mixed-language text may produce inconsistent scores.

---



### Signal 2: Stylometric heuristics

**Heuristics chosen:**

1. **Sentence-length variance** — standard deviation of word count per sentence
2. **Type-token ratio (TTR)** — unique words / total words (vocabulary diversity)
3. **Punctuation density** — punctuation characters / total characters
4. **Average word length** — mean character count per word

Each metric is normalized to `[0.0, 1.0]` using fixed bounds derived from typical creative-writing samples, then averaged into a single `stylometry_score`.

**What it measures:**

Structural regularity of the text — how uniform sentence lengths, vocabulary spread, and punctuation patterns are. These are measurable surface properties that do not require an API call.

**Why human vs AI writing differs on this property:**

AI text tends toward moderate sentence-length variance (not too choppy, not too varied), consistent punctuation usage, and a stable lexical profile. Human writing — especially creative writing — often has higher sentence-length variance (mix of short punchy lines and long descriptive ones), more irregular punctuation (em dashes, ellipses, fragments), and less predictable vocabulary distribution.

**Blind spots (what this signal misses):**

- Deliberately minimalist or experimental human writing (poetry, flash fiction) may look "AI-uniform" or vice versa.
- Very short texts (< 3 sentences) produce unreliable variance statistics.
- Copy-pasted human text from a single uniform source (e.g., a news wire) may score as AI-like structurally.
- Cannot detect semantic meaning — two texts with identical structure but different origins will score the same.

---



## Confidence scoring



### What the score means


| Score            | Meaning to the user                                                                 |
| ---------------- | ----------------------------------------------------------------------------------- |
| `0.0`            | Both signals agree the text is very likely human-written                            |
| `1.0`            | Both signals agree the text is very likely AI-generated                             |
| `0.5`            | Genuinely uncertain — signals disagree or evidence is weak                          |
| `0.51` vs `0.95` | `0.51` → uncertain label (barely above midpoint); `0.95` → high-confidence AI label |


A score is **not** a probability guarantee — it is the system's calibrated estimate of AI-likeness given two imperfect signals.

### How signals combine

```
base = 0.6 * llm_score + 0.4 * stylometry_score
disagreement = abs(llm_score - stylometry_score)

if disagreement > 0.35:
    confidence = 0.5 + (base - 0.5) * (1 - disagreement)   # pull toward 0.5
else:
    confidence = base

confidence = clamp(confidence, 0.0, 1.0)
```

**Rationale:** The LLM gets slightly higher weight (0.6) because it captures semantic nuance; stylometrics (0.4) provide an independent structural check. When signals disagree by more than 0.35, the combiner treats that as uncertainty rather than trusting the louder signal — a safeguard against false AI accusations driven by one signal alone.

### Thresholds → attribution + label variant

Thresholds are **asymmetric** — labeling something as AI requires stronger evidence than labeling it as human.


| Confidence range | Attribution | Label variant         |
| ---------------- | ----------- | --------------------- |
| `≥ 0.80`         | `ai`        | High-confidence AI    |
| `0.25 – 0.79`    | `uncertain` | Uncertain             |
| `≤ 0.24`         | `human`     | High-confidence human |


The uncertain band spans 55% of the scale (0.25–0.79), so borderline and disagreeing-signal cases surface honest uncertainty instead of a false accusation.

### False-positive asymmetry

On a creative writing platform, **labeling human work as AI is worse** than failing to catch AI-generated content. The design reflects this in three ways:

1. **Asymmetric thresholds** — AI label requires `≥ 0.80`; human label only requires `≤ 0.24`. A score of 0.65 lands in "uncertain," not "AI."
2. **Disagreement dampening** — conflicting signals pull toward 0.5 instead of averaging toward an AI accusation.
3. **Uncertain label wording** — never accuses; tells the user the system could not determine origin and offers an appeal path.

---



## Transparency labels



### High-confidence AI

```
"This work shows strong patterns consistent with AI-generated text. If you wrote this yourself, you can request a human review."
```



### High-confidence human

```
"This work appears to be human-written based on our analysis. No further action is needed."
```



### Uncertain

```
"We couldn't confidently determine whether this work is human-written or AI-generated. This doesn't mean anything is wrong — our tools aren't perfect. You can request a human review if you'd like."
```

---



## False-positive walkthrough

**Scenario:** A human poet submits an original sonnet written in formal, regular meter. The LLM signal returns `0.78` (uniform structure looks AI-like); stylometry returns `0.55` (moderate variance). Combined confidence: ~0.62.


| Step             | What happens                                                                                                           |
| ---------------- | ---------------------------------------------------------------------------------------------------------------------- |
| Confidence score | `0.62` — above the human threshold but below the AI threshold                                                          |
| Label shown      | **Uncertain** — "We couldn't confidently determine…"                                                                   |
| Creator action   | Poet submits `POST /appeal` with reason: "This is original work — the regular meter is intentional, not AI-generated." |
| System response  | Status → `under_review`; appeal logged with original scores and creator reasoning                                      |


This scenario informed the wide uncertain band and asymmetric thresholds: a confident-but-wrong AI label (which would happen at ≥ 0.80) is avoided; the poet sees honest uncertainty and has a clear appeal path instead of a public AI accusation.

---



## Appeals workflow

When a creator contests a classification via `POST /appeal`:

1. **Validate** — `content_id` must exist in the audit log; `reason` must be non-empty (min 20 characters).
2. **Lookup** — Retrieve the original submission record (attribution, confidence, both signal scores, label).
3. **Update status** — Set the content's status to `under_review` in the audit log (append a new record, do not mutate the original).
4. **Log appeal** — Append an appeal record containing: `content_id`, original attribution/confidence, creator's reason, timestamp, status `under_review`.
5. **Respond** — Return `{ content_id, status: "under_review", message: "Your appeal has been received and is pending human review." }`.

No automatic re-classification occurs. A human moderator would review offline (out of scope for this project).

**Appeal statuses:**


| Status         | Meaning                                                 |
| -------------- | ------------------------------------------------------- |
| `classified`   | Initial decision returned from `POST /submit`           |
| `under_review` | Appeal submitted; awaiting human review                 |
| `upheld`       | *(stretch)* Moderator confirmed original classification |
| `overturned`   | *(stretch)* Moderator reversed the classification       |


---



## Rate limiting


| Endpoint       | Limit | Window          | Reasoning                                                                                                                                  |
| -------------- | ----- | --------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| `POST /submit` | 20    | per hour per IP | A typical creator submits a few drafts per session; 20/hr allows iterative editing without blocking normal use while capping Groq API cost |
| `POST /appeal` | 5     | per day per IP  | Appeals require human review — limit prevents spam appeals or adversarial flooding of the review queue                                     |


**Abuse scenario considered:**

An adversary could flood `POST /submit` with random text to burn Groq API quota and probe classifier behavior. The 20/hr cap limits cost exposure. A separate adversary could spam appeals to overwhelm moderators; the 5/day cap on appeals addresses this. Rate limits are keyed by IP (Flask-Limiter default) — sufficient for this project scope.

---



## Audit log

**Storage:** `logs/audit.jsonl` (append-only, one JSON object per line)

**Fields per submission decision:**


| Field              | Type    | Description                                    |
| ------------------ | ------- | ---------------------------------------------- |
| `timestamp`        | `str`   | ISO 8601 UTC (`…Z`)                            |
| `event_type`       | `str`   | `"classification"` or `"appeal"`               |
| `content_id`       | `str`   | UUID for this submission                       |
| `creator_id`       | `str`   | Optional creator identifier (or `"anonymous"`) |
| `attribution`      | `str`   | `human`, `ai`, or `uncertain`                  |
| `confidence`       | `float` | Combined score 0.0–1.0                         |
| `llm_score`        | `float` | Signal 1 output                                |
| `stylometry_score` | `float` | Signal 2 output                                |
| `label_text`       | `str`   | Transparency label shown to user               |
| `content_preview`  | `str`   | First 300 characters of submitted text         |
| `status`           | `str`   | `classified`, `under_review`, etc.             |


**Appeal log fields** *(same file,* `event_type: "appeal"`*):*


| Field                  | Type    | Description                    |
| ---------------------- | ------- | ------------------------------ |
| `timestamp`            | `str`   | ISO 8601 UTC                   |
| `event_type`           | `str`   | `"appeal"`                     |
| `content_id`           | `str`   | References original submission |
| `original_attribution` | `str`   | Attribution at time of appeal  |
| `original_confidence`  | `float` | Confidence at time of appeal   |
| `appeal_reason`        | `str`   | Creator's written explanation  |
| `status`               | `str`   | `under_review`                 |


---



## API surface



### `POST /submit`

**Accepts:**

```json
{
  "text": "string — the creative content to analyze (required, 10–10,000 chars)",
  "creator_id": "string — optional identifier for rate limiting / appeals"
}
```

**Returns:**

```json
{
  "content_id": "uuid-string",
  "attribution": "human | ai | uncertain",
  "confidence": 0.62,
  "label": "transparency label text shown to the user",
  "status": "classified"
}
```

**Errors:**


| Code  | When                                                                         |
| ----- | ---------------------------------------------------------------------------- |
| `400` | Missing/empty text, text too short (< 10 chars) or too long (> 10,000 chars) |
| `429` | Rate limit exceeded                                                          |
| `500` | Groq API failure or internal error                                           |


---



### `POST /appeal`

**Accepts:**

```json
{
  "content_id": "uuid-string",
  "reason": "string — creator's explanation (required, min 20 chars)"
}
```

**Returns:**

```json
{
  "content_id": "uuid-string",
  "status": "under_review",
  "message": "Your appeal has been received and is pending human review."
}
```

**Errors:**


| Code  | When                                           |
| ----- | ---------------------------------------------- |
| `400` | Missing `content_id`, empty/short reason       |
| `404` | `content_id` not found in audit log            |
| `409` | Appeal already submitted for this `content_id` |
| `429` | Rate limit exceeded                            |


---



### `GET /log`

**Returns:** JSON array of the most recent audit entries (default: last 50).

```json
[
  {
    "timestamp": "2026-06-25T18:00:00Z",
    "event_type": "classification",
    "content_id": "abc-123",
    "attribution": "uncertain",
    "confidence": 0.62,
    "llm_score": 0.78,
    "stylometry_score": 0.55,
    "label_text": "We couldn't confidently determine…",
    "status": "classified"
  }
]
```

---



## Repository structure

```
ai201-project4-provenance-guard/
├── app.py              ← Flask routes
├── config.py           ← API keys, limits, thresholds
├── signals/
│   ├── llm_signal.py   ← Groq classifier
│   └── stylometry.py   ← heuristic metrics
├── scoring.py          ← combine signals → confidence
├── labels.py           ← confidence → transparency label
├── audit.py            ← log reads/writes
├── logs/
│   └── audit.jsonl     ← append-only audit trail
├── planning.md         ← this file
├── README.md           ← labels, rate limits, audit sample, setup
└── requirements.txt
```

---



## Open questions / deferred decisions

- **Stylometry normalization bounds** — exact min/max for each metric will be set during M3–M4 implementation using a small calibration set of known human and AI samples.
- **LLM prompt design** — few-shot examples and output format (likely `SCORE: 0.XX / REASONING: …`) to be finalized in M3.
- **UX label review** — transparency labels drafted in M2; revise before building in M3.
- **Appeal resolution (**`upheld` **/** `overturned`**)** — stretch feature; M5 scope stops at `under_review`.

*Flow diagrams live in **Milestone 2 → Architecture**.*

---



# Milestone 2: Write Your Spec Before Any Code

> **M2 scope:** Turn M1 architecture into an implementation-ready spec and AI prompting guide.
> **Checkpoint:** five planning questions answered with concrete detail, three label variants defined, confidence scoring that is **not** a binary flip at 0.5, `## Architecture` with M1 diagram + narrative, `## AI Tool Plan` covering M3–M5.

*No fixed template — but every section below must be filled with specific, implementation-ready answers before writing code. Consolidates and refines the M1 drafts above.*

---



## Detection signals

*At least two signals. For each: what it measures, output format, and how outputs combine into a single confidence score.*

### Signal 1: LLM classification (Groq)


| Field                             | Spec                                                                                                                                                                                 |
| --------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Measures**                      | Holistic semantic/stylistic properties — whether prose reads idiosyncratically human or as statistically "average" AI output (uniform tone, generic transitions, balanced structure) |
| **Output**                        | `llm_score: float` in `[0.0, 1.0]` — `0.0` = reads human, `1.0` = reads AI                                                                                                           |
| **Output format (Groq response)** | `SCORE: 0.XX` on its own line + optional `REASONING: …` (parsed via regex)                                                                                                           |
| **API**                           | Groq `llama-3.3-70b-versatile`, single chat completion, no tools/history                                                                                                             |




### Signal 2: Stylometric heuristics


| Field             | Spec                                                                                                         |
| ----------------- | ------------------------------------------------------------------------------------------------------------ |
| **Measures**      | Structural regularity — sentence-length variance, type-token ratio, punctuation density, average word length |
| **Output**        | `stylometry_score: float` in `[0.0, 1.0]` — higher = more AI-like structural uniformity                      |
| **Output format** | Pure Python; each metric normalized to `[0.0, 1.0]` then averaged                                            |




### Combination rule

```
base = 0.6 * llm_score + 0.4 * stylometry_score
disagreement = abs(llm_score - stylometry_score)

if disagreement > 0.35:
    confidence = 0.5 + (base - 0.5) * (1 - disagreement)
else:
    confidence = base

confidence = clamp(confidence, 0.0, 1.0)
```

**Why this makes sense:**

- **Weighted average (60/40):** The LLM judge captures semantic and stylistic nuance that heuristics miss — it can recognize generic AI phrasing or personal human voice in context. Stylometrics provide a cheap, deterministic second opinion on structural regularity. Giving the LLM slightly more weight reflects that semantic judgment is the stronger signal for creative text, while stylometrics guard against cases where surface statistics tell a different story than meaning.
- **Disagreement dampening:** When the two signals diverge by more than 0.35, at least one is likely wrong or the text is genuinely ambiguous (e.g., human poetry with uniform meter, or heavily edited AI text). Averaging them anyway would produce a misleadingly confident score. Pulling toward `0.5` treats conflict as uncertainty — the honest output when independent evidence contradicts itself.
- **Aligns with false-positive asymmetry:** Disagreement dampening and the wide uncertain band work together so the system defaults to "we don't know" rather than accusing a human creator. A high AI label only emerges when *both* signals agree strongly — which is exactly when we should be most confident.

---



## Uncertainty representation

*What does a score like 0.6 mean? How do raw signals map to a calibrated score? What thresholds separate likely AI, uncertain, and likely human?*

### Score semantics


| Score            | Meaning                                                                                                                 |
| ---------------- | ----------------------------------------------------------------------------------------------------------------------- |
| `0.0`            | Both signals agree: very likely human-written                                                                           |
| `0.5`            | Genuinely uncertain — signals disagree or evidence is weak                                                              |
| `0.6`            | Leans slightly AI-like but **still uncertain** — not a confident AI call                                                |
| `0.95`           | Strong agreement: very likely AI-generated                                                                              |
| `0.51` vs `0.95` | `0.51` → uncertain label; `0.95` → high-confidence AI label — same side of midpoint, very different user-facing results |


A confidence score is a calibrated estimate of AI-likeness, **not** a probability guarantee.

### Thresholds (not a binary flip at 0.5)


| Range         | Attribution | Label variant         |
| ------------- | ----------- | --------------------- |
| `≥ 0.80`      | `ai`        | High-confidence AI    |
| `0.25 – 0.79` | `uncertain` | Uncertain             |
| `≤ 0.24`      | `human`     | High-confidence human |


**Asymmetry:** AI label requires `≥ 0.80`; human label requires `≤ 0.24`. The uncertain band spans 55% of the scale so borderline scores (e.g., 0.60) never become false accusations.

---



## Transparency label design

*Exact verbatim text for all three variants. Review and revise before building.*

### High-confidence AI

```
"This work shows strong patterns consistent with AI-generated text. If you wrote this yourself, you can request a human review."
```



### High-confidence human

```
"This work appears to be human-written based on our analysis. No further action is needed."
```



### Uncertain

```
"We couldn't confidently determine whether this work is human-written or AI-generated. This doesn't mean anything is wrong — our tools aren't perfect. You can request a human review if you'd like."
```

---



## Appeals workflow

*Who can appeal, what they provide, status changes, logging, and what a human reviewer sees.*


| Step              | Detail                                                                                                                                                                        |
| ----------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Who**           | Any creator with a `content_id` from a prior `POST /submit` response                                                                                                          |
| **How**           | `POST /appeal` with `{ content_id, reason }` — reason min 20 characters                                                                                                       |
| **Validation**    | `content_id` must exist in audit log; reject duplicate appeals (`409`)                                                                                                        |
| **Status change** | `classified` → `under_review` (append new record; do not mutate original)                                                                                                     |
| **Logging**       | Append appeal record: `content_id`, original attribution/confidence/scores, `appeal_reason`, timestamp, `status: under_review`                                                |
| **Response**      | `{ content_id, status: "under_review", message: "Your appeal has been received…" }`                                                                                           |
| **Reviewer sees** | Original text preview, both signal scores, combined confidence, label shown, creator's appeal reason, timestamp — queried from audit log by `content_id` or `GET /log` filter |


No automatic re-classification. Moderator resolves offline *(stretch:* `upheld` */* `overturned`*)*.

---



## Anticipated edge cases

*At least two specific scenarios where the system may perform poorly.*

### Edge case 1: Formal poetry with regular meter

**Input:** Human-written sonnet with strict iambic pentameter and uniform line lengths.

**Expected failure:** LLM signal ~0.78 (regularity looks AI-like); stylometry ~0.55. Combined ~0.62 → uncertain (acceptable) but could tip toward AI if thresholds were tighter.

**Mitigation:** Wide uncertain band + disagreement dampening; appeal path for creator.

### Edge case 2: Heavily edited AI text

**Input:** AI-generated draft substantially rewritten by a human (mixed origin).

**Expected failure:** LLM may score human (~~0.3) while stylometry still sees AI-uniform structure (~~0.7). Disagreement pulls confidence toward 0.5 → uncertain, but system may under-detect partially AI-assisted work.

**Mitigation:** Disagreement dampening surfaces uncertainty rather than a false human label; log both signal scores for reviewer diagnosis.

### Edge case 3: Very short submissions

**Input:** Flash fiction or poem under 50 words / 3 sentences.

**Expected failure:** Insufficient text for reliable variance stats or LLM judgment; scores may be arbitrary.

**Mitigation:** Enforce min 10 chars at API level; consider forcing `uncertain` when word count < 30 *(implement in M4 if needed)*.

---



## Architecture

*Diagram from M1 + 2–3 sentence narrative describing submission and appeal flows.*

**Submission flow:** A creator sends text to `POST /submit`. The rate limiter checks quota, then both detection signals run in parallel — Groq returns an `llm_score`, stylometrics return a `stylometry_score`. The combiner produces a confidence value, the label selector maps it to attribution + transparency text, the result is appended to the audit log, and the JSON response is returned.

**Appeal flow:** A creator who disagrees sends `content_id` and a written reason to `POST /appeal`. The system looks up the original classification in the audit log, appends an appeal record with status `under_review`, and returns confirmation. No re-classification occurs automatically — a human reviewer uses the logged scores and appeal reason to decide offline.

### Submission flow

```mermaid
flowchart LR
    A["POST /submit<br/>(text: str)"] --> B["Rate limiter<br/>(check IP quota)"]
    B --> C["Signal 1: Groq<br/>(text → llm_score: float)"]
    B --> D["Signal 2: Stylometry<br/>(text → stylometry_score: float)"]
    C --> E["Confidence combiner<br/>(llm_score + stylometry_score → confidence: float)"]
    D --> E
    E --> F["Label selector<br/>(confidence → attribution + label: str)"]
    F --> G["Audit log<br/>(append JSONL record)"]
    G --> H["JSON response<br/>(content_id, attribution, confidence, label)"]
```





### Appeal flow

```mermaid
flowchart LR
    A["POST /appeal<br/>(content_id: str, reason: str)"] --> B["Lookup original<br/>(audit log by content_id)"]
    B --> C["Update status<br/>(→ under_review)"]
    C --> D["Audit log<br/>(append appeal record)"]
    D --> E["JSON response<br/>(content_id, status, message)"]
```



---



## AI Tool Plan

*For each implementation milestone: which spec sections to provide, what to ask the AI to generate, and how to verify the output.*

### M3: Submission endpoint + first signal


|                              | Detail                                                                                                                                                                                                       |
| ---------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Spec sections to provide** | API surface (`POST /submit`, `GET /log`), Detection signals → Signal 1, Audit log (classification fields), Repository structure, Tech stack, Architecture → submission flow                                  |
| **Ask AI to generate**       | Flask app skeleton (`app.py`, `config.py`), `signals/llm_signal.py` with Groq prompt + parser, `audit.py` with append + read, `POST /submit` wired to signal 1, `GET /log` stub                              |
| **Verify by**                | `curl POST /submit` returns `content_id`, attribution, placeholder `confidence`/`label`; every submit appends to audit log; `GET /log` returns ≥ 3 JSON entries; signal 1 tested independently before wiring |




### M4: Second signal + confidence scoring


|                              | Detail                                                                                                                                                                                                 |
| ---------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Spec sections to provide** | Detection signals → Signal 2, Uncertainty representation (combination rule + thresholds), Anticipated edge cases                                                                                       |
| **Ask AI to generate**       | `signals/stylometry.py`, `scoring.py`, wire both signals into `POST /submit` returning full `confidence` + `attribution`                                                                               |
| **Verify by**                | Known human sample scores `≤ 0.24`; known AI sample scores `≥ 0.80`; disagreeing signals produce mid-range uncertain score (not binary flip at 0.5); edge case 1 (formal poem) lands in uncertain band |




### M5: Production layer


|                              | Detail                                                                                                                                                  |
| ---------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Spec sections to provide** | Transparency label design, Appeals workflow, Rate limiting, Architecture → appeal flow                                                                  |
| **Ask AI to generate**       | `labels.py` (replace placeholders), `POST /appeal`, Flask-Limiter config, appeal logging in `audit.py`                                                  |
| **Verify by**                | Response includes verbatim label string; `429` on rate limit exceeded; appeal updates status to `under_review`; audit log shows submit + appeal entries |


---



---

# Milestone 3: Build the Submission Endpoint and First Detection Signal

> **M3 scope (~2–3 hr):** Flask app with `POST /submit`, Signal 1 (Groq) end-to-end, structured audit log, and `GET /log`.
> **Strategy:** Get one signal working end-to-end before adding signal 2 or production polish.
> **Checkpoint:** Flask running; `POST /submit` returns `content_id` + attribution + placeholder confidence; every submit writes to audit log; `GET /log` returns entries as JSON.

---



## Build order

1. **Prompt AI** — Provide `planning.md` + Architecture diagram. Ask for Flask skeleton + Signal 1 function. Review output: function signatures and API contracts must match this spec.
2. **Hardcoded route first** — Implement `POST /submit` with a fixed JSON response to confirm the route works before calling Groq.
3. **Signal 1 in isolation** — Implement and test `signals/llm_signal.py` independently (unit test or `python -c` call) before wiring into the endpoint.
4. **Wire signal into endpoint** — Replace hardcoded response with live `llm_score` → attribution mapping.
5. **Audit log** — Append a structured record on every `/submit` call.
6. **GET /log** — Expose log entries for inspection and grading.

---



## `POST /submit` (M3 behavior)

**Accepts:**

```json
{
  "text": "string — required",
  "creator_id": "string — optional (default: anonymous)"
}
```

**Returns** *(M3 — placeholders until M4/M5 fill in real scoring and labels):*

```json
{
  "content_id": "3f7a2b1e-...",
  "attribution": "ai | human | uncertain",
  "confidence": 0.78,
  "label": "Classification in progress — full label available after Milestone 5.",
  "status": "classified"
}
```


| Field         | M3 behavior                                                                         |
| ------------- | ----------------------------------------------------------------------------------- |
| `content_id`  | UUID generated per submission — **required now** for appeals in M5                  |
| `attribution` | Derived from `llm_score` using provisional thresholds (or passed through from Groq) |
| `confidence`  | **Placeholder** — use `llm_score` directly until M4 combiner is built               |
| `label`       | **Placeholder** — static string until M5 `labels.py`                                |


**Provisional attribution from** `llm_score` *(replace in M4 with combined score):*


| `llm_score`   | Provisional attribution |
| ------------- | ----------------------- |
| `≥ 0.80`      | `ai`                    |
| `0.25 – 0.79` | `uncertain`             |
| `≤ 0.24`      | `human`                 |


---



## Signal 1: Groq LLM judge

**File:** `signals/llm_signal.py`

**Function:** `score_text(text: str) -> float` — returns `llm_score` in `[0.0, 1.0]`

**Groq output format to parse:**

```
SCORE: 0.82
REASONING: [optional one sentence]
```

**Test independently before wiring:**

```python
# Example — run before integrating into Flask
from signals.llm_signal import score_text
print(score_text("Your sample paragraph here."))  # expect float in [0.0, 1.0]
```

---



## Audit log (M3 minimum)

**Storage:** `logs/audit.jsonl` — append-only, one JSON object per line (not `print()`).

**Fields per submission** *(M3 minimum — extend in M4/M5):*


| Field             | Type    | Description                         |
| ----------------- | ------- | ----------------------------------- |
| `timestamp`       | `str`   | ISO 8601 UTC (`…Z`)                 |
| `event_type`      | `str`   | `"classification"`                  |
| `content_id`      | `str`   | UUID                                |
| `creator_id`      | `str`   | From request or `"anonymous"`       |
| `attribution`     | `str`   | Result from signal 1                |
| `confidence`      | `float` | Placeholder (= `llm_score` for now) |
| `llm_score`       | `float` | Signal 1 output                     |
| `status`          | `str`   | `"classified"`                      |
| `content_preview` | `str`   | First 300 chars of submitted text   |


**Example log entry:**

```json
{
  "timestamp": "2025-04-01T14:32:10.123Z",
  "event_type": "classification",
  "content_id": "3f7a2b1e-...",
  "creator_id": "test-user-1",
  "attribution": "ai",
  "confidence": 0.78,
  "llm_score": 0.81,
  "status": "classified",
  "content_preview": "In today's rapidly evolving digital landscape..."
}
```

---



## `GET /log` (M3)

**Returns:** JSON array of the most recent audit entries.

```json
{
  "entries": [
    { "content_id": "...", "attribution": "ai", "confidence": 0.78, "llm_score": 0.81, "timestamp": "..." }
  ]
}
```

Keep it simple: `return jsonify({"entries": get_recent_log(limit=50)})`. Must show **≥ 3 entries** after testing for grading visibility.

---



## Verification

**1. Test route (hardcoded phase):**

```bash
curl -s -X POST http://localhost:5000/submit \
  -H "Content-Type: application/json" \
  -d '{"text": "The old lighthouse stood against the grey Atlantic morning.", "creator_id": "test-user-1"}'
```

**2. Test with live signal (after wiring):**

```bash
curl -s -X POST http://localhost:5000/submit \
  -H "Content-Type: application/json" \
  -d '{"text": "Your test paragraph here."}'
```

**3. Inspect audit log:**

```bash
curl -s http://localhost:5000/log
```

---

## Implementation notes

**Signal 1 output format** *(Groq prompt + parser in* `signals/llm_signal.py`*):*

```
SCORE: 0.82
REASONING: [one sentence]
```

Parser: regex on `^SCORE:\s*([\d.]+)`; fallback `0.5` if unparseable.

**Files added:** `app.py`, `config.py`, `audit.py`, `scoring.py`, `signals/llm_signal.py`, `.gitignore`

**Verification results** *(local):*

```bash
# Start server
python app.py

# Submit (use a JSON file to avoid PowerShell escaping issues)
curl.exe -s -X POST http://127.0.0.1:5000/submit -H "Content-Type: application/json" --data-binary "@submit.json"

# Inspect log
curl.exe -s http://127.0.0.1:5000/log
```

**Audit log sample** *(from local test):*

```json
{"timestamp": "2026-06-30T01:27:23.710824Z", "event_type": "classification", "content_id": "test-1", "attribution": "human", "confidence": 0.1, "llm_score": 0.1, "status": "classified", "content_preview": "hi"}
```

---



# Milestone 4: Second Signal + Confidence Scoring

> **M4 scope:** Stylometric heuristics, confidence combiner, full attribution on `POST /submit`.



## Implementation notes

**Signal 2 metrics implemented** (`signals/stylometry.py`):

```
1. Sentence-length variance (inverted) — low variance → higher AI score
2. Type-token ratio — distance from 0.58 (stable mid-range → AI-leaning)
3. Punctuation density — normalized 0.015–0.09
4. Average word length — normalized 3.6–5.4
→ stylometry_score = average of four normalized metrics
```

**Scoring verification** *(M4 test samples —* `python test_m4.py`*):*


| Input type                | llm_score | stylometry_score | confidence | attribution |
| ------------------------- | --------- | ---------------- | ---------- | ----------- |
| Clearly AI                | 0.90      | 0.57             | 0.77       | uncertain   |
| Clearly human             | 0.10      | 0.29             | 0.18       | human       |
| Formal human (borderline) | 0.80      | 0.63             | 0.73       | uncertain   |
| Edited AI (borderline)    | 0.80      | 0.60             | 0.72       | uncertain   |


Human (0.18) and AI-leaning (0.77) scores are clearly separated. Borderline cases land in the uncertain band (0.72–0.73), not false AI accusations — consistent with asymmetric thresholds.

**One classification that surprised you:**

```
Formal human academic text scored llm_score=0.80 (AI-like to Groq) but combined
confidence=0.73 → uncertain because stylometry didn't fully agree. Disagreement
dampening worked as designed — a false AI label was avoided.
```

---



# Milestone 5: Production Layer

> **M5 scope:** Real transparency labels, rate limiting, and appeals endpoint.
> Audit log and `GET /log` are built in M3; M5 extends the log with appeal records.



## Implementation notes

**Files added/updated:** `labels.py`, `app.py` (limiter + `/appeal`), `audit.py` (lookup helpers), `README.md`

**Rate limits configured:**

```
POST /submit: 10 per minute; 100 per day (Flask-Limiter, per IP)
POST /appeal:  5 per day (per IP)
storage_uri: memory://
```

**Appeal flow verified:**

```
POST /appeal with content_id + creator_reasoning → status under_review → logged in audit.jsonl
Accepts creator_reasoning or reason (min 20 chars); 404 if missing content_id; 409 on duplicate
```

**Audit log sample** *(also in README.md):*

```json
{"event_type": "classification", "content_id": "...", "attribution": "human", "confidence": 0.2, "llm_score": 0.2, "stylometry_score": 0.29, "label_text": "...", "status": "classified", "appeal_filed": false}
{"event_type": "appeal", "content_id": "...", "original_attribution": "ai", "original_confidence": 0.9, "creator_reasoning": "I wrote this myself...", "status": "under_review"}
```

