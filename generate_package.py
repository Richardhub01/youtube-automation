import asyncio
import datetime
import json
import os
import re
from pathlib import Path

import edge_tts
import requests
from google import genai
from google.genai import types
from pydantic import BaseModel, Field


MASTER_VISUAL_STYLE = (
    "cinematic documentary still, moody film noir lighting, muted charcoal and desaturated "
    "teal palette, subtle 35mm film grain, dramatic shadows, realistic historical photography "
    "style, 16:9 widescreen, no text, no watermarks"
)

CRIMEVAULT_KEYWORDS = (
    "true crime documentary, unsolved mysteries, cold cases, famous heists, "
    "criminal investigations, historical crime, crimevault, true crime stories"
)


class Scene(BaseModel):
    timestamp: str = Field(description="Approximate timestamp range, e.g. 0:00-0:15")
    narration: str = Field(description="Spoken voiceover lines for this scene")
    visual_cue: str = Field(description="Suggested B-roll/archival asset or map graphic")
    image_prompt: str = Field(description="Detailed AI noir image prompt ending with the Crimevault style formula")


class YouTubePackage(BaseModel):
    title: str = Field(description="High-CTR Crimevault title under 65 characters")
    alt_titles: list[str] = Field(description="2 alternative titles for A/B testing")
    thumbnail_text: str = Field(description="Punchy 2-4 word bold overlay text (do not repeat the title)")
    thumbnail_image_prompt: str = Field(
        description="High-contrast thumbnail concept using #0F1115 charcoal, #EAE6DF newsprint, and #B91C1C crimson accent"
    )
    description: str = Field(
        description="SEO description with strong 2-line hook, case overview, timestamps (if long-form), disclaimer, and CTA"
    )
    seo_keywords: list[str] = Field(description="12-15 targeted YouTube SEO tags and keywords")
    voiceover_script: str = Field(
        description="Clean spoken narration only. No stage directions, brackets, SFX tags, or speaker labels."
    )
    scenes: list[Scene] = Field(description="Scene-by-scene breakdown with visual cues and image prompts")


def get_next_topic() -> tuple[str, str]:
    """Returns (topic, video_format)."""
    env_topic = os.getenv("VIDEO_TOPIC", "").strip()
    env_format = os.getenv("VIDEO_FORMAT", "").strip()
    if env_topic:
        return env_topic, env_format or "Long-Form (10-12 minutes, 5-Act Formula)"

    topics_file = Path("topics.txt")
    if topics_file.exists():
        lines = [line.strip() for line in topics_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        if lines:
            raw_line = lines.pop(0)
            topics_file.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
            # Expected format: LF | Title   or   SH | Title | Funnel to LF-01
            if raw_line.upper().startswith("SH |"):
                return raw_line[4:].strip(), "YouTube Short (45-55 seconds, 130-145 words)"
            elif raw_line.upper().startswith("LF |"):
                return raw_line[4:].strip(), "Long-Form Documentary (10-12 minutes, 1,400-1,800 words, 5-Act Formula)"
            return raw_line, env_format or "Long-Form Documentary (10-12 minutes, 1,400-1,800 words, 5-Act Formula)"

    raise SystemExit("No topic provided in VIDEO_TOPIC and topics.txt is empty.")


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50]


async def create_voiceover(text: str, output_mp3: Path, voice: str = "en-US-AndrewNeural") -> bool:
    voices_to_try = [voice, "en-US-ChristopherNeural", "en-US-GuyNeural"]
    for attempt in range(3):
        for v in voices_to_try:
            try:
                print(f"Generating voiceover with {v} (attempt {attempt + 1})...")
                communicate = edge_tts.Communicate(text, v, rate="-5%", pitch="-4Hz")
                await communicate.save(str(output_mp3))
                if output_mp3.exists() and output_mp3.stat().st_size > 0:
                    return True
            except Exception as e:
                print(f"edge-tts failed with {v}: {e}")
                await asyncio.sleep(3)
    return False


def send_telegram_message(token: str, chat_id: str, text: str) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    for i in range(0, len(text), 4000):
        chunk = text[i : i + 4000]
        resp = requests.post(url, json={"chat_id": chat_id, "text": chunk}, timeout=30)
        resp.raise_for_status()


def send_telegram_audio(token: str, chat_id: str, mp3_path: Path, caption: str) -> None:
    url = f"https://api.telegram.org/bot{token}/sendAudio"
    with open(mp3_path, "rb") as audio_file:
        resp = requests.post(
            url,
            data={"chat_id": chat_id, "caption": caption[:1000]},
            files={"audio": audio_file},
            timeout=60,
        )
        resp.raise_for_status()


