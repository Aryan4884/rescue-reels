#!/usr/bin/env python3
"""
Fully automated animal-rescue reel maker (free services only).

  python make_reel.py make       # next topic -> 6-scene story -> stock footage -> voice -> music -> video
  python make_reel.py post       # publish output/latest/reel.mp4 to Instagram (needs tokens)
  python make_reel.py selftest   # build a test video from placeholders (no network needed)

Environment variables
  GEMINI_API_KEY      required for `make` (free key from Google AI Studio)
  PIXABAY_API_KEY     required for `make` (free key: sign up at https://pixabay.com/api/docs/)
  PEXELS_API_KEY      optional extra source (Pexels has paused new keys)
  IMAGE_SOURCE        optional: set to `ai` for AI pictures from a paid Gemini image model (default: stock footage)
  IMAGE_MODEL         optional image model override
  GEMINI_MODEL        optional, comma-separated list; otherwise Flash text models are auto-detected
  TTS_VOICE           optional voice name (see: edge-tts --list-voices); sensible defaults are tried
  TTS_RATE            optional speaking rate, default -6%
  IG_USER_ID, IG_ACCESS_TOKEN, MEDIA_BASE_URL   required for `post`
  IG_API_HOST         optional, default graph.instagram.com (use graph.facebook.com for Facebook-Login tokens)
  IG_GRAPH_VERSION    optional, e.g. v23.0 (default: unversioned)
"""
import asyncio
import base64
import csv
import io
import json
import os
import re
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
TOPICS = ROOT / "topics.csv"
OUT = ROOT / "output"
W, H, FPS = 1080, 1920, 30
N_SCENES = 6
SR = 44100
FIELDS = ["id", "topic", "character_description", "status", "video", "posted_id", "date", "source", "source_url", "seed"]
GEMINI = "https://generativelanguage.googleapis.com/v1beta"
PEXELS = "https://api.pexels.com"
LABEL = "AI-narrated story"
GRADE = "eq=contrast=1.05:saturation=1.08,colorbalance=rm=0.03:bm=-0.025"
FAITHFUL = ("animated look but TRUE TO LIFE and never distorted: realistic proportions and anatomy, recognisable real-world "
            "faces, bodies, species features, clothing and objects exactly as they exist in reality, no exaggerated big-head "
            "cartoon style, no warped limbs, melted faces, extra fingers or deformed shapes; the animation comes only from the "
            "painterly rendering")
STYLE = ("soft watercolor storybook illustration with visible paper grain, warm golden-hour light, gentle muted colours, "
         + FAITHFUL + ", same art style and same colour palette in every scene, vertical 9:16 composition, "
         "main subject in the upper two thirds, calm empty space in the bottom third for captions, "
         "no text, no letters, no logos, no watermark, no signature")

SYSTEM_PROMPT = (
    "You write 28-40 second Instagram Reel stories for a channel that promotes animal rescue, adoption, fostering "
    "and responsible pet care. When a REAL NEWS REPORT is supplied you retell it faithfully, respectfully and in "
    "general terms (no private individuals' names, no exact addresses) and add nothing dramatic that the report "
    "does not say; you may invent only feelings and tiny sensory details. Without a report the story is fictional "
    "and never presented as a real event. Write like a warm, honest storyteller speaking to one listener: short "
    "simple sentences, natural spoken English, deep but quiet emotion.\n"
    "CRAFT: open scene 1 on a concrete, curious moment (a sound, a sight, a small detail) and never with 'Once upon "
    "a time'. Show feeling through actions (trembling, a first careful tail wag, a held breath) not through adjectives "
    "like 'sad' or 'happy'. The turning point is one small, specific act of kindness. The ending lands one quiet, "
    "unforgettable image, then a soft invitation to adopt, foster, volunteer or support a registered local rescue. "
    "Every line must move the story forward; avoid cliches ('journey', 'furry friend', 'heart of gold'), preaching "
    "and shouting.\n"
    "The pictures will be either REAL STOCK VIDEO CLIPS found by keyword search or illustrations drawn from a description, so write only moments that ordinary stock "
    "footage could also show (a stray puppy on a street, someone setting down a food bowl, a vet examining a dog, a family "
    "hugging a dog, a dog sleeping on a sofa, hands signing adoption papers, a dog walking in a park). Never mention "
    "colours, collars, markings, breeds or other details that a stock clip could not match. Refer to the animal by "
    "its name and by words like 'the puppy'.\n"
    "Return ONLY valid JSON with these keys:\n"
    "scenes: an array of EXACTLY 6 objects, in story order, forming ONE continuous story with a clear beginning, "
    "middle and hopeful end: scene 1 a hook that creates curiosity, scene 2 the problem, scene 3 the turning point "
    "when a person or event helps, scene 4 care and progress, scene 5 the happy resolution, scene 6 a closing "
    "message inviting viewers to adopt, foster, volunteer or support a registered local rescue. Each scene has:\n"
    "  narration: 1-2 short sentences (8-20 words) that the narrator says. Each scene continues directly from the "
    "previous one and never repeats earlier lines.\n"
    "  search: 2-4 plain English words to search a stock-video site for exactly what the viewer should see while "
    "this line is spoken, for example 'stray puppy street', 'woman feeding dog', 'vet examining puppy', 'family "
    "hugging dog'. Every scene must use a different search.\n"
    "  fallback_search: 1-3 broader words in case the first search finds nothing, for example 'puppy' or "
    "'veterinarian'.\n"
    "  visual: a very detailed, self-contained illustration brief (70-110 words) for EXACTLY what this scene's "
    "narration says is happening. Cover, in this order: (1) the setting and time of day, (2) the foreground "
    "action and the animal's pose and expression, (3) any people (shown from behind, in profile or at a distance "
    "with kind soft faces) and their clothing, (4) 3-4 specific props that tell the story (bowl, blanket, "
    "stethoscope, marigolds, rain puddles), (5) the background and the light, (6) the colour mood and a clear "
    "camera angle. Ask for an animated but TRUE-TO-LIFE look: real proportions and anatomy, recognisable people, "
    "animals and objects exactly as in reality, never distorted or cartoonishly exaggerated. The scene must look clearly different from the previous one (new place, new framing) while "
    "the story continues. Whenever the animal appears, describe it with exactly these words: {CHARACTER}. "
    "Keep the bottom third of the picture calm for captions. No text, logos, injury, cruelty or blood.\n"
    "caption: an Instagram caption (max 45 words) that includes the phrase 'AI-narrated story' and a call to "
    "adopt, foster, volunteer or support a registered local rescue; never ask for donations to any person or "
    "account.\n"
    "hashtags: array of EXACTLY 5 hashtags in this mix: one broad (#animalrescue), one niche for this kind of animal "
    "(for example #rescuedog, #catrescue, #wildliferescue), two specific to THIS story (the animal, the event, the place), "
    "one for the region or movement (#adoptdontshop, #indiananimalrescue or similar). Real, commonly used tags only; no "
    "spammy tags, no banned or unrelated tags, no spaces inside a tag.\n"
    "cover_title: 3-6 words in CAPITAL-friendly plain English for the reel's thumbnail: a curiosity or emotion hook "
    "taken from this exact story (e.g. 'HE WAITED THREE DAYS FOR ONE KIND HAND'), no clickbait lies, no names of "
    "private people.\n"
    "cover_scene: the number 1-6 of the scene whose picture is the most emotional and eye-catching.\n"
    "Rules: no medical diagnoses or treatment advice (say to ask a vet or local rescue); never invent facts beyond the "
    "supplied report; no guarantees; keep claims general and accurate. If the topic is practical advice, teach it through "
    "the story."
)

BANNED = [r"\bupi\b", r"paytm", r"gofundme", r"send money", r"bank account", r"donate to", r"guarantee", r"100%"]


def log(*a):
    print(*a, flush=True)


# ----------------------------------------------------------------------------- topics
def read_topics():
    with open(TOPICS, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_topics(rows):
    with open(TOPICS, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in FIELDS})


# ----------------------------------------------------------------------------- Gemini
def gemini_headers():
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        sys.exit("GEMINI_API_KEY is not set.")
    return {"x-goog-api-key": key, "Content-Type": "application/json"}


def pick_model():
    """Return candidate models, best first. gemini_json falls through to the next one on
    'not found', zero free quota or other model-specific errors."""
    if os.environ.get("GEMINI_MODEL"):
        return [m.strip() for m in os.environ["GEMINI_MODEL"].split(",") if m.strip()]
    r = requests.get(f"{GEMINI}/models", headers=gemini_headers(), params={"pageSize": 200}, timeout=60)
    r.raise_for_status()
    names = [m["name"].split("/")[-1] for m in r.json().get("models", [])
             if "generateContent" in m.get("supportedGenerationMethods", [])]
    prefs = ("gemini-flash-latest", "gemini-flash-lite-latest", "gemini-3.5-flash-lite", "gemini-3-flash",
             "gemini-2.5-flash", "gemini-2.5-flash-lite")
    skip = ("image", "tts", "live", "audio", "embedding", "robotics", "computer")
    others = sorted(n for n in names if "flash" in n and not any(x in n for x in skip) and n not in prefs)
    ordered = [p for p in prefs if p in names] + others
    if not ordered:
        sys.exit("No Gemini Flash text model found. Set GEMINI_MODEL manually.")
    return ordered[:6]


