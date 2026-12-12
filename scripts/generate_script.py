
import json
import os
import re
import sys
import time
from pathlib import Path

import requests

# --------------------------------------------------
# Configuration
# --------------------------------------------------

MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")
TOPIC = os.getenv("TOPIC", "").strip()

TOPICS_FILE = Path("config/topics.json")
OUTPUT_DIR = Path("output")

MAX_ATTEMPTS = 5

BADGES = [
    "01 / THE PROBLEM",
    "02 / HOW IT WORKS",
    "03 / CODE EXAMPLE",
    "04 / TAKEAWAY",
]

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

if not TOPICS_FILE.exists():
    raise SystemExit(f"Topics file not found: {TOPICS_FILE}")

topics = json.loads(TOPICS_FILE.read_text(encoding="utf-8"))

if not topics:
    raise SystemExit("config/topics.json contains no topics")

day = max(1, int(os.getenv("GITHUB_RUN_NUMBER", "1")))
topic = TOPIC or topics[(day - 1) % len(topics)]

# --------------------------------------------------
# JSON schema
# Four separate narration paragraphs instead of
# one long string that Qwen frequently mishandles.
# --------------------------------------------------

schema = {
    "type": "object",
    "properties": {
        "topic_label": {
            "type": "string"
        },
        "narration_paragraphs": {
            "type": "array",
            "minItems": 4,
            "maxItems": 4,
            "items": {
                "type": "string"
            }
        },
        "slides": {
            "type": "array",
            "minItems": 4,
            "maxItems": 4,
            "items": {
                "type": "object",
                "properties": {
                    "badge": {"type": "string"},
                    "heading": {"type": "string"},
                    "body": {"type": "string"},
                    "code": {"type": "string"}
                },
                "required": [
                    "badge",
                    "heading",
                    "body",
                    "code"
                ],
                "additionalProperties": False
            }
        }
    },
    "required": [
        "topic_label",
        "narration_paragraphs",
        "slides"
    ],
    "additionalProperties": False
}

# --------------------------------------------------
# Prompt
# --------------------------------------------------

prompt = f"""
Create a technically accurate, engaging 30-second
YouTube Short for Indian junior software developers.

TOPIC: {topic}

Return JSON only. Follow the supplied JSON schema.

NARRATION RULES:

- Exactly four separate narration_paragraphs.
- Total narration must contain 65-78 spoken words.
- Each paragraph should contain approximately 15-20 words.
- Paragraph 1: surprising hook and relatable problem.
- Paragraph 2: explain the concept simply.
- Paragraph 3: practical Java example.
- Paragraph 4: takeaway and natural channel follow request.

Use simple, conversational English.
Make it sound natural when spoken by an Indian English narrator.

Avoid:
- Greetings and introductions.
- Fake statistics.
- Unverified claims.
- Repetitive explanations.
- Textbook definitions.
- Generic motivational statements.

End naturally with a reason to follow
DSAIN60SECONDS for practical Java and system design.

SLIDES:

Create exactly four slides in the same order as narration.

Use these exact badges:
{json.dumps(BADGES)}

Every slide must contain:
- heading: 1-30 characters.
- body: 1-85 characters.
- code: string.

Slide 1: Explain the problem.
Slide 2: Explain how the concept works.
Slide 3: Include a short, valid Java code example.
Slide 4: Show the practical takeaway.

Only slide 3 may contain code.
Slides 1, 2 and 4 must have empty code strings.

The Java example must be relevant to the topic.

Keep slide text short enough to read on a mobile screen.

Do not add extra JSON properties.
Do not use Markdown code fences.
"""

# --------------------------------------------------
# Validation and normalization
# --------------------------------------------------

def word_count(text):
    return len(text.split())


def clean_text(value):
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", " ", value).strip()