def main() -> None:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise SystemExit("Missing GEMINI_API_KEY environment variable.")

    topic, video_format = get_next_topic()
    is_short = "short" in video_format.lower()

    client = genai.Client(api_key=api_key)

    structure_rules = (
        """- Target length: 130-145 words (45-55 seconds).
- Start immediately with the single weirdest clue or twist.
- End with a cliffhanger directing viewers to tap the Related Video link for the full case file."""
        if is_short
        else """- Target length: 1,400-1,800 words (10-12 minutes).
- Strictly follow the 5-Act Retention Architecture:
  Act 1: Cold Open (0:00-0:45) — In medias res, NO "Welcome back to my channel". Confirm click in 10 seconds.
  Act 2: The Setup (0:45-3:00) — Time, place, human stakes.
  Act 3: The Incident (3:00-6:00) — Minute-by-minute timeline with a re-hook sentence at the end.
  Act 4: The Hunt (6:00-9:30) — 2-3 key forensic clues, red herrings, prime suspects.
  Act 5: Aftermath (9:30-11:30) — Final verdict/cold-case status. NO "Thanks for watching"; pivot straight into a curiosity bridge."""
    )

    prompt = f"""
You are the lead writer and SEO producer for **Crimevault** ("The Files They Tried to Seal"), a faceless True Crime & Unsolved Mysteries documentary channel.

Topic / Episode: {topic}
Format: {video_format}

Structure & Retention Rules:
{structure_rules}

Brand & Monetization Safety Rules:
- Keep narration factual, journalistic, and atmospheric (no gore, graphic violence, or explicit crime-scene descriptions).
- Base keywords on these core channel tags: {CRIMEVAULT_KEYWORDS}.
- End EVERY `image_prompt` with this exact style formula:
  "{MASTER_VISUAL_STYLE}"
  (If Short, change "16:9 widescreen" to "9:16 vertical".)
- Thumbnail text must be 2 to 4 bold words max, high contrast, with one key highlight word.
- `voiceover_script` must contain ONLY clean spoken words ready for TTS.
"""

    import time

    models_to_try = ["gemini-3.5-flash-lite", "gemini-2.5-flash-lite", "gemini-2.0-flash"]
    response = None

    for attempt in range(3):
        for model_name in models_to_try:
            try:
                print(f"Trying model: {model_name} (attempt {attempt + 1})...")
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=YouTubePackage,
                        temperature=0.6,
                    ),
                )
                break
            except Exception as e:
                print(f"{model_name} failed: {e}")
                time.sleep(5)
        if response is not None:
            break

    if response is None:
        raise SystemExit("All Gemini models were temporarily unavailable. Please re-run.")

    package = YouTubePackage.model_validate_json(response.text)

    date_str = datetime.date.today().isoformat()
    folder = Path("output") / f"{date_str}-{slugify(topic)}"
    folder.mkdir(parents=True, exist_ok=True)

    (folder / "package.json").write_text(
        json.dumps(package.model_dump(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    scenes_text = "\n\n".join(
        f"[{s.timestamp}]\nNarration: {s.narration}\nVisual Cue: {s.visual_cue}\nImage Prompt: {s.image_prompt}"
        for s in package.scenes
    )

    brief = f"""📁 CRIMEVAULT PACKAGE ({'SHORT' if is_short else 'LONG-FORM'})
TITLE: {package.title}
ALT TITLES:
- {package.alt_titles[0] if len(package.alt_titles) > 0 else ""}
- {package.alt_titles[1] if len(package.alt_titles) > 1 else ""}

THUMBNAIL TEXT: {package.thumbnail_text}
THUMBNAIL PROMPT: {package.thumbnail_image_prompt}

DESCRIPTION:
{package.description}

KEYWORDS / TAGS:
{", ".join(package.seo_keywords)}

VOICEOVER SCRIPT:
{package.voiceover_script}

SCENES, VISUAL CUES & IMAGE PROMPTS:
{scenes_text}
"""
    (folder / "brief.md").write_text(brief, encoding="utf-8")

    mp3_path = folder / "voiceover.mp3"
    audio_ok = asyncio.run(create_voiceover(package.voiceover_script, mp3_path))

    tg_token = os.getenv("TELEGRAM_BOT_TOKEN")
    tg_chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if tg_token and tg_chat_id:
        send_telegram_message(tg_token, tg_chat_id, brief)
        if audio_ok:
            send_telegram_audio(tg_token, tg_chat_id, mp3_path, f"Crimevault Voiceover: {package.title}")
            print("Sent Crimevault package and voiceover to Telegram.")
        else:
            send_telegram_message(
                tg_token,
                tg_chat_id,
                "⚠️ Voiceover skipped (Edge-TTS dropped the connection on GitHub Actions). Your script is above—ready for Clipchamp/ElevenLabs.",
            )
            print("Sent Crimevault package to Telegram (audio skipped).")
if __name__ == "__main__":
    main()