def gemini_text(prompt, models, json_mode=True, timeout=200, temperature=None, tools=None, fast=False, attempts=4):
    """Call the first Gemini model that answers. Survives slow responses (read timeouts), 429/5xx and
    model-specific errors by retrying and then moving on to the next model."""
    if isinstance(models, str):
        models = [models]
    cfg = {"responseMimeType": "application/json"} if json_mode else {}
    if temperature is not None:
        cfg["temperature"] = temperature
    if tools:
        cfg.pop("responseMimeType", None)
    if fast:
        cfg["thinkingConfig"] = {"thinkingBudget": 0}
    body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": cfg}
    if tools:
        body["tools"] = tools
    last = "no model tried"
    for model in models:
        timeouts = 0
        for attempt in range(attempts):
            try:
                r = requests.post(f"{GEMINI}/models/{model}:generateContent", headers=gemini_headers(),
                                  data=json.dumps(body), timeout=(20, timeout))
            except requests.exceptions.RequestException as e:
                timeouts += 1
                last = f"{model}: {type(e).__name__}"
                log(f"  {last} (attempt {attempt + 1})")
                if timeouts >= 2:
                    break  # this model is too slow right now; try the next one
                time.sleep(5)
                continue
            if r.status_code == 429 and "limit: 0" in r.text:
                last = f"{model}: no free quota ({r.text[:160]})"
                break
            if r.status_code in (429, 500, 503):
                last = f"{model}: {r.status_code}"
                time.sleep(15 * (attempt + 1))
                continue
            if r.status_code == 400 and "thinking" in r.text.lower() and "thinkingConfig" in cfg:
                cfg.pop("thinkingConfig")      # this model cannot switch thinking off; retry normally
                continue
            if r.status_code in (400, 403, 404):
                last = f"{model}: {r.status_code} {r.text[:200]}"
                break
            r.raise_for_status()
            try:
                text = "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"]).strip()
            except (KeyError, IndexError):
                last = f"{model}: empty answer ({r.text[:120]})"
                continue
            log(f"  Gemini model used: {model}")
            return text
        log(f"  skipping {last}")
    raise RuntimeError("All Gemini models failed. Last error: " + last)


def gemini_json(prompt, models=None):
    text = gemini_text(prompt, models or pick_model(), json_mode=True)
    text = re.sub(r"^```(?:json)?|```$", "", text.strip()).strip()
    return json.loads(text)


def tags_clean(tags):
    out = []
    for t in tags:
        t = "#" + re.sub(r"[^0-9A-Za-z_]", "", str(t))
        if len(t) > 2 and len(t) <= 30 and t.lower() not in [x.lower() for x in out] and not re.search(
                r"follow|like4like|l4l|f4f|followforfollow|viral|fyp", t, re.I):
            out.append(t)
    for extra in ("#animalrescue", "#adoptdontshop", "#rescueanimals"):   # top up to 5 with safe broad tags
        if len(out) >= 5:
            break
        if extra.lower() not in [x.lower() for x in out]:
            out.append(extra)
    return out[:5]


def clean_script(s):
    """Validate the story, repair small issues, enforce channel rules. Raises ValueError to trigger a retry."""
    scenes = s.get("scenes")
    if not isinstance(scenes, list) or len(scenes) < N_SCENES:
        raise ValueError(f"need {N_SCENES} scenes")
    out = []
    for i, sc in enumerate(scenes[:N_SCENES]):
        narr = " ".join(str(sc.get("narration", "")).split())
        search = " ".join(str(sc.get("search", "")).split())
        fallback = " ".join(str(sc.get("fallback_search", "")).split()) or "dog"
        visual = " ".join(str(sc.get("visual", "")).split())
        if not 4 <= len(narr.split()) <= 34:
            raise ValueError(f"scene {i + 1}: narration has {len(narr.split())} words")
        if not 3 <= len(search) <= 60:
            raise ValueError(f"scene {i + 1}: bad search phrase {search!r}")
        if len(visual.split()) < 40:
            raise ValueError(f"scene {i + 1}: visual description too short")
        out.append({"narration": narr, "search": search, "fallback_search": fallback, "visual": visual})
    if len({o["search"].lower() for o in out}) < N_SCENES - 1:
        raise ValueError("scenes reuse the same search")
    total = sum(len(o["narration"].split()) for o in out)
    if not 45 <= total <= 170:
        raise ValueError(f"story has {total} words")
    caption = str(s.get("caption", "")).strip()
    if not caption:
        raise ValueError("missing caption")
    tags = s.get("hashtags") or []
    tags = tags if isinstance(tags, list) else str(tags).split()
    ct = " ".join(str(s.get("cover_title", "")).split()).strip(" .!\"'")
    if not 2 <= len(ct.split()) <= 9:
        ct = " ".join(out[0]["narration"].split()[:6])
    try:
        cs = min(max(int(s.get("cover_scene", 3)), 1), N_SCENES)
    except (TypeError, ValueError):
        cs = 3
    result = {"scenes": out, "caption": caption, "cover_title": ct, "cover_scene": cs,
              "hashtags": tags_clean(tags)}
    blob = json.dumps(result).lower()
    for pat in BANNED:
        if re.search(pat, blob):
            raise ValueError(f"banned phrase matched: {pat}")
    if LABEL.lower() not in result["caption"].lower():
        result["caption"] = result["caption"].rstrip() + f" ({LABEL})"
    return result


def write_script(topic, character, model, seed="", source=""):
    prompt = (SYSTEM_PROMPT.replace("{CHARACTER}", character) +
              f"\n\nTopic: {topic}\n\nThe animal character: {character}\nIn the narration use only its name and "
              "kind of animal, never its looks; its looks appear only in each scene's visual.")
    if seed:
        prompt += (f"\n\nREAL NEWS REPORT (source: {source or 'unknown'}) - the facts to retell, in the order they happened: "
                   f"{seed}\nStay true to these facts; the animal's name and looks above are the channel's illustration of it.")
    last = None
    for attempt in range(4):
        try:
            return clean_script(gemini_json(prompt, model))
        except (ValueError, KeyError, json.JSONDecodeError, AttributeError) as e:
            last = e
            log(f"  script attempt {attempt + 1} rejected: {e}")
    raise RuntimeError(f"Could not get a valid script: {last}")


def refill_topics(rows, model):
    """When the queue is empty, ask Gemini for fresh topics so the channel never stalls."""
    character = rows[-1]["character_description"] if rows else ""
    existing = "; ".join(r["topic"] for r in rows[-15:])
    prompt = (
        "Suggest 10 new short-video topics for a channel promoting animal rescue, adoption, fostering and "
        "responsible pet care, told as gentle fictional stories or practical educational tips. "
        f"Avoid repeating these: {existing}. Return ONLY a JSON array of 10 strings."
    )
    topics = gemini_json(prompt, model)
    nxt = max([int(r["id"]) for r in rows] + [0]) + 1
    for i, t in enumerate(topics[:10]):
        rows.append({"id": str(nxt + i), "topic": str(t), "character_description": character,
                     "status": "idea", "video": "", "posted_id": ""})
    write_topics(rows)
    log(f"Queue was empty: added {len(topics[:10])} new topics.")
    return rows


# ----------------------------------------------------------------------------- stock footage (Pixabay / Pexels)
def http_json(url, params, headers=None, what="stock site"):
    for attempt in range(3):
        r = requests.get(url, params=params, headers=headers or {}, timeout=60)
        if r.status_code == 429:
            log(f"  {what} rate limit, waiting 65s")
            time.sleep(65)
            continue
        if r.status_code in (401, 403) or (r.status_code == 400 and "key" in r.text.lower()):
            sys.exit(f"{what} rejected the API key ({r.status_code}): {r.text[:120]}. Check the key secret.")
        if r.status_code == 400:
            return {}
        r.raise_for_status()
        time.sleep(0.8)
        return r.json()
    raise RuntimeError(f"{what} kept rate-limiting.")