def normalize(obj):

    if not isinstance(obj, dict):
        raise ValueError("Model response is not a JSON object")

    paragraphs = obj.get("narration_paragraphs")

    if not isinstance(paragraphs, list):
        raise ValueError("narration_paragraphs must be an array")

    paragraphs = [clean_text(p) for p in paragraphs]

    if len(paragraphs) != 4:
        raise ValueError(
            f"Expected four narration paragraphs, got {len(paragraphs)}"
        )

    if any(not p for p in paragraphs):
        raise ValueError("Narration contains an empty paragraph")

    narration = "\n\n".join(paragraphs)
    words = word_count(narration)

    if not 65 <= words <= 78:
        raise ValueError(
            f"Narration has {words} words; expected 65-78"
        )

    slides = obj.get("slides")

    if not isinstance(slides, list) or len(slides) != 4:
        raise ValueError("Slides must contain exactly four cards")

    normalized_slides = []

    for i, slide in enumerate(slides):

        if not isinstance(slide, dict):
            raise ValueError(f"Slide {i + 1} is not an object")

        heading = clean_text(slide.get("heading"))
        body = clean_text(slide.get("body"))
        code = clean_text(slide.get("code"))

        if not heading:
            raise ValueError(f"Slide {i + 1} has no heading")

        if not body:
            raise ValueError(f"Slide {i + 1} has no body")

        # Shorten text at a word boundary instead of
        # failing because the model slightly exceeded limits.
        if len(heading) > 30:
            heading = heading[:30].rsplit(" ", 1)[0].strip()

        if len(body) > 85:
            body = body[:85].rsplit(" ", 1)[0].strip()

        if not heading or not body:
            raise ValueError(f"Slide {i + 1} became empty after cleanup")

        if i == 2:
            if not code:
                raise ValueError("Slide 3 must contain Java code")

            if len(code) > 100:
                raise ValueError("Slide 3 Java code exceeds 100 characters")

        else:
            code = ""

        normalized_slides.append({
            "badge": BADGES[i],
            "heading": heading,
            "body": body,
            "code": code
        })

    result = {
        "topic_label": clean_text(obj.get("topic_label")) or topic,
        "narration": narration,
        "paragraphs": paragraphs,
        "slides": normalized_slides,
        "selected_topic": topic,
        "generation_mode": "qwen_validated"
    }

    return result


# --------------------------------------------------
# Ollama generation
# --------------------------------------------------

session = requests.Session()
last_error = "No generation attempt completed"

for attempt in range(1, MAX_ATTEMPTS + 1):

    print(f"\nGeneration attempt {attempt}/{MAX_ATTEMPTS}")
    print(f"Model: {MODEL}")
    print(f"Topic: {topic}")

    try:

        response = session.post(
            "http://127.0.0.1:11434/api/generate",
            json={
                "model": MODEL,
                "prompt": prompt,
                "format": schema,
                "stream": False,
                "options": {
                    "temperature": 0.2,
                    "top_p": 0.85,
                    "num_ctx": 4096,
                    "num_predict": 1800
                }
            },
            timeout=(15, 360)
        )

        response.raise_for_status()

        response_data = response.json()
        raw_output = response_data.get("response", "")

        if not raw_output:
            raise ValueError("Ollama returned an empty response")

        obj = json.loads(raw_output)

        result = normalize(obj)

        # Save validated output.
        Path("output/script-data.json").write_text(
            json.dumps(result, indent=2, ensure_ascii=False),
            encoding="utf-8"
        )

        Path("output/script.txt").write_text(
            result["narration"] + "\n",
            encoding="utf-8"
        )

        print("\nSUCCESS")
        print(f"Topic: {topic}")
        print(f"Words: {word_count(result['narration'])}")
        print("Paragraphs: 4")
        print("Slides: 4")
        print("Generation mode: qwen_validated")

        sys.exit(0)

    except requests.exceptions.HTTPError as exc:

        status = (
            exc.response.status_code
            if exc.response is not None
            else "unknown"
        )

        last_error = f"Ollama HTTP error: {status}: {exc}"

        print(last_error)

    except requests.exceptions.RequestException as exc:

        last_error = f"Ollama connection error: {exc}"

        print(last_error)

    except (ValueError, KeyError, TypeError) as exc:

        last_error = str(exc)

        print(f"Validation/parsing failed: {last_error}")

    except Exception as exc:

        last_error = f"Unexpected error: {exc}"

        print(last_error)

    if attempt < MAX_ATTEMPTS:

        wait_seconds = min(2 ** attempt, 20)

        print(f"Retrying in {wait_seconds} seconds...")

        prompt += f"""

IMPORTANT: Your previous attempt failed.

Failure:
{last_error}

Correct the problem and regenerate the COMPLETE JSON.
Follow every narration and slide requirement.
"""

        time.sleep(wait_seconds)

# --------------------------------------------------
# Fail safely
# --------------------------------------------------

raise SystemExit(
    f"""
SCRIPT GENERATION FAILED.

Topic: {topic}
Model: {MODEL}
Attempts: {MAX_ATTEMPTS}

Last error:
{last_error}

No generic video was generated.
Check the Ollama logs and model availability.
"""
)
