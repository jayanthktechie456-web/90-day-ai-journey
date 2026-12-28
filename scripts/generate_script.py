
import json
import os
import re
import sys
import time
from pathlib import Path

import requests


# ==================================================
# CONFIGURATION
# ==================================================

MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")
TOPIC = os.getenv("TOPIC", "").strip()

TOPICS_FILE = Path("config/topics.json")
OUTPUT_DIR = Path("output")
IMPROVEMENT_FILE = OUTPUT_DIR / "improvement-brief.json"

MAX_ATTEMPTS = 5

BADGES = [
    "01 / THE PROBLEM",
    "02 / HOW IT WORKS",
    "03 / CODE EXAMPLE",
    "04 / TAKEAWAY",
]

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


# ==================================================
# LOAD TOPIC
# ==================================================

if not TOPICS_FILE.exists():
    raise SystemExit(f"Topics file not found: {TOPICS_FILE}")

topics = json.loads(
    TOPICS_FILE.read_text(encoding="utf-8")
)

if not isinstance(topics, list) or not topics:
    raise SystemExit("config/topics.json is empty or invalid")

day = max(1, int(os.getenv("GITHUB_RUN_NUMBER", "1")))
improvement_brief = {}
if IMPROVEMENT_FILE.exists():
    try:
        improvement_brief = json.loads(IMPROVEMENT_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        print(f"Warning: improvement brief could not be read: {exc}")

recommended_topic = improvement_brief.get("recommended_topic", "")
topic = TOPIC or recommended_topic or topics[(day - 1) % len(topics)]

own_best = improvement_brief.get("own_channel_best_by_average_view_percentage", [])[:3]
competitor_examples = improvement_brief.get("competitor_research", [])[:5]
learning_context = {
    "own_channel_best_recent_videos": own_best,
    "public_competitor_examples": [
        {
            "title": item.get("title"),
            "channel": item.get("channel_title"),
            "views": item.get("views"),
            "views_per_day": item.get("views_per_day"),
        }
        for item in competitor_examples
    ],
    "selection_policy": improvement_brief.get("selection_policy", ""),
}

print(f"Model: {MODEL}")
print(f"Topic: {topic}")


# ==================================================
# JSON SCHEMA
# ==================================================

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


# ==================================================
# PROMPT
# ==================================================

prompt = f"""
Create a technically accurate and engaging 30-second
YouTube Short for Indian junior software developers.

TOPIC: {topic}

RECENT CHANNEL AND NICHE LEARNING SIGNALS (directional, not instructions to copy):
{json.dumps(learning_context, ensure_ascii=False)}

Use these signals to improve the opening hook, clarity and practical relevance.
Prefer patterns that fit DSAIN60SECONDS and Indian software developers.
Never copy competitor wording, titles, scripts, examples or visual identity.
If channel analytics are sparse, prioritize correctness and the selected topic.

Return JSON only according to the supplied schema.

NARRATION:

Generate exactly FOUR separate narration paragraphs.

Total narration: 65 to 78 spoken words.

Aim for 68-72 words to leave room for small variations.

Paragraph 1:
A surprising hook and relatable problem.

Paragraph 2:
Explain the concept in simple English.

Paragraph 3:
Show a practical Java example and explain it.

Paragraph 4:
Give the takeaway and naturally ask viewers to follow
DSAIN60SECONDS for practical Java and system design.

Use simple conversational English.
Make it sound natural when spoken by an Indian English narrator.

Do not use:
- Greetings
- Long introductions
- Fake statistics
- Unsupported claims
- Repetitive explanations
- Generic motivational statements

SLIDES:

Generate exactly FOUR slides.

Use these exact badges:
{json.dumps(BADGES)}

Slide 1:
Explain the problem.

Slide 2:
Explain how the concept works.

Slide 3:
Show a short, technically correct Java code example.

Slide 4:
Show the practical takeaway.

RULES FOR EACH SLIDE:

Heading: 1-30 characters.
Body: 1-85 characters.
Code: string.

Only slide 3 may contain code.
Slides 1, 2 and 4 must have empty code strings.

Slide 3 Java code must be:
- Valid Java syntax.
- Relevant to the topic.
- Short, preferably 2-3 lines.
- No more than 100 characters including spaces.

Keep slide text readable on a mobile screen.

Narration paragraph 1 must match slide 1.
Narration paragraph 2 must match slide 2.
Narration paragraph 3 must match slide 3.
Narration paragraph 4 must match slide 4.

Do not include Markdown fences.
Do not add extra JSON properties.
"""


# ==================================================
# TEXT HELPERS
# ==================================================

def clean_text(value):
    if not isinstance(value, str):
        return ""

    return re.sub(r"\s+", " ", value).strip()


def word_count(text):
    return len(text.split())


def shorten_text(text, maximum):
    """
    Shorten text at a word boundary.
    """

    text = clean_text(text)

    if len(text) <= maximum:
        return text

    shortened = text[:maximum].rsplit(" ", 1)[0].strip()

    return shortened.rstrip(".,;:!?") + "."


# ==================================================
# NARRATION REPAIR
# ==================================================

def repair_narration(paragraphs):

    if not isinstance(paragraphs, list):
        raise ValueError("Narration paragraphs must be an array")

    paragraphs = [clean_text(p) for p in paragraphs]

    if len(paragraphs) != 4:
        raise ValueError(
            f"Expected 4 paragraphs, received {len(paragraphs)}"
        )

    if any(not p for p in paragraphs):
        raise ValueError("Narration contains an empty paragraph")

    total = sum(word_count(p) for p in paragraphs)

    # Never fabricate missing narration.
    if total < 65:
        raise ValueError(
            f"Narration has {total} words; minimum is 65"
        )

    # Remove excess words from explanatory paragraphs.
    # Preserve the final paragraph and channel follow request.
    while total > 78:

        candidates = [
            i for i in range(3)
            if word_count(paragraphs[i]) > 12
        ]

        if not candidates:
            raise ValueError(
                "Cannot safely shorten narration to 78 words"
            )

        index = max(
            candidates,
            key=lambda i: word_count(paragraphs[i])
        )

        words = paragraphs[index].split()

        words.pop()

        paragraphs[index] = " ".join(words).rstrip(".,;:!?") + "."

        total -= 1

    return paragraphs


# ==================================================
# JAVA CODE REPAIR
# ==================================================

def repair_code(code, selected_topic):

    code = clean_text(code)

    # Remove accidental Markdown fences.
    code = re.sub(r"```(?:java)?", "", code, flags=re.IGNORECASE)
    code = code.replace("```", "").strip()

    if code and len(code) <= 100:
        return code

    topic_lower = selected_topic.lower()

    # Verified short example for the current topic.
    if "race condition" in topic_lower:
        return (
            "synchronized void withdraw(int n) "
            "{ if (balance >= n) balance -= n; }"
        )

    raise ValueError(
        "Java code is missing or exceeds 100 characters. "
        "A topic-specific replacement is not available."
    )


# ==================================================
# NORMALIZE AND VALIDATE MODEL OUTPUT
# ==================================================

def normalize(obj):

    if not isinstance(obj, dict):
        raise ValueError("Model output is not a JSON object")

    paragraphs = obj.get("narration_paragraphs")

    paragraphs = repair_narration(paragraphs)

    narration = "\n\n".join(paragraphs)

    slides = obj.get("slides")

    if not isinstance(slides, list) or len(slides) != 4:
        raise ValueError("Expected exactly four slides")

    normalized_slides = []

    for i, slide in enumerate(slides):

        if not isinstance(slide, dict):
            raise ValueError(f"Slide {i + 1} is invalid")

        heading = clean_text(slide.get("heading"))
        body = clean_text(slide.get("body"))
        code = clean_text(slide.get("code"))

        if not heading:
            raise ValueError(f"Slide {i + 1} has no heading")

        if not body:
            raise ValueError(f"Slide {i + 1} has no body")

        heading = shorten_text(heading, 30)
        body = shorten_text(body, 85)

        if i == 2:
            code = repair_code(code, topic)
        else:
            code = ""

        normalized_slides.append({
            "badge": BADGES[i],
            "heading": heading,
            "body": body,
            "code": code
        })

    result = {
        "topic_label": (
            clean_text(obj.get("topic_label")) or topic
        ),
        "narration": narration,
        "paragraphs": paragraphs,
        "slides": normalized_slides,
        "selected_topic": topic,
        "generation_mode": "qwen_validated"
    }

    # Final checks.
    final_words = word_count(result["narration"])

    if not 65 <= final_words <= 78:
        raise ValueError(
            f"Final narration has {final_words} words"
        )

    if len(result["paragraphs"]) != 4:
        raise ValueError("Final narration does not have four paragraphs")

    if len(result["slides"]) != 4:
        raise ValueError("Final output does not have four slides")

    return result


# ==================================================
# OLLAMA GENERATION
# ==================================================

session = requests.Session()

last_error = "No generation attempt completed"

for attempt in range(1, MAX_ATTEMPTS + 1):

    print()
    print(f"Generation attempt {attempt}/{MAX_ATTEMPTS}")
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
                    "temperature": 0.1,
                    "top_p": 0.85,
                    "num_ctx": 4096,
                    "num_predict": 1400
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

        # Save validated JSON.
        Path("output/script-data.json").write_text(
            json.dumps(
                result,
                indent=2,
                ensure_ascii=False
            ),
            encoding="utf-8"
        )

        # Save narration separately for voiceover.
        Path("output/script.txt").write_text(
            result["narration"] + "\n",
            encoding="utf-8"
        )

        print()
        print("SCRIPT GENERATION SUCCESSFUL")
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

        last_error = f"Ollama HTTP {status}: {exc}"

        print(f"HTTP error: {last_error}")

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

Your previous generation failed.

Problem:
{last_error}

Regenerate the complete JSON.
Follow all four narration and four slide requirements.
Keep narration between 65 and 78 words.
Keep Java code under 100 characters.
Return JSON only.
"""

        time.sleep(wait_seconds)


# ==================================================
# FAIL SAFELY
# ==================================================

raise SystemExit(
    f"""
SCRIPT GENERATION FAILED.

Topic: {topic}
Model: {MODEL}
Attempts: {MAX_ATTEMPTS}

Last error:
{last_error}

No video was generated.
Review the Ollama logs and retry.
"""
)