class Pixabay:
    name = "Pixabay"

    def __init__(self):
        self.key = os.environ.get("PIXABAY_API_KEY", "").strip()

    def enabled(self):
        return bool(self.key)

    def video(self, query, used):
        data = http_json("https://pixabay.com/api/videos/",
                         {"key": self.key, "q": query[:100], "per_page": 30, "safesearch": "true",
                          "video_type": "film"}, what="Pixabay")
        portrait, landscape = [], []
        for h in data.get("hits", []):
            vid = f"pixabay:{h['id']}"
            if vid in used or not 4 <= h.get("duration", 0) <= 60:
                continue
            opts = [v for v in (h.get("videos") or {}).values()
                    if v.get("url") and v.get("width") and v.get("height")]
            tall = [v for v in opts if v["height"] > v["width"] and min(v["width"], v["height"]) >= 720]
            wide = [v for v in opts if v["height"] >= 1080 and v["height"] >= v["width"] * 0.5
                    and (v.get("size") or 0) <= 90e6]
            if tall:
                f = min(tall, key=lambda v: abs(v["width"] - 1080))
                portrait.append({"id": vid, "url": f["url"], "credit": h.get("user", "")})
            elif wide:  # landscape: take the biggest file we can afford, so the vertical crop stays sharp
                f = max(wide, key=lambda v: v["height"])
                landscape.append({"id": vid, "url": f["url"], "credit": h.get("user", "")})
        found = portrait + landscape
        return found[0] if found else None

    def photo(self, query, used):
        data = http_json("https://pixabay.com/api/",
                         {"key": self.key, "q": query[:100], "image_type": "photo", "orientation": "vertical",
                          "per_page": 20, "safesearch": "true", "min_height": 1280}, what="Pixabay")
        for h in data.get("hits", []):
            vid = f"pixabay:{h['id']}"
            url = h.get("largeImageURL") or h.get("webformatURL")
            if vid not in used and url:
                return {"id": vid, "url": url, "credit": h.get("user", "")}
        return None


class Pexels:
    """Optional: only used when a PEXELS_API_KEY secret exists (Pexels has paused new keys)."""
    name = "Pexels"

    def __init__(self):
        self.key = os.environ.get("PEXELS_API_KEY", "").strip()

    def enabled(self):
        return bool(self.key)

    def _get(self, path, params):
        return http_json(PEXELS + path, params, headers={"Authorization": self.key}, what="Pexels")

    def video(self, query, used):
        for orient in ("portrait", None):
            params = {"query": query, "per_page": 20, "size": "medium"}
            if orient:
                params["orientation"] = orient
            for v in self._get("/v1/videos/search", params).get("videos", []):
                vid = f"pexels:{v['id']}"
                if vid in used or not 4 <= v.get("duration", 0) <= 45:
                    continue
                files = [f for f in v.get("video_files", [])
                         if f.get("file_type") == "video/mp4" and f.get("width") and f.get("height") and f.get("link")]
                good = [f for f in files if min(f["width"], f["height"]) >= 720 and max(f["width"], f["height"]) <= 2600]
                if good:
                    f = min(good, key=lambda f: abs(min(f["width"], f["height"]) - 1080))
                    return {"id": vid, "url": f["link"], "credit": v.get("user", {}).get("name", "")}
        return None

    def photo(self, query, used):
        data = self._get("/v1/search", {"query": query, "per_page": 15, "orientation": "portrait"})
        for p in data.get("photos", []):
            vid = f"pexels:{p['id']}"
            src = p.get("src", {})
            url = src.get("portrait") or src.get("large2x")
            if vid not in used and url:
                return {"id": vid, "url": url, "credit": p.get("photographer", "")}
        return None


class AiImages:
    """Optional upgrade (set IMAGE_SOURCE=ai): AI illustrations from a paid Gemini image model.
    The first picture is sent along as a reference so the animal stays recognisable. If the key cannot
    generate images (e.g. free tier), it switches itself off and stock footage is used instead."""
    VARIANTS = [{"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": "9:16"}},
                {"responseModalities": ["TEXT", "IMAGE"], "imageConfig": {"aspectRatio": "9:16"}},
                {"responseModalities": ["TEXT", "IMAGE"]}]
    OFF = re.compile(r"free.?tier|billing|limit: 0|permission|not available|not enabled|quota", re.I)

    def __init__(self):
        self.on = os.environ.get("IMAGE_SOURCE", "").strip().lower() == "ai"
        self.models, self.variant, self.ref, self.misses = None, None, None, 0

    def _discover(self):
        if os.environ.get("IMAGE_MODEL", "").strip():
            return [m.strip() for m in os.environ["IMAGE_MODEL"].split(",") if m.strip()]
        r = requests.get(f"{GEMINI}/models", headers=gemini_headers(), params={"pageSize": 200}, timeout=60)
        r.raise_for_status()
        names = [m["name"].split("/")[-1] for m in r.json().get("models", [])
                 if "generateContent" in m.get("supportedGenerationMethods", [])]
        skip = ("tts", "imagen", "veo", "live", "audio", "embedding", "pro", "video")
        cands = [n for n in names if "image" in n and not any(x in n for x in skip)]
        return sorted(cands, key=lambda n: (0 if "lite" in n else 1, n))[:3]

    def _call(self, model, prompt):
        parts = [{"text": prompt}]
        if self.ref:
            mime = "image/png" if self.ref.suffix == ".png" else "image/jpeg"
            parts.append({"inline_data": {"mime_type": mime, "data": base64.b64encode(self.ref.read_bytes()).decode()}})
        for cfg in ([self.variant] if self.variant else self.VARIANTS):
            for attempt in range(2):
                r = requests.post(f"{GEMINI}/models/{model}:generateContent", headers=gemini_headers(),
                                  data=json.dumps({"contents": [{"parts": parts}], "generationConfig": cfg}), timeout=180)
                if r.status_code == 404:
                    return None
                if r.status_code == 403 or (r.status_code in (400, 429) and self.OFF.search(r.text)):
                    log(f"  AI images not available on this key ({r.status_code}): {r.text[:140]!r}")
                    return "OFF"
                if r.status_code == 400:
                    break  # this request variant is not accepted; try the next one
                if r.status_code == 429 or r.status_code >= 500:
                    time.sleep(20)
                    continue
                if not r.ok:
                    log(f"  image request failed ({r.status_code}): {r.text[:140]!r}")
                    return None
                for part in r.json().get("candidates", [{}])[0].get("content", {}).get("parts", []):
                    inline = part.get("inlineData") or part.get("inline_data")
                    if inline and inline.get("data"):
                        self.variant = cfg
                        return base64.b64decode(inline["data"])
                log("  model returned no picture for this scene")
                return None
        return None

    def generate(self, visual, path):
        if not self.on:
            return False
        if self.models is None:
            self.models = self._discover()
            log("  AI image models:", self.models or "none found")
        if not self.models:
            self.on = False
            return False
        prompt = f"{visual.strip()} Style: {STYLE}."
        if self.ref:
            prompt = "Draw the same animal character in the same art style as the reference image. " + prompt
        for model in self.models:
            data = self._call(model, prompt)
            if data == "OFF":
                self.on = False
                return False
            if data:
                path.write_bytes(data)
                with Image.open(path) as im:
                    im.load()
                if self.ref is None:
                    self.ref = path
                self.misses = 0
                return True
        self.misses += 1
        if self.misses >= 3:
            log("  AI images keep failing; switching them off for this run")
            self.on = False
        return False


class FreeImages:
    """Optional free image APIs (Cloudflare Workers AI / Hugging Face FLUX) - active only if their keys exist."""

    def __init__(self):
        self.fns, self.misses = [], 0
        if os.environ.get("IMAGE_SOURCE", "").strip().lower() == "svg":
            return
        try:
            sys.path.insert(0, str(ROOT))
            from bakeoff import run_bakeoff as bo
            order = (os.environ.get("FREE_IMAGE_ORDER", "").strip() or "cf-flux-schnell,hf-flux-schnell").split(",")
            for name in order:
                fn = bo.PROVIDERS[name.strip()]()
                if fn:
                    self.fns.append((name.strip(), fn))
        except Exception as e:
            log(f"  free image providers unavailable: {str(e)[:120]}")

    @property
    def on(self):
        return bool(self.fns) and self.misses < 3

    def generate(self, visual, character, path):
        prompt = f"{visual.strip()} Main animal: {character}. Style: {STYLE}."
        for name, fn in self.fns:
            for attempt in range(2):
                try:
                    Image.open(io.BytesIO(fn(prompt))).convert("RGB").save(path)
                    self.misses = 0
                    return True
                except Exception as e:
                    log(f"  {name} failed: {str(e)[:140]}")
                    time.sleep(4)
        self.misses += 1
        return False


