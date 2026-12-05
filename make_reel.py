#!/usr/bin/env python3
"""
Fully automated animal-rescue reel maker (free services only).

  python make_reel.py make       # pick next topic -> script -> images -> voice -> video
  python make_reel.py post       # publish output/latest/reel.mp4 to Instagram (needs tokens)
  python make_reel.py selftest   # build a test video from placeholders (no network needed)

Environment variables
  GEMINI_API_KEY      required for `make` (free key from Google AI Studio)
  GEMINI_MODEL        optional; otherwise a free Flash text model is auto-detected
  TTS_VOICE           optional; default en-IN-NeerjaNeural (see: edge-tts --list-voices)
  POLLINATIONS_TOKEN  optional; sent as a Bearer token with image requests
  IG_USER_ID, IG_ACCESS_TOKEN, MEDIA_BASE_URL   required for `post`
  IG_GRAPH_VERSION    optional, e.g. v23.0 (default: unversioned)
"""
import asyncio
import csv
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote

import requests
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
TOPICS = ROOT / "topics.csv"
OUT = ROOT / "output"
W, H, FPS = 1080, 1920, 30
N_SCENES = 6
FIELDS = ["id", "topic", "character_description", "status", "video", "posted_id"]
GEMINI = "https://generativelanguage.googleapis.com/v1beta"
LABEL = "AI-generated story"

