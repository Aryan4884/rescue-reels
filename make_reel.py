#!/usr/bin/env python3
"""
Fully automated animal-rescue reel maker (free services only).

  python make_reel.py make       # next topic -> 6-scene story -> images -> voice -> music -> video
  python make_reel.py post       # publish output/latest/reel.mp4 to Instagram (needs tokens)
  python make_reel.py selftest   # build a test video from placeholders (no network needed)

Environment variables
  GEMINI_API_KEY      required for `make` (free key from Google AI Studio)
  GEMINI_MODEL        optional, comma-separated list; otherwise Flash text models are auto-detected
  TTS_VOICE           optional voice name (see: edge-tts --list-voices); sensible defaults are tried
  TTS_RATE            optional speaking rate, default -6%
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
import wave
from pathlib import Path
from urllib.parse import quote

import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
TOPICS = ROOT / "topics.csv"
OUT = ROOT / "output"
W, H, FPS = 1080, 1920, 30
N_SCENES = 6
SR = 44100
FIELDS = ["id", "topic", "character_description", "status", "video", "posted_id"]
GEMINI = "https://generativelanguage.googleapis.com/v1beta"
LABEL = "AI-generated story"
STYLE = ("soft watercolor storybook illustration, warm golden light, gentle colours, same art style in every scene, "
         "vertical composition, no text, no watermark")

SYSTEM_PROMPT = (
    "You write 28-40 second Instagram Reel stories for a channel that promotes animal rescue, adoption, fostering "
    "and responsible pet care. Everything is clearly fictional or educational AI-generated storytelling and is never "
    "presented as a real event. Write like a warm bedtime storyteller speaking to one listener: short simple "
    "sentences, natural spoken English, gentle emotion.\n"
    "Return ONLY valid JSON with these keys:\n"
    "scenes: an array of EXACTLY 6 objects, in story order, forming ONE continuous story with a clear beginning, "
    "middle and hopeful end: scene 1 a hook that creates curiosity, scene 2 the problem, scene 3 the turning point "
    "when a person or event helps, scene 4 care and progress, scene 5 the happy resolution, scene 6 a closing "
    "message inviting viewers to adopt, foster, volunteer or support a registered local rescue. Each scene object has:\n"
    "  narration: 1-2 short sentences (8-20 words) that the narrator says. Each scene continues directly from the "
    "previous one, uses the animal's name, and never repeats earlier lines.\n"
    "  caption: the key phrase of that narration, max 8 words, shown on screen.\n"
    "  visual: a self-contained picture description (25-60 words) of EXACTLY what that scene's narration says is "
    "happening at that moment: the setting, the people or objects involved, the action, the mood, the time of day. "
    "Show what the narration mentions (for example a kind woman putting down a bowl of food, a vet gently examining "
    "the puppy, a family's cosy home), not just the animal. Change the setting, framing and pose from scene to scene. "
    "Whenever the animal appears, describe it with exactly these words: {CHARACTER}. People are shown from behind, at "
    "a distance or with kind faces. No text, logos, injury, cruelty or blood.\n"
    "caption: an Instagram caption (max 45 words) that includes the phrase 'AI-generated story' and a call to "
    "adopt, foster, volunteer or support a registered local rescue; never ask for donations to any person or "
    "account.\n"
    "hashtags: array of 4 relevant hashtags.\n"
    "Rules: no medical diagnoses or treatment advice (say to ask a vet or local rescue); never claim the story really "
    "happened; no guarantees; keep claims general and accurate. If the topic is practical advice, teach it through "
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
    """Validate the story, repair small issues, enforce channel rules. Raises ValueError to trigger a retry."""
    scenes = s.get("scenes")
    if not isinstance(scenes, list) or len(scenes) < N_SCENES:
        raise ValueError(f"need {N_SCENES} scenes")
    out = []
    for i, sc in enumerate(scenes[:N_SCENES]):
        narr = " ".join(str(sc.get("narration", "")).split())
        cap = " ".join(str(sc.get("caption", "")).split())
        vis = " ".join(str(sc.get("visual", "")).split())
        if not 4 <= len(narr.split()) <= 34:
            raise ValueError(f"scene {i + 1}: narration has {len(narr.split())} words")
        if len(vis) < 40:
            raise ValueError(f"scene {i + 1}: visual description too short")
        if not cap:
            cap = " ".join(narr.split()[:8])
        out.append({"narration": narr, "caption": " ".join(cap.split()[:9]), "visual": vis})
    if len({o["visual"] for o in out}) < N_SCENES:
        raise ValueError("duplicate visuals")
    total = sum(len(o["narration"].split()) for o in out)
    if not 45 <= total <= 170:
        raise ValueError(f"story has {total} words")
    caption = str(s.get("caption", "")).strip()
    if not caption:
        raise ValueError("missing caption")
    tags = s.get("hashtags") or []
    tags = tags if isinstance(tags, list) else str(tags).split()
    result = {"scenes": out, "caption": caption,
              "hashtags": [t if t.startswith("#") else "#" + t.lstrip("#") for t in map(str, tags)][:5]}
    blob = json.dumps(result).lower()
    for pat in BANNED:
        if re.search(pat, blob):
            raise ValueError(f"banned phrase matched: {pat}")
    if LABEL.lower() not in result["caption"].lower():
        result["caption"] = result["caption"].rstrip() + f" ({LABEL})"
    return result


def write_script(topic, character, model):
    prompt = (SYSTEM_PROMPT.replace("{CHARACTER}", character) +
              f"\n\nTopic: {topic}\n\nThe animal character (name it in the story): {character}")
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
_use_token = bool(os.environ.get("POLLINATIONS_TOKEN", "").strip())


def gen_image(prompt, seed, path):
    """Try the optional key first; if the service rejects it (no credit, wrong key) carry on anonymously."""
    global _use_token
    url = "https://image.pollinations.ai/prompt/" + quote(prompt)
    params = {"width": 432, "height": 768, "seed": seed, "safe": "true"}
    for attempt in range(9):
        headers = {}
        if _use_token:
            headers["Authorization"] = "Bearer " + os.environ["POLLINATIONS_TOKEN"].strip()
        r = requests.get(url, params=params, headers=headers, timeout=180)
        if _use_token and r.status_code in (401, 402, 403):
            log(f"  image key rejected ({r.status_code}: {r.text[:120]!r}); using the free anonymous mode instead")
            _use_token = False
            continue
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


def image_prompt(visual):
    return (visual.strip().rstrip(".") + ". " + STYLE)[:700]


def make_images(script, topic_id, folder):
    base = (int(topic_id) * 101) % 90000 if str(topic_id).isdigit() else 7
    paths = []
    for i, sc in enumerate(script["scenes"]):
        p = folder / f"scene{i + 1}.jpg"
        log(f"  image {i + 1}/{N_SCENES}: {sc['visual'][:70]}...")
        gen_image(image_prompt(sc["visual"]), base + i * 7919, p)  # new seed per scene = real variety
        paths.append(p)
        if i < N_SCENES - 1:
            time.sleep(46)  # provider asks for >= 45 s between anonymous requests
    return paths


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


def assemble(images, captions, voice_paths, out_path, work, seed=1):
    n = len(images)
    lead = [0.6] + [0.25] * (n - 1)          # silence before each line
    tail = [0.45] * (n - 1) + [1.8]          # breathing space after each line, longer ending for the music
    spoken = [duration(p) for p in voice_paths]
    length = [lead[i] + spoken[i] + tail[i] for i in range(n)]
    bounds = [0.0]
    for L in length:
        bounds.append(bounds[-1] + L)
    total = bounds[-1]
    frames = [round(bounds[i + 1] * FPS) - round(bounds[i] * FPS) for i in range(n)]

    # one video clip per scene, exactly as long as that scene's narration
    clips = []
    for i, (img, cap, nf) in enumerate(zip(images, captions, frames)):
        base, ov, clip = work / f"base{i}.jpg", work / f"cap{i}.png", work / f"clip{i}.mp4"
        cover_resize(img, base)
        caption_overlay(cap, ov)
        z, x, y = (m.replace("{n}", str(nf)) for m in MOTIONS[i % len(MOTIONS)])
        fc = (f"[0:v]scale=1620:2880,zoompan=z='{z}':x='{x}':y='{y}':d={nf}:s={W}x{H}:fps={FPS}[z];"
              f"[1:v]format=rgba[c];[z][c]overlay=0:0:shortest=1,format=yuv420p[o]")
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(base), "-loop", "1", "-framerate", str(FPS),
             "-i", str(ov), "-filter_complex", fc, "-map", "[o]", "-frames:v", str(nf),
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", str(clip)])
        clips.append(clip)
    lst = work / "clips.txt"
    lst.write_text("".join(f"file '{c.name}'\n" for c in clips))
    silent = work / "silent.mp4"
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(silent)])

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


# ----------------------------------------------------------------------------- commands
def cmd_make():
    model = pick_model()
    log("Models:", model)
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
    for i, sc in enumerate(script["scenes"], 1):
        log(f"  scene {i}: {sc['narration']}")
    images = make_images(script, row["id"], folder)
    voices = make_scene_voices(script, folder)
    video = folder / "reel.mp4"
    total = assemble(images, [s["caption"] for s in script["scenes"]], voices, video, folder,
                     seed=int(row["id"]) if row["id"].isdigit() else 1)

    caption = script["caption"].strip() + "\n\n" + " ".join(script["hashtags"])
    latest = OUT / "latest"
    latest.mkdir(parents=True, exist_ok=True)
    media_name = f"reel-{row['id']}-{int(time.time())}.mp4"
    (latest / "reel.mp4").write_bytes(video.read_bytes())
    (latest / "script.json").write_text(json.dumps(script, indent=2, ensure_ascii=False))
    (latest / "meta.json").write_text(json.dumps({"id": row["id"], "caption": caption, "media_name": media_name}))
    row["status"], row["video"] = "made", str(video.relative_to(ROOT))
    write_topics(rows)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"media_name={media_name}\n")
    log(f"Done: {video}  ({total:.1f}s)")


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
    """Offline test: placeholder pictures, stand-in voice bursts, real music + mixing."""
    folder = OUT / "selftest"
    folder.mkdir(parents=True, exist_ok=True)
    caps = ["A shy puppy hid in the shadows", "Biscuit felt cold and hungry", "Then a kind woman stopped",
            "A warm bowl, a soft blanket", "The vet said he was healing", "Adopt. Foster. Volunteer."]
    colors = [(70, 60, 90), (110, 90, 70), (210, 170, 120), (230, 200, 150), (150, 190, 210), (240, 210, 160)]
    images, voices = [], []
    for i, c in enumerate(colors):
        im = Image.new("RGB", (432, 768), c)
        ImageDraw.Draw(im).ellipse((116, 284, 316, 484), fill=(90, 60, 40))
        p = folder / f"scene{i + 1}.jpg"
        im.save(p)
        images.append(p)
        v = folder / f"voice{i + 1}.wav"  # speech-like stand-in: a 180 Hz tone with a 4 Hz wobble
        d = 3.2 + 0.5 * i
        run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
             f"sine=frequency=180:duration={d},tremolo=f=4:d=0.8,volume=0.5", str(v)])
        voices.append(v)
    out = folder / "reel.mp4"
    total = assemble(images, caps, voices, out, folder, seed=2)
    log(f"Selftest video: {out} ({total:.1f}s)")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    {"make": cmd_make, "post": cmd_post, "selftest": cmd_selftest}.get(cmd, lambda: sys.exit(__doc__))()