class SvgArt:
    """Free illustration mode: Gemini's free text model DRAWS each scene as an SVG picture. The puppy is drawn once
    and re-used in every scene, so it always looks the same. Rendered to PNG with rsvg-convert."""

    def __init__(self, models):
        self.models, self.puppy = models, None

    @staticmethod
    def _extract(text):
        text = re.sub(r"^```(?:svg|xml)?|```$", "", text.strip(), flags=re.M).strip()
        m = re.search(r"<svg[\s\S]*</svg>", text) or re.search(r"<g[\s\S]*</g>", text)
        return m.group(0) if m else ""

    @staticmethod
    def _render(svg, png):
        src = png.with_suffix(".svg")
        src.write_text(svg, encoding="utf-8")
        r = subprocess.run(["rsvg-convert", "-w", str(W), "-h", str(H), "-b", "white", "-o", str(png), str(src)],
                           capture_output=True, text=True)
        if r.returncode != 0 or not png.exists():
            raise RuntimeError((r.stderr or "render failed").strip()[:200])

    @staticmethod
    def _wrap(inner, defs=""):
        return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
                f'width="{W}" height="{H}" viewBox="0 0 {W} {H}">{defs}{inner}</svg>')

    def make_puppy(self, character, folder):
        prompt = (
            "You are an illustrator drawing a children's storybook animal character as SVG.\n"
            f"CHARACTER: {character}\n"
            "Draw ONLY this one animal as a single SVG group: <g id=\"biscuit\"> ... </g> (keep that id). Rules:\n"
            "- Coordinate box 0..500 wide and 0..500 tall, the animal in a natural, friendly three-quarter pose facing "
            "right (sitting, standing or perched, as suits its kind), feet or base resting at y=470, centred horizontally.\n"
            "- Build it from layered, smooth paths and ellipses: body, round head, ears, muzzle or beak with nose, two big "
            "dark glossy eyes with small white highlights, tail, paws or hooves or feet, and every marking, accessory and "
            "colour named in the CHARACTER text. Add soft fur or feather tufts and a lighter belly patch with a few darker "
            "scruffy strokes.\n"
            "- Watercolor look: flat fills with gentle linearGradients using the CHARACTER's own colours plus a darker "
            "shade of each for shadows, thin darker outlines (stroke-width 3, rounded joins), no pure black.\n"
            "- Anatomically correct and true to life for this kind of animal: realistic body proportions, right number of legs, "
            "ears, eyes and tail; animated painterly look but never a distorted or exaggerated cartoon.\n"
            "- No text, no <image>, no external references, no <script>. Use unique gradient ids starting with 'bg'.\n"
            "Return ONLY the <g id=\"biscuit\">...</g> markup, nothing else.")
        for attempt in range(3):
            try:
                g = self._extract(gemini_text(prompt, self.models, json_mode=False, temperature=0.6, fast=True))
                if '<g' not in g or 'id="biscuit"' not in g.replace("'", '"'):
                    raise ValueError("no biscuit group")
                self._render(self._wrap(f'<rect width="{W}" height="{H}" fill="#f6e7c8"/>'
                                        f'<g transform="translate(290 700) scale(1.0)">{g}</g>'), folder / "puppy_test.png")
                self.puppy = g
                log("  drew the puppy character (re-used in every scene)")
                return True
            except Exception as e:
                log(f"  puppy drawing attempt {attempt + 1} failed: {str(e)[:160]}")
        return False

    def batch(self, script, folder, idxs, workers=3):
        """Draw all scenes at the same time (3 at once) so a whole reel takes minutes, not half an hour."""
        from concurrent.futures import ThreadPoolExecutor
        def one(i):
            path = folder / f"source{i + 1}.png"
            return i, self.generate(script["scenes"][i]["visual"], script["scenes"][i]["narration"], path)
        with ThreadPoolExecutor(max_workers=workers) as ex:
            return {i for i, ok in ex.map(one, idxs) if ok}

    def generate(self, visual, narration, path):
        if self.puppy is None:
            return False
        prompt = (
            "You are an illustrator making ONE vertical scene of a children's watercolor storybook as a single SVG.\n"
            f"SCENE BRIEF (draw exactly this): {visual}\n"
            f"NARRATION BEING SPOKEN: {narration}\n\n"
            f"CANVAS: <svg xmlns=\"http://www.w3.org/2000/svg\" xmlns:xlink=\"http://www.w3.org/1999/xlink\" width=\"{W}\" "
            f"height=\"{H}\" viewBox=\"0 0 {W} {H}\">.\n"
            "COMPOSITION: paint in layers from back to front: sky or wall gradient, distant shapes (buildings, trees, "
            "windows, hills), mid-ground props that tell the story, ground or floor, foreground details. Put the main "
            "action in the upper two thirds (y between 250 and 1300). Keep y > 1330 calm (soft ground, floor or "
            "grass) because captions are placed there.\n"
            "THE ANIMAL: do NOT draw the main animal. It already exists. Place it with exactly one element like "
            "<use xlink:href=\"#biscuit\" transform=\"translate(X Y) scale(S)\"/> where the puppy box is 500x500 "
            "units (so S=1 is 500px wide, S=0.7 is 350px). Use S between 0.6 and 1.4. To mirror it use "
            "transform=\"translate(X+500*S Y) scale(-S S)\". Put its feet on the ground of your scene. Skip it "
            "only if the brief has no animal.\n"
            "PEOPLE: simple rounded figures made of ellipses and paths, soft faces with tiny dot eyes and a smile, or "
            "seen from behind; warm natural skin tones; clothing in muted colours.\n"
            "FAITHFUL: animated storybook rendering but TRUE TO LIFE - real proportions and anatomy, recognisable people, animals "
            "and objects exactly as they are in reality, never distorted, melted or cartoonishly exaggerated.\n"
            "STYLE: soft watercolor storybook, warm light, gentle muted palette, soft gradients, a few translucent "
            "overlapping shapes for atmosphere (rain streaks, light rays, flowers, leaves), subtle texture with "
            "feTurbulence-free simple shapes only. No black fills; use deep browns or navy instead.\n"
            "STRICT: valid XML, no text elements, no <image>, no <script>, no filters other than feGaussianBlur, "
            "no external links, every tag closed. Return ONLY the complete <svg>...</svg>.")
        for attempt in range(3):
            try:
                svg = self._extract(gemini_text(prompt, self.models, json_mode=False, temperature=0.7, fast=True))
                if not svg.startswith("<svg"):
                    raise ValueError("no <svg> in answer")
                body = re.sub(r"^<svg\b[^>]*>", "", svg, count=1)   # drop Gemini's own root tag
                body = body.rsplit("</svg>", 1)[0]
                body = re.sub(r'(?<![:\w])href=', 'xlink:href=', body)  # <use href> -> xlink:href for old renderers
                svg = self._wrap(body, f"<defs>{self.puppy}</defs>")
                if "<text" in svg or "<image" in svg or "<script" in svg:
                    raise ValueError("forbidden element")
                self._render(svg, path)
                return True
            except Exception as e:
                log(f"  drawing attempt {attempt + 1} failed: {str(e)[:160]}")
        return False


def download(url, path):
    with requests.get(url, stream=True, timeout=(30, 300)) as r:
        r.raise_for_status()
        with open(path, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)


def make_card(text, path):
    """Last-resort picture if no stock footage is found: a soft warm gradient."""
    arr = np.zeros((H, W, 3), dtype=np.uint8)
    top, bottom = np.array([255, 224, 190]), np.array([238, 150, 120])
    for c in range(3):
        arr[:, :, c] = np.linspace(top[c], bottom[c], H)[:, None]
    Image.fromarray(arr).save(path, quality=92)