SYSTEM_PROMPT = (
    "You write 25-35 second Instagram Reel scripts for a channel that promotes animal rescue, adoption, "
    "fostering and responsible pet care. Every story is clearly fictional or educational AI-generated "
    "storytelling and is never presented as a real event. Return ONLY valid JSON with these keys: "
    "hook (max 12 words), "
    "voiceover (70-90 words, warm plain spoken English, starts with the hook, one gentle emotional arc with a hopeful ending), "
    f"onscreen_text (array of EXACTLY {N_SCENES} short caption lines, max 8 words each, matching the voiceover in order), "
    f"visual_prompts (array of EXACTLY {N_SCENES} prompts for vertical storybook-style images, one per caption line, each describing "
    "the animal character exactly as given, gentle and non-graphic, no injury or cruelty, no real people, no logos, no text in the image), "
    f"caption (max 45 words; must include the phrase '{LABEL}' and a call to adopt, foster, volunteer or support a registered local rescue; "
    "never ask for donations to any person or account), "
    "hashtags (array of 4 relevant hashtags). "
    "Rules: no medical diagnoses or treatment advice, say to consult a vet or local rescue; never claim the story really happened; "
    "no guarantees; keep claims general and accurate."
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


def gemini_json(prompt, models):
    if isinstance(models, str):
        models = [models]
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"}}
    last = "no model tried"
    for model in models:
        for attempt in range(4):
            r = requests.post(f"{GEMINI}/models/{model}:generateContent", headers=gemini_headers(),
                              data=json.dumps(body), timeout=120)
            if r.status_code == 429 and "limit: 0" in r.text:
                last = f"{model}: no free quota ({r.text[:160]})"
                break
            if r.status_code in (429, 500, 503):
                last = f"{model}: {r.status_code}"
                time.sleep(15 * (attempt + 1))
                continue
            if r.status_code in (400, 403, 404):
                last = f"{model}: {r.status_code} {r.text[:200]}"
                break
            r.raise_for_status()
            text = r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
            text = re.sub(r"^```(?:json)?|```$", "", text).strip()
            log(f"  Gemini model used: {model}")
            return json.loads(text)
        log(f"  skipping {last}")
    raise RuntimeError("All Gemini models failed. Last error: " + last)


def clean_script(s):
    """Validate, repair counts, enforce channel rules. Raises ValueError to trigger a retry."""
    for k in ("hook", "voiceover", "onscreen_text", "visual_prompts", "caption", "hashtags"):
        if k not in s or not s[k]:
            raise ValueError(f"missing {k}")
    words = len(s["voiceover"].split())
    if not 45 <= words <= 130:
        raise ValueError(f"voiceover has {words} words")
    blob = json.dumps(s).lower()
    for pat in BANNED:
        if re.search(pat, blob):
            raise ValueError(f"banned phrase matched: {pat}")

    def fit(items):
        items = [str(x).strip() for x in items if str(x).strip()]
        if not items:
            raise ValueError("empty list")
        return [items[min(len(items) - 1, int(i * len(items) / N_SCENES))] for i in range(N_SCENES)]

    s["onscreen_text"] = fit(s["onscreen_text"])
    s["visual_prompts"] = fit(s["visual_prompts"])
    tags = s["hashtags"] if isinstance(s["hashtags"], list) else str(s["hashtags"]).split()
    s["hashtags"] = [t if t.startswith("#") else "#" + t.lstrip("#") for t in tags][:5]
    if LABEL.lower() not in s["caption"].lower():
        s["caption"] = s["caption"].rstrip() + f" ({LABEL})"
    return s


def write_script(topic, character, model):
    prompt = f"{SYSTEM_PROMPT}\n\nTopic: {topic}\n\nCharacter: {character}"
    last = None
    for attempt in range(4):
        try:
            return clean_script(gemini_json(prompt, model))
        except (ValueError, KeyError, json.JSONDecodeError) as e:
            last = e
            log(f"  script attempt {attempt + 1} rejected: {e}")
    raise RuntimeError(f"Could not get a valid script: {last}")


def refill_topics(rows, model):
    """When the queue is empty, ask Gemini for fresh topics so the channel never stalls."""
    character = rows[-1]["character_description"] if rows else ""
    existing = "; ".join(r["topic"] for r in rows[-15:])
    prompt = (
        "Suggest 10 new short-video topics for a channel promoting animal rescue, adoption, fostering and "
        "responsible pet care, told as gentle fictional AI-generated stories or practical educational tips. "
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


# ----------------------------------------------------------------------------- images
def gen_image(prompt, seed, path):
    url = "https://image.pollinations.ai/prompt/" + quote(prompt)
    params = {"width": 432, "height": 768, "seed": seed, "safe": "true"}
    headers = {}
    if os.environ.get("POLLINATIONS_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["POLLINATIONS_TOKEN"]
    for attempt in range(6):
        r = requests.get(url, params=params, headers=headers, timeout=180)
        if r.status_code in (402, 429, 502, 503, 504):
            wait = min(int(r.headers.get("Retry-After", 50)), 120)
            log(f"  image service busy ({r.status_code}), waiting {wait}s")
            time.sleep(wait)
            continue
        r.raise_for_status()
        path.write_bytes(r.content)
        with Image.open(path) as im:
            im.load()
            if im.width < 200:
                raise RuntimeError("image too small")
        return
    raise RuntimeError("Image service kept refusing requests.")


def make_images(script, character, folder):
    seed = sum(ord(c) for c in character) % 100000  # same seed all episodes = steadier look
    paths = []
    for i, vp in enumerate(script["visual_prompts"]):
        p = folder / f"scene{i + 1}.jpg"
        prompt = f"{character}. Scene: {vp}. Soft warm lighting, gentle storybook illustration, vertical composition"
        log(f"  image {i + 1}/{N_SCENES}")
        gen_image(prompt, seed, p)
        paths.append(p)
        if i < N_SCENES - 1:
            time.sleep(46)  # provider asks for >= 45 s between anonymous requests
    return paths


# ----------------------------------------------------------------------------- voice
def make_voice(text, path):
    import edge_tts
    # An empty TTS_VOICE (unset repository variable) must mean "use the default", then fall back to others.
    voices = []
    for v in (os.environ.get("TTS_VOICE", "").strip(), "en-IN-NeerjaNeural", "en-US-JennyNeural", "en-US-AriaNeural"):
        if v and v not in voices:
            voices.append(v)
    for voice in voices:
        for attempt in range(2):
            try:
                asyncio.run(edge_tts.Communicate(text, voice, rate="-5%").save(str(path)))
                if path.exists() and path.stat().st_size > 2000:
                    log(f"  voice used: {voice}")
                    return
            except Exception as e:  # invalid voice, network or service hiccup
                log(f"  voice {voice} attempt {attempt + 1} failed: {e}")
            time.sleep(4)
    raise RuntimeError("Text-to-speech failed with every voice.")


def duration(path):
    out = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                   "-of", "default=nw=1:nk=1", str(path)], text=True)
    return float(out.strip())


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


def caption_overlay(text, path):
    """Transparent full-frame PNG: caption in the lower-middle, plus a small AI label at the top."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    font = load_font(66)
    lines = wrap(text, font, d, W - 200)
    lh = int(font.size * 1.3)
    block_h = len(lines) * lh + 56
    top = 1190
    d.rounded_rectangle((70, top, W - 70, top + block_h), radius=36, fill=(0, 0, 0, 150))
    for i, ln in enumerate(lines):
        tw = d.textlength(ln, font=font)
        d.text(((W - tw) / 2, top + 28 + i * lh), ln, font=font, fill=(255, 255, 255, 255),
               stroke_width=2, stroke_fill=(0, 0, 0, 255))
    small = load_font(38)
    tw = d.textlength(LABEL, font=small)
    d.rounded_rectangle((60, 250, 60 + tw + 48, 250 + 66), radius=33, fill=(0, 0, 0, 140))
    d.text((84, 260), LABEL, font=small, fill=(255, 255, 255, 255))
    img.save(path)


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


def assemble(images, captions, audio, out_path, work):
    total = duration(audio) + 0.8
    weights = [max(len(c), 12) for c in captions]
    frames = [max(int(total * FPS * w / sum(weights)), FPS * 2) for w in weights]
    clips = []
    for i, (img, cap, n) in enumerate(zip(images, captions, frames)):
        base, ov, clip = work / f"base{i}.jpg", work / f"cap{i}.png", work / f"clip{i}.mp4"
        cover_resize(img, base)
        caption_overlay(cap, ov)
        z, x, y = (m.replace("{n}", str(n)) for m in MOTIONS[i % len(MOTIONS)])
        fc = (f"[0:v]scale=1620:2880,zoompan=z='{z}':x='{x}':y='{y}':d={n}:s={W}x{H}:fps={FPS}[z];"
              f"[1:v]format=rgba[c];[z][c]overlay=0:0:shortest=1,format=yuv420p[o]")
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(base), "-loop", "1", "-framerate", str(FPS),
             "-i", str(ov), "-filter_complex", fc, "-map", "[o]", "-frames:v", str(n),
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", str(clip)])
        clips.append(clip)
    lst = work / "clips.txt"
    lst.write_text("".join(f"file '{c.name}'\n" for c in clips))
    silent = work / "silent.mp4"
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(silent)])
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(silent), "-i", str(audio),
         "-af", "adelay=300:all=1,apad", "-map", "0:v", "-map", "1:a", "-c:v", "copy",
         "-c:a", "aac", "-b:a", "160k", "-t", f"{sum(frames) / FPS:.2f}", "-movflags", "+faststart", str(out_path)])


# ----------------------------------------------------------------------------- commands
def cmd_make():
    model = pick_model()
    log("Model:", model)
    rows = read_topics()
    todo = [r for r in rows if r["status"].strip() == "idea"]
    if not todo:
        rows = refill_topics(rows, model)
        todo = [r for r in rows if r["status"].strip() == "idea"]
    row = todo[0]
    log(f"Topic {row['id']}: {row['topic']}")
    folder = OUT / row["id"]
    folder.mkdir(parents=True, exist_ok=True)

    script = write_script(row["topic"], row["character_description"], model)
    (folder / "script.json").write_text(json.dumps(script, indent=2, ensure_ascii=False))
    images = make_images(script, row["character_description"], folder)
    voice = folder / "voice.mp3"
    make_voice(script["voiceover"], voice)
    video = folder / "reel.mp4"
    assemble(images, script["onscreen_text"], voice, video, folder)

    caption = script["caption"].strip() + "\n\n" + " ".join(script["hashtags"])
    latest = OUT / "latest"
    latest.mkdir(parents=True, exist_ok=True)
    media_name = f"reel-{row['id']}-{int(time.time())}.mp4"
    (latest / "reel.mp4").write_bytes(video.read_bytes())
    (latest / "meta.json").write_text(json.dumps({"id": row["id"], "caption": caption, "media_name": media_name}))
    row["status"], row["video"] = "made", str(video.relative_to(ROOT))
    write_topics(rows)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"media_name={media_name}\n")
    log(f"Done: {video}  ({duration(video):.1f}s)")


def cmd_post():
    meta = json.loads((OUT / "latest" / "meta.json").read_text())
    uid, token, base = (os.environ.get(k) for k in ("IG_USER_ID", "IG_ACCESS_TOKEN", "MEDIA_BASE_URL"))
    if not (uid and token and base):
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
    api = f"https://graph.facebook.com/{ver + '/' if ver else ''}{uid}"
    r = requests.post(f"{api}/media", data={"media_type": "REELS", "video_url": video_url,
                                            "caption": meta["caption"], "access_token": token}, timeout=120)
    if not r.ok:
        sys.exit(f"Create container failed: {r.text}")
    cid = r.json()["id"]
    for _ in range(40):  # up to ~7 minutes of processing
        s = requests.get(f"https://graph.facebook.com/{ver + '/' if ver else ''}{cid}",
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
    log("Posted. Media id:", p.json().get("id"))


def cmd_selftest():
    """Offline test of the assembly stage using placeholder images and a generated tone."""
    folder = OUT / "selftest"
    folder.mkdir(parents=True, exist_ok=True)
    script = clean_script({
        "hook": "Nobody noticed the tiny puppy under the bench.",
        "voiceover": " ".join(["word"] * 80),
        "onscreen_text": ["Nobody noticed the tiny puppy", "Biscuit was cold and hungry", "Then a kind stranger stopped",
                          "A warm bowl, a soft blanket", "Rescue gave him a second chance", "Adopt. Foster. Volunteer."],
        "visual_prompts": ["a"] * 6, "caption": "Biscuit's story. AI-generated story. Adopt or foster!",
        "hashtags": ["#adopt", "#rescue"]})
    colors = [(235, 190, 120), (200, 150, 110), (150, 190, 210), (240, 210, 160), (180, 150, 120), (140, 190, 150)]
    images = []
    for i, c in enumerate(colors):
        im = Image.new("RGB", (432, 768), c)
        ImageDraw.Draw(im).ellipse((116, 284, 316, 484), fill=(90, 60, 40))
        p = folder / f"scene{i + 1}.jpg"
        im.save(p)
        images.append(p)
    tone = folder / "tone.wav"
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=26", str(tone)])
    out = folder / "reel.mp4"
    assemble(images, script["onscreen_text"], tone, out, folder)
    log(f"Selftest video: {out} ({duration(out):.1f}s)")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    {"make": cmd_make, "post": cmd_post, "selftest": cmd_selftest}.get(cmd, lambda: sys.exit(__doc__))()