def fetch_footage(script, folder, character=""):
    """Pictures for each scene. Order per scene: paid Gemini image (only if IMAGE_SOURCE=ai, or tried once when there
    is no stock key) -> free image APIs (Cloudflare/Hugging Face, if keys exist) -> Gemini-drawn illustration (free)
    -> stock footage (if a key exists) -> plain card."""
    providers = [p for p in (Pexels(), Pixabay()) if p.enabled()]
    mode = os.environ.get("IMAGE_SOURCE", "").strip().lower()      # "", "ai" (paid Gemini images), "svg" (force drawings)
    ai = AiImages()
    if mode == "svg":
        ai.on = False
    elif not providers and not ai.on:
        ai.on = True        # try Gemini images once; without image quota it switches itself off
    free = FreeImages()
    use_svg = mode == "svg" or not providers
    svg = None
    if use_svg:
        svg = SvgArt(pick_model())
        if not svg.make_puppy(character or "a small golden-brown puppy", folder):
            svg = None
    log("  footage sources:", ", ".join(p.name for p in providers) or "none", "| Gemini images:", "on" if ai.on else "off",
        "| free image APIs:", ", ".join(n for n, _ in free.fns) or "off", "| Gemini drawings:", "on" if svg else "off")
    n = len(script["scenes"])
    media = [None] * n
    for i, sc in enumerate(script["scenes"]):                  # pass 1: image APIs (fast)
        ipath = folder / f"source{i + 1}.png"
        if ai.on and ai.generate(sc["visual"], ipath):
            log(f"  scene {i + 1}: Gemini image")
            media[i] = {"kind": "photo", "path": ipath, "credit": "", "source": "AI image"}
        elif mode != "svg" and free.on and free.generate(sc["visual"], character, ipath):
            log(f"  scene {i + 1}: free AI image")
            media[i] = {"kind": "photo", "path": ipath, "credit": "", "source": "AI image"}
    if svg:                                                     # pass 2: drawings for what is still missing, in parallel
        todo = [i for i in range(n) if media[i] is None]
        if todo:
            log(f"  drawing {len(todo)} scene(s) with Gemini (3 at a time)...")
            for i in svg.batch(script, folder, todo):
                log(f"  scene {i + 1}: Gemini-drawn illustration")
                media[i] = {"kind": "photo", "path": folder / f"source{i + 1}.png", "credit": "", "source": "AI image"}
    used = set()
    for i, sc in enumerate(script["scenes"]):                  # pass 3: stock footage / plain card
        if media[i] is not None:
            continue
        queries = [sc["search"], sc["fallback_search"]]
        item, kind, source = None, None, None
        for q in queries:
            for p in providers:
                item = p.video(q, used)
                if item:
                    kind, source = "video", p.name
                    log(f"  scene {i + 1}: {source} video for {q!r}")
                    break
            if item:
                break
        if not item:
            for q in queries:
                for p in providers:
                    item = p.photo(q, used)
                    if item:
                        kind, source = "photo", p.name
                        log(f"  scene {i + 1}: {source} photo for {q!r} (no video found)")
                        break
                if item:
                    break
        if item:
            path = folder / f"source{i + 1}.{'mp4' if kind == 'video' else 'jpg'}"
            download(item["url"], path)
            used.add(item["id"])
            media[i] = {"kind": kind, "path": path, "credit": item["credit"], "source": source}
        else:
            log(f"  scene {i + 1}: nothing found for {queries}, using a plain background")
            path = folder / f"source{i + 1}.jpg"
            make_card(sc["narration"], path)
            media[i] = {"kind": "photo", "path": path, "credit": "", "source": ""}
    return media


# ----------------------------------------------------------------------------- voice
def voice_candidates():
    import edge_tts
    wanted = [os.environ.get("TTS_VOICE", "").strip(), "en-US-AvaMultilingualNeural",
              "en-US-EmmaMultilingualNeural", "en-IN-NeerjaNeural", "en-US-JennyNeural", "en-US-AriaNeural"]
    try:
        available = {v["ShortName"] for v in asyncio.run(edge_tts.list_voices())}
    except Exception as e:
        log(f"  could not list voices ({e}); trying defaults")
        available = set()
    picked = []
    for v in wanted:
        if v and v not in picked and (not available or v in available):
            picked.append(v)
    return picked or ["en-US-JennyNeural"]


def make_scene_voices(script, folder):
    """One audio file per scene, so every picture and caption changes exactly when its line is spoken."""
    import edge_tts
    rate = os.environ.get("TTS_RATE", "").strip() or "-6%"
    voices = voice_candidates()
    log("  voices to try:", ", ".join(voices))
    chosen, paths = None, []
    for i, sc in enumerate(script["scenes"]):
        p = folder / f"voice{i + 1}.mp3"
        order = ([chosen] if chosen else []) + [v for v in voices if v != chosen]
        done = False
        for v in order:
            for attempt in range(2):
                try:
                    asyncio.run(edge_tts.Communicate(sc["narration"], v, rate=rate).save(str(p)))
                    if p.exists() and p.stat().st_size > 1500:
                        chosen, done = v, True
                        break
                except Exception as e:
                    log(f"  voice {v} failed on scene {i + 1}: {e}")
                time.sleep(3)
            if done:
                break
        if not done:
            raise RuntimeError("Text-to-speech failed with every voice.")
        paths.append(p)
    log("  voice used:", chosen)
    return paths


def duration(path):
    out = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                   "-of", "default=nw=1:nk=1", str(path)], text=True)
    return float(out.strip())


# ----------------------------------------------------------------------------- music
def reverb(x, rng, wet=0.3, rt=1.8):
    ir_len = int(rt * SR)
    tt = np.arange(ir_len) / SR
    ir = rng.standard_normal((ir_len, 2)) * np.exp(-tt / 0.5)[:, None]
    kernel = np.ones(40) / 40  # darken the tail
    for c in range(2):
        ir[:, c] = np.convolve(ir[:, c], kernel, mode="same")
    ir /= np.sqrt((ir ** 2).sum(axis=0)) + 1e-9
    nfft = 1 << int(np.ceil(np.log2(len(x) + ir_len)))
    out = np.zeros_like(x)
    for c in range(2):
        y = np.fft.irfft(np.fft.rfft(x[:, c], nfft) * np.fft.rfft(ir[:, c], nfft), nfft)[:len(x)]
        out[:, c] = y
    return (1 - wet) * x + wet * 0.6 * out


def synth_music(total_s, seed, path):
    """Soothing royalty-free track made from scratch: warm slow chords plus a soft music-box melody."""
    rng = np.random.default_rng(seed)
    n = int((total_s + 1.0) * SR)
    chords = [  # C, Am, F, G: slow, gentle, always resolves
        ([130.81, 164.81, 196.00, 261.63], [659.25, 783.99, 1046.5, 587.33]),
        ([110.00, 164.81, 220.00, 261.63], [659.25, 880.00, 1046.5, 587.33]),
        ([87.31, 174.61, 220.00, 261.63], [880.00, 1046.5, 783.99, 698.46]),
        ([98.00, 146.83, 196.00, 246.94], [587.33, 783.99, 987.77, 880.00]),
    ]
    chord_len, overlap = 6.0, 2.0
    pad = np.zeros(n)
    pluck = np.zeros((n, 2))
    start, k = 0.0, int(rng.integers(0, 4))
    while start < total_s + 1.0:
        notes, melody = chords[k % 4]
        k += 1
        s0 = int(start * SR)
        L = int((chord_len + overlap) * SR)
        tt = np.arange(L) / SR
        env = np.clip(np.minimum(tt / 1.8, (L / SR - tt) / overlap), 0, 1)
        env = env * env * (3 - 2 * env)  # smooth S-curve
        seg = np.zeros(L)
        for f in notes:
            for det in (-0.0015, 0.0, 0.0015):
                seg += np.sin(2 * np.pi * f * (1 + det) * tt + rng.uniform(0, 6.28))
            seg += 0.25 * np.sin(2 * np.pi * 2 * f * tt)
        seg *= env / (len(notes) * 3)
        end = min(n, s0 + L)
        pad[s0:end] += seg[:end - s0]
        # music-box notes over this chord
        t_note = start + float(rng.uniform(0.3, 0.9))
        while t_note < start + chord_len:
            if rng.random() > 0.22:
                f = float(rng.choice(melody))
                dur = 2.4
                m = np.arange(int(dur * SR)) / SR
                a = np.exp(-m / 0.55) * np.minimum(m / 0.006, 1.0)
                tone = (np.sin(2 * np.pi * f * m) + 0.30 * np.sin(2 * np.pi * 2 * f * m)
                        + 0.10 * np.sin(2 * np.pi * 3 * f * m)) * a * 0.55
                pan = float(rng.uniform(0.25, 0.75))
                i0 = int(t_note * SR)
                i1 = min(n, i0 + len(tone))
                if i1 > i0:
                    pluck[i0:i1, 0] += tone[:i1 - i0] * (1 - pan)
                    pluck[i0:i1, 1] += tone[:i1 - i0] * pan
            t_note += float(rng.choice([0.75, 0.75, 1.5, 1.125]))
        start += chord_len
    shift = int(0.012 * SR)  # tiny stereo offset for width
    stereo = np.stack([pad, np.concatenate([np.zeros(shift), pad[:-shift]])], axis=1) * 0.9 + pluck
    stereo = reverb(stereo, rng)
    peak = float(np.max(np.abs(stereo))) or 1.0
    stereo = stereo / peak * 0.6
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((stereo * 32767).astype("<i2").tobytes())


# ----------------------------------------------------------------------------- frames
def load_font(size):
    cands = [os.environ.get("FONT_PATH", ""),
             "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
             "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
             "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
             "/usr/share/fonts/opentype/inter/InterDisplay-Bold.otf",
             "/usr/share/fonts/truetype/google-fonts/ofl/opensans/OpenSans[wdth,wght].ttf"]
    for c in cands:
        if c and Path(c).exists():
            return ImageFont.truetype(c, size)
    return ImageFont.load_default(size)


def wrap(text, font, draw, max_w):
    lines, cur = [], ""
    for word in text.split():
        trial = (cur + " " + word).strip()
        if draw.textlength(trial, font=font) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def chunk_png(text, path):
    """Transparent full-frame PNG with one short, bold subtitle chunk in the lower-middle."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    font = load_font(96)
    lines = wrap(text.upper(), font, d, W - 150)
    lh = int(font.size * 1.18)
    y0 = 1230 - (len(lines) * lh) // 2
    for i, ln in enumerate(lines):
        x = (W - d.textlength(ln, font=font)) / 2
        y = y0 + i * lh
        d.text((x + 4, y + 6), ln, font=font, fill=(0, 0, 0, 150), stroke_width=8, stroke_fill=(0, 0, 0, 150))  # soft shadow
        d.text((x, y), ln, font=font, fill=(255, 255, 255, 255), stroke_width=7, stroke_fill=(20, 20, 20, 255))
    img.save(path)


def chunk_words(text, max_words=3):
    chunks, cur = [], []
    for w in text.split():
        cur.append(w)
        if len(cur) >= max_words or re.search(r"[.,!?;:]$", w):
            chunks.append(" ".join(cur))
            cur = []
    if cur:
        if chunks and len(cur) == 1 and len(chunks[-1].split()) < max_words:
            chunks[-1] += " " + cur[0]
        else:
            chunks.append(" ".join(cur))
    return chunks


def chunk_times(chunks, start, spoken):
    """Spread subtitle chunks over the spoken part of the scene in proportion to their length."""
    weights = [len(c) + (4 if re.search(r"[.,!?;:]$", c) else 0) for c in chunks]
    tot, t, out = sum(weights), start, []
    for c, wgt in zip(chunks, weights):
        d = spoken * wgt / tot
        out.append((c, t, t + d))
        t += d
    out[-1] = (out[-1][0], out[-1][1], out[-1][2] + 0.25)
    return out


def cover_resize(src, dst):
    with Image.open(src) as im:
        im = im.convert("RGB")
        scale = max(W / im.width, H / im.height)
        im = im.resize((round(im.width * scale), round(im.height * scale)), Image.LANCZOS)
        left, top = (im.width - W) // 2, (im.height - H) // 2
        im.crop((left, top, left + W, top + H)).save(dst, quality=95)


MOTIONS = [
    ("min(1+0.14*on/{n},1.14)", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"),
    ("1.14-0.14*on/{n}", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"),
    ("1.12", "(iw-iw/zoom)*on/{n}", "ih/2-(ih/zoom/2)"),
    ("1.12", "(iw-iw/zoom)*(1-on/{n})", "ih/2-(ih/zoom/2)"),
]


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg failed:\n" + r.stderr[-1500:])


def build_clip(i, media, timed, nframes, out, work):
    """One scene: real footage (or a slow-moving photo) graded, with speech-timed subtitle chunks on top."""
    dur = nframes / FPS
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    if media["kind"] == "video":
        cmd += ["-stream_loop", "-1", "-i", str(media["path"])]
        bg = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},setsar=1,"
              f"{GRADE}[b0]")
    else:
        base = work / f"base{i}.jpg"
        cover_resize(media["path"], base)
        cmd += ["-i", str(base)]
        z, x, y = (m.replace("{n}", str(nframes)) for m in MOTIONS[i % len(MOTIONS)])
        bg = (f"[0:v]scale=1620:2880,zoompan=z='{z}':x='{x}':y='{y}':d={nframes}:s={W}x{H}:fps={FPS},"
              f"setsar=1,{GRADE}[b0]")
    chain, prev = [bg], "b0"
    for k, (text, s, e) in enumerate(timed):
        p = work / f"cap{i}_{k}.png"
        chunk_png(text, p)
        cmd += ["-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.3f}", "-i", str(p)]
        chain.append(f"[{prev}][{k + 1}:v]overlay=0:0:enable='between(t,{s:.3f},{e:.3f})'[b{k + 1}]")
        prev = f"b{k + 1}"
    chain.append(f"[{prev}]format=yuv420p[o]")
    cmd += ["-filter_complex", ";".join(chain), "-map", "[o]", "-frames:v", str(nframes),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-an", str(out)]
    run(cmd)


def assemble(media, narrations, voice_paths, out_path, work, seed=1):
    n = len(media)
    lead = [0.6] + [0.35] * (n - 1)          # silence before each line (lets the dissolve finish first)
    tail = [0.45] * (n - 1) + [1.8]          # breathing space after each line, longer ending for the music
    ov = 0.3                                  # dissolve between scenes
    spoken = [duration(p) for p in voice_paths]
    length = [lead[i] + spoken[i] + tail[i] for i in range(n)]
    bounds = [0.0]
    for L in length:
        bounds.append(bounds[-1] + L)
    total = bounds[-1]

    clips = []
    for i in range(n):
        timed = chunk_times(chunk_words(narrations[i]), lead[i], spoken[i])
        clip = work / f"clip{i}.mp4"
        build_clip(i, media[i], timed, round((length[i] + ov) * FPS), clip, work)
        clips.append(clip)

    # join the scenes with soft dissolves, fade in at the start and out at the end
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    for c in clips:
        cmd += ["-i", str(c)]
    parts, cur = [], "[0:v]"
    for j in range(1, n):
        parts.append(f"{cur}[{j}:v]xfade=transition=fade:duration={ov}:offset={bounds[j]:.3f}[x{j}]")
        cur = f"[x{j}]"
    parts.append(f"{cur}fade=t=out:st={total - 0.6:.3f}:d=0.6,format=yuv420p[v]")
    silent = work / "silent.mp4"
    cmd += ["-filter_complex", ";".join(parts), "-map", "[v]", "-t", f"{total:.3f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", str(silent)]
    run(cmd)

    # narration track: each line placed at the start of its scene
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    parts = []
    for i, p in enumerate(voice_paths):
        cmd += ["-i", str(p)]
        parts.append(f"[{i}:a]aresample={SR},aformat=sample_fmts=fltp:channel_layouts=mono,"
                     f"adelay={int(lead[i] * 1000)}:all=1,apad=whole_dur={length[i]:.3f},"
                     f"atrim=0:{length[i]:.3f}[a{i}]")
    fc = ";".join(parts) + ";" + "".join(f"[a{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[narr]"
    narration = work / "narration.wav"
    cmd += ["-filter_complex", fc, "-map", "[narr]", str(narration)]
    run(cmd)

    # soothing background music, ducked under the voice
    music = work / "music.wav"
    synth_music(total, seed, music)
    mix = ("[1:a]loudnorm=I=-16:TP=-1.5:LRA=7,aresample=44100,aformat=channel_layouts=stereo,asplit=2[v1][v2];"
           f"[2:a]volume=0.34,afade=t=in:st=0:d=2,afade=t=out:st={max(total - 3.0, 0):.2f}:d=3[m];"
           "[m][v2]sidechaincompress=threshold=0.04:ratio=2.5:attack=60:release=800[md];"
           "[v1][md]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,alimiter=limit=0.95[a]")
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(silent), "-i", str(narration), "-i", str(music),
         "-filter_complex", mix, "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
         "-t", f"{total:.2f}", "-movflags", "+faststart", str(out_path)])
    return total


def credit_line(media):
    by = {}
    for m in media:
        if m.get("credit"):
            names = by.setdefault(m.get("source") or "Stock footage", [])
            if m["credit"] not in names:
                names.append(m["credit"])
    parts = [f"{src} ({', '.join(n)}) - {src.lower().replace(' ', '')}.com" for src, n in by.items()]
    return ("Footage: " + "; ".join(parts)) if parts else ""


# ----------------------------------------------------------------------------- commands
def make_cover(script, media, folder):
    """Thumbnail 1080x1920: the most striking scene, richer colour, dark scrim, big hook title, small badges.
    All text sits in the centre 3:4 band so it also looks right in Instagram's profile grid crop."""
    from PIL import ImageEnhance, ImageFilter
    idx = min(max(int(script.get("cover_scene", 3)), 1), len(media)) - 1
    m = media[idx]
    src = m["path"]
    if m["kind"] == "video":
        frame = folder / "cover_frame.jpg"
        run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "1.0", "-i", str(src), "-frames:v", "1", str(frame)])
        src = frame
    tmp = folder / "cover_base.jpg"
    cover_resize(src, tmp)
    img = Image.open(tmp).convert("RGB").resize((W, H))
    img = ImageEnhance.Color(img).enhance(1.18)
    img = ImageEnhance.Contrast(img).enhance(1.08)
    # vignette + bottom scrim for readable text
    arr = np.asarray(img).astype(np.float32)
    yy, xx = np.mgrid[0:H, 0:W]
    vig = 1.0 - 0.35 * (((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2) / 2
    scrim = 1.0 - 0.62 * np.clip((yy - H * 0.38) / (H * 0.42), 0, 1) ** 1.2
    arr = np.clip(arr * vig[..., None] * scrim[..., None], 0, 255).astype(np.uint8)
    img = Image.fromarray(arr).convert("RGBA")
    d = ImageDraw.Draw(img)
    title = re.sub(r"[^\w\s'?!,.-]", "", script.get("cover_title") or "WATCH THIS RESCUE").upper()
    size = 124
    while size > 70:
        font = load_font(size)
        lines = wrap(title, font, d, W - 170)
        if len(lines) <= 4:
            break
        size -= 8
    lh = int(size * 1.16)
    y0 = 1230 - (len(lines) * lh) // 2
    for i, ln in enumerate(lines):
        x = (W - d.textlength(ln, font=font)) / 2
        y = y0 + i * lh
        d.text((x + 5, y + 8), ln, font=font, fill=(0, 0, 0, 170), stroke_width=12, stroke_fill=(0, 0, 0, 170))
        col = (255, 214, 64, 255) if i % 2 == 1 or len(lines) == 1 else (255, 255, 255, 255)
        d.text((x, y), ln, font=font, fill=col, stroke_width=10, stroke_fill=(25, 15, 10, 255))
    def pill(text, cy, fill, ink, fsize=44):
        f = load_font(fsize)
        tw = d.textlength(text, font=f)
        x0, x1 = (W - tw) / 2 - 36, (W + tw) / 2 + 36
        d.rounded_rectangle((x0, cy - fsize * 0.95, x1, cy + fsize * 0.95), radius=int(fsize), fill=fill)
        d.text(((W - tw) / 2, cy - fsize * 0.62), text, font=f, fill=ink)
    pill("RESCUE STORY", 330, (214, 40, 57, 255), (255, 255, 255, 255))
    pill("WATCH TILL THE END", 1560, (255, 214, 64, 255), (30, 20, 10, 255), 40)
    out = folder / "cover.jpg"
    img.convert("RGB").save(out, quality=92)
    return out


def set_output(**kv):
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            for k, v in kv.items():
                f.write(f"{k}={v}\n")


def cmd_make():
    import stories
    model = pick_model()
    log("Models:", model)
    rows = read_topics()
    today = stories.today_ist()
    posting = bool(os.environ.get("IG_ACCESS_TOKEN", "").strip())
    done = [r for r in rows if r.get("date") == today and r["status"].strip() in (("posted",) if posting else ("made", "posted"))]
    if done and os.environ.get("FORCE_NEW") != "1":
        log(f"Today's reel ({today}) is already done: {done[0]['topic']}. Nothing to do.")
        set_output(skip="true")
        return
    if posting and os.environ.get("SKIP_PREFLIGHT") != "1":   # do not burn 15 minutes building a reel Instagram will refuse
        root, uid = ig_root(os.environ["IG_ACCESS_TOKEN"].strip(), os.environ.get("IG_USER_ID", "").strip())
        try:
            pr = requests.get(f"{root}{uid}", params={"fields": "id", "access_token": os.environ["IG_ACCESS_TOKEN"].strip()}, timeout=45)
            bad = pr.status_code != 200 and any(k in pr.text.replace(" ", "") for k in ('"code":200', '"code":190', '"code":10', "5258005"))
        except requests.exceptions.RequestException:
            bad, pr = False, None
        if bad:
            msg = f"Instagram is refusing this app/token right now: {pr.text[:220]}"
            log(msg)
            (OUT / "latest").mkdir(parents=True, exist_ok=True)
            (OUT / "latest" / "blocked.txt").write_text(msg)
            set_output(skip="true", blocked="true")
            sys.exit("No reel made: " + msg)
    todo = [r for r in rows if r["status"].strip() == "idea"]
    if not todo:   # today's story was made but not posted yet (post failed or run died): redo THAT story, never a new one
        todo = [r for r in rows if r.get("date") == today and r["status"].strip() == "made"][:1]
    if not todo:   # a brand-new, never-repeated story every day
        story = stories.pick_story(
            rows, lambda prompt, m=None: gemini_json(prompt, model),
            lambda prompt, tools=None: gemini_text(prompt, model[:2], json_mode=False, tools=tools, attempts=1, timeout=60), log)
        nid = max([int(r["id"]) for r in rows if str(r["id"]).isdigit()] + [0]) + 1
        rows.append({"id": str(nid), "status": "idea", "video": "", "posted_id": "", "date": "", **story})
        write_topics(rows)
        todo = [rows[-1]]
    row = todo[0]
    log(f"Topic {row['id']}: {row['topic']}  (source: {row.get('source') or 'invented'})")
    folder = OUT / row["id"]
    folder.mkdir(parents=True, exist_ok=True)

    script = write_script(row["topic"], row["character_description"], model, row.get("seed", ""), row.get("source", ""))
    for i, sc in enumerate(script["scenes"], 1):
        log(f"  scene {i}: {sc['narration']}   [search: {sc['search']}]")
    media = fetch_footage(script, folder, row["character_description"])
    voices = make_scene_voices(script, folder)
    video = folder / "reel.mp4"
    total = assemble(media, [s["narration"] for s in script["scenes"]], voices, video, folder,
                     seed=int(row["id"]) if row["id"].isdigit() else 1)

    credit = credit_line(media)
    if any(m.get("source") == "AI image" for m in media):  # pictures are AI too, say so accurately
        script["caption"] = re.sub(r"AI-narrated story", "AI-generated story", script["caption"], flags=re.I)
    inspired = (f"Inspired by a news report ({row['source']})." if row.get("source") else "")
    caption = (script["caption"].strip() + ("\n\n" + inspired if inspired else "") + ("\n\n" + credit if credit else "")
               + "\n\n" + " ".join(script["hashtags"]))
    script["footage"] = [{"kind": m["kind"], "credit": m["credit"]} for m in media]
    (folder / "script.json").write_text(json.dumps(script, indent=2, ensure_ascii=False))
    latest = OUT / "latest"
    latest.mkdir(parents=True, exist_ok=True)
    stamp = int(time.time())
    media_name = f"reel-{row['id']}-{stamp}.mp4"
    cover_name = ""
    try:
        (latest / "cover.jpg").write_bytes(make_cover(script, media, folder).read_bytes())
        cover_name = f"cover-{row['id']}-{stamp}.jpg"
        log("  thumbnail made:", script.get("cover_title"))
    except Exception as e:
        log(f"  thumbnail failed ({str(e)[:140]}); Instagram will use a frame from the video")
    (latest / "reel.mp4").write_bytes(video.read_bytes())
    (latest / "script.json").write_text(json.dumps(script, indent=2, ensure_ascii=False))
    (latest / "meta.json").write_text(json.dumps({"id": row["id"], "caption": caption, "media_name": media_name,
                                                 "cover_name": cover_name, "topic": row["topic"], "source": row.get("source", "")}))
    row["status"], row["video"], row["date"] = "made", str(video.relative_to(ROOT)), today
    write_topics(rows)
    set_output(media_name=media_name, cover_name=cover_name, skip="false")
    log(f"Done: {video}  ({total:.1f}s)")


def cmd_post():
    meta = json.loads((OUT / "latest" / "meta.json").read_text())
    uid, token, base = (os.environ.get(k, "").strip() for k in ("IG_USER_ID", "IG_ACCESS_TOKEN", "MEDIA_BASE_URL"))
    uid = uid or "me"
    if not (token and base):
        log("Instagram secrets not set: skipping post (video is available as a build artifact).")
        return
    video_url = f"{base.rstrip('/')}/{meta['media_name']}"
    for _ in range(24):  # wait until the public URL actually serves the file
        if requests.head(video_url, timeout=30, allow_redirects=True).status_code == 200:
            break
        time.sleep(5)
    else:
        sys.exit(f"Video not reachable at {video_url}")
    ver = os.environ.get("IG_GRAPH_VERSION", "")
    # Instagram-Login tokens (start with "IG") use graph.instagram.com; Unified/Facebook-Login tokens (start with "EAA") graph.facebook.com
    host = os.environ.get("IG_API_HOST", "").strip() or ("graph.instagram.com" if token.startswith("IG") else "graph.facebook.com")
    if uid == "me" and host == "graph.facebook.com":
        sys.exit("With a Unified/Facebook-Login token you must set the IG_USER_ID secret (your Instagram account ID).")
    log(f"  posting via {host}")
    root = f"https://{host}/{ver + '/' if ver else ''}"
    api = f"{root}{uid}"
    data = {"media_type": "REELS", "video_url": video_url, "caption": meta["caption"], "access_token": token}
    if meta.get("cover_name"):
        cover_url = f"{base.rstrip('/')}/{meta['cover_name']}"
        for _ in range(12):
            if requests.head(cover_url, timeout=30, allow_redirects=True).status_code == 200:
                data["cover_url"] = cover_url
                break
            time.sleep(5)
        else:
            log("  cover image not reachable; using a frame from the video")
    if "cover_url" not in data:
        data["thumb_offset"] = 2000   # a frame 2 s in (never the first frame)
    r = requests.post(f"{api}/media", data=data, timeout=120)
    if not r.ok:
        sys.exit(f"Create container failed: {r.text}")
    cid = r.json()["id"]
    for _ in range(40):  # up to ~7 minutes of processing
        s = requests.get(f"{root}{cid}",
                         params={"fields": "status_code,status", "access_token": token}, timeout=60).json()
        if s.get("status_code") == "FINISHED":
            break
        if s.get("status_code") in ("ERROR", "EXPIRED"):
            sys.exit(f"Instagram processing failed: {s}")
        time.sleep(10)
    else:
        sys.exit("Instagram processing timed out.")
    p = requests.post(f"{api}/media_publish", data={"creation_id": cid, "access_token": token}, timeout=120)
    if not p.ok:
        sys.exit(f"Publish failed: {p.text}")
    rows = read_topics()
    for row in rows:
        if row["id"] == meta["id"]:
            row["status"], row["posted_id"] = "posted", p.json().get("id", "")
    write_topics(rows)
    permalink = ""
    try:
        permalink = requests.get(f"{root}{p.json().get('id')}", params={"fields": "permalink", "access_token": token},
                                 timeout=60).json().get("permalink", "")
    except Exception:
        pass
    (OUT / "latest" / "post.json").write_text(json.dumps({"media_id": p.json().get("id"), "permalink": permalink}))
    log("Posted. Media id:", p.json().get("id"), permalink)


def ig_root(token, uid):
    ver = os.environ.get("IG_GRAPH_VERSION", "")
    host = os.environ.get("IG_API_HOST", "").strip() or ("graph.instagram.com" if token.startswith("IG") else "graph.facebook.com")
    return f"https://{host}/{ver + '/' if ver else ''}", uid or "me"


def cmd_stats():
    """Record followers + per-reel insights (reach, shares, saves...) so the channel's growth is tracked and the next
    stories can lean towards what works. Never fails the run."""
    import datetime
    token = os.environ.get("IG_ACCESS_TOKEN", "").strip()
    if not token:
        log("No Instagram token: skipping stats.")
        return
    root, uid = ig_root(token, os.environ.get("IG_USER_ID", "").strip())
    out = {"date": datetime.date.today().isoformat(), "ok": False, "notes": []}
    hist0 = ROOT / "metrics.csv"
    if os.environ.get("FORCE_STATS") != "1" and hist0.exists() and any(
            l.startswith(out["date"] + ",") for l in hist0.read_text().splitlines()):
        log("Stats were already collected today; not calling Instagram again.")   # at most one stats pass per day
        return
    r = requests.get(f"{root}{uid}", params={"fields": "username,followers_count,media_count", "access_token": token}, timeout=60)
    if r.ok:
        d = r.json()
        out.update(ok=True, followers=d.get("followers_count"), media_count=d.get("media_count"), username=d.get("username"))
    else:
        msg = r.text[:200]
        out["notes"].append("Instagram rejected the token (expired or revoked): create a new one." if '"code":190' in r.text.replace(" ", "")
                            else f"Could not read account stats: {msg}")
    try:   # which permissions does the saved token really have? (names only, never the token)
        pr = requests.get(f"{root}me/permissions", params={"access_token": token}, timeout=60)
        if pr.ok:
            granted = sorted(x.get("permission", "") for x in pr.json().get("data", []) if x.get("status") == "granted")
            out["permissions"] = granted
            log("  token permissions:", granted or "(none listed)")
        else:
            log("  could not list token permissions:", pr.text[:160])
    except Exception as e:
        log("  permission check failed:", str(e)[:100])
    posts, no_insights = {}, False
    recent = [r for r in read_topics() if (r.get("posted_id") or "").strip()][-7:]   # only the 7 newest reels
    for row in recent:
        mid = (row.get("posted_id") or "").strip()
        if no_insights:
            break
        got = {}
        for metrics in ("reach,views,likes,comments,shares,saved,total_interactions,ig_reels_avg_watch_time",
                        "reach,views,likes,comments,shares,saved", "reach,likes,comments,shares,saved"):
            q = requests.get(f"{root}{mid}/insights", params={"metric": metrics, "access_token": token}, timeout=60)
            if q.ok:
                for m in q.json().get("data", []):
                    v = m.get("values", [{}])[0].get("value", m.get("total_value", {}).get("value"))
                    got[m["name"]] = v
                break
            if "instagram_manage_insights" in q.text or '"code":10' in q.text.replace(" ", "") or '"code":200' in q.text.replace(" ", ""):
                out["notes"].append("Insights need the instagram_manage_insights permission: add it to the configuration and make a new token.")
                no_insights = True      # known to fail: stop asking, do not hammer the API
                break
        if got:
            posts[mid] = {"topic": row["topic"], "date": row.get("date", ""), "source": row.get("source", ""), **got}
    out["posts"] = len(posts)
    # growth history: one line per day
    hist = ROOT / "metrics.csv"
    rows = []
    if hist.exists():
        rows = [l for l in hist.read_text().splitlines()[1:] if l and not l.startswith(out["date"])]
    prev = rows[-1].split(",") if rows else None
    if out.get("followers") is not None:
        rows.append(f"{out['date']},{out['followers']},{out.get('media_count', '')},"
                    f"{sum(int(p.get('reach') or 0) for p in posts.values())}")
        hist.write_text("date,followers,media_count,total_reach_all_reels\n" + "\n".join(rows) + "\n")
        if prev and prev[1].isdigit():
            out["follower_change"] = out["followers"] - int(prev[1])
    if posts:
        (ROOT / "post_metrics.json").write_text(json.dumps(posts, indent=1, ensure_ascii=False))
    last = max((r.get("date", "") for r in read_topics() if r["status"] == "posted"), default="")
    if last:
        out["days_since_post"] = (datetime.date.today() - datetime.date.fromisoformat(last)).days
    (OUT / "latest").mkdir(parents=True, exist_ok=True)
    (OUT / "latest" / "stats.json").write_text(json.dumps(out, indent=1))
    log("Stats:", json.dumps({k: v for k, v in out.items() if k != "posts"}), "| reels with insights:", len(posts))


def cmd_selftest():
    """Offline test: stand-in footage (portrait video, short landscape video, photo, plain card), stand-in
    voice, real music and mixing."""
    folder = OUT / "selftest"
    folder.mkdir(parents=True, exist_ok=True)
    narr = ["Nobody noticed the tiny puppy shivering behind the old door.",
            "Biscuit had not eaten since morning, and the rain was getting heavier.",
            "Then a kind woman noticed him and knelt down very slowly.",
            "She set down a warm bowl of food, and Biscuit ate every bite.",
            "At the vet, he got a gentle check-up and a soft blanket to sleep on.",
            "Rescue gave Biscuit a second chance. Adopt, foster or volunteer near you."]
    pv, lv, ph, cd = folder / "src_portrait.mp4", folder / "src_landscape.mp4", folder / "src_photo.jpg", folder / "src_card.jpg"
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc2=size={W}x{H}:rate=30:duration=9",
         "-pix_fmt", "yuv420p", str(pv)])
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=24:duration=3",
         "-pix_fmt", "yuv420p", str(lv)])  # shorter than its scene: must loop
    im = Image.new("RGB", (800, 1200), (120, 160, 200))
    ImageDraw.Draw(im).ellipse((200, 400, 600, 800), fill=(90, 60, 40))
    im.save(ph)
    make_card("", cd)
    media = [{"kind": "video", "path": pv, "credit": "Test A", "source": "Pixabay"}, {"kind": "video", "path": lv, "credit": "Test B", "source": "Pixabay"},
             {"kind": "video", "path": pv, "credit": "Test A", "source": "Pixabay"}, {"kind": "photo", "path": ph, "credit": "Test C", "source": "Pexels"},
             {"kind": "video", "path": lv, "credit": ""}, {"kind": "photo", "path": cd, "credit": ""}]
    voices = []
    for i in range(6):
        v = folder / f"voice{i + 1}.wav"  # speech-like stand-in: a 180 Hz tone with a 4 Hz wobble
        run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
             f"sine=frequency=180:duration={2.8 + 0.4 * i},tremolo=f=4:d=0.8,volume=0.5", str(v)])
        voices.append(v)
    out = folder / "reel.mp4"
    total = assemble(media, narr, voices, out, folder, seed=2)
    log(f"Selftest video: {out} ({total:.1f}s)  credit line: {credit_line(media)}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    {"make": cmd_make, "post": cmd_post, "stats": cmd_stats, "selftest": cmd_selftest}.get(cmd, lambda: sys.exit(__doc__))()
