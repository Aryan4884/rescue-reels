"""Daily story picker: finds a real, wholesome animal-rescue news report, summarises the facts, and makes sure the
story (and its source) has never been used before. Falls back to a freshly invented story if the web is unreachable."""
import datetime
import re
import urllib.parse
import xml.etree.ElementTree as ET

import requests

QUERIES = [
    "stray dog rescued heartwarming", "puppy rescued adopted", "cat rescued from", "injured animal rescued by villagers",
    "street dog saved", "elephant calf rescued", "rescued animal finds forever home", "animal shelter adoption story",
    "cow rescued", "wildlife rescue bird released", "monkey rescued", "horse rescued", "dog rescued from well",
    "kitten rescued", "rescue dog reunited with owner", "senior dog adopted",
]
BAD_TITLE = re.compile(r"\b(kill|killed|dead|dies|died|death|cruel|cruelty|abuse|abused|slaughter|poach|attack|bite|"
                       r"bitten|murder|arrest|police|court|lawsuit|politic|election|rabies)\b", re.I)
STOP = set("a an the of to in on at for and or with by from is are was were be as it its this that after into over "
           "his her their he she they up out new says say amid rescued rescue rescues dog dogs puppy cat animal".split())


def words(s):
    return {w for w in re.findall(r"[a-z]{3,}", s.lower()) if w not in STOP}


def similar(a, b):
    wa, wb = words(a), words(b)
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / len(wa | wb)


def is_dup(text, history, thresh=0.45):
    return any(similar(text, h) >= thresh for h in history if h)


def today_ist():
    return (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")


ANIMAL = re.compile(r"\b(dog|dogs|puppy|puppies|cat|cats|kitten|kittens|elephant|cow|cows|bull|calf|horse|pony|monkey|"
                    r"langur|leopard|tiger|lion|bear|deer|bird|eagle|owl|parrot|peacock|turtle|tortoise|snake|goat|donkey|"
                    r"camel|whale|dolphin|seal|panda|koala|rhino|giraffe|crocodile|animal|pet|shelter|stray)\b", re.I)


def trending_terms(log, limit=3):
    """Animal-related searches that are trending in India right now (Google Trends feed)."""
    try:
        r = requests.get("https://trends.google.com/trending/rss?geo=IN", timeout=30, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        root = ET.fromstring(r.content)
        terms = [(it.findtext("title") or "").strip() for it in root.iter("item")]
        terms = [t for t in terms if t and ANIMAL.search(t) and not BAD_TITLE.search(t)][:limit]
        log(f"  trending animal searches: {terms or 'none'}")
        return terms
    except Exception as e:
        log(f"  trending feed unavailable: {str(e)[:100]}")
        return []


def fetch_candidates(log, n_queries=3):
    day = datetime.date.today().toordinal()
    base = [QUERIES[(day * 3 + i) % len(QUERIES)] for i in range(n_queries)]
    trend = [t + " rescue" for t in trending_terms(log)]
    qs = [(q, "3d", True) for q in trend] + [(q, "7d", False) for q in base]
    out, seen = [], set()
    for q, when, hot in qs:
        url = ("https://news.google.com/rss/search?q=" + urllib.parse.quote(f"{q} when:{when}") +
               "&hl=en-IN&gl=IN&ceid=IN:en")
        try:
            r = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
            r.raise_for_status()
            root = ET.fromstring(r.content)
        except Exception as e:
            log(f"  news feed failed for {q!r}: {str(e)[:100]}")
            continue
        for it in root.iter("item"):
            title = (it.findtext("title") or "").strip()
            src = (it.findtext("source") or "").strip()
            if src and title.endswith(" - " + src):
                title = title[: -len(src) - 3].strip()
            link = (it.findtext("link") or "").strip()
            if not title or not link or link in seen or BAD_TITLE.search(title):
                continue
            seen.add(link)
            out.append({"title": title, "source": src or "a news report", "url": link, "query": q, "hot": hot})
    for c in out:   # buzz = how many other headlines cover the same story, +3 if it came from a trending search
        c["buzz"] = sum(1 for o in out if o is not c and similar(c["title"], o["title"]) >= 0.3) + (3 if c["hot"] else 0)
    out.sort(key=lambda c: -c["buzz"])
    log(f"  found {len(out)} candidate news reports; most talked-about has buzz {out[0]['buzz'] if out else 0}")
    return out


def performance_hint(path="post_metrics.json"):
    """Short note on which earlier reels performed best/worst, fed to the story picker."""
    import json, os
    if not os.path.exists(path):
        return ""
    try:
        d = json.load(open(path))
    except Exception:
        return ""
    def score(m):
        return int(m.get("reach") or 0) + 5 * int(m.get("shares") or 0) + 3 * int(m.get("saved") or 0) + 2 * int(m.get("comments") or 0)
    ranked = sorted(d.values(), key=score, reverse=True)
    if len(ranked) < 3:
        return ""
    best = "; ".join(f"{m['topic'][:70]} (reach {m.get('reach')}, shares {m.get('shares')}, saves {m.get('saved')})" for m in ranked[:3])
    worst = "; ".join(m["topic"][:60] for m in ranked[-2:])
    return (f"\nPerformance of our earlier reels: best were: {best}. Weakest were: {worst}. Lean towards the kind of "
            "emotion, animal and angle of the best ones when the choice is otherwise close, but never repeat a story.")


def pick_story(rows, gem_json, gem_text, log):
    """Return a dict: topic, character_description, source, source_url, seed. Never repeats earlier stories."""
    used_urls = {r.get("source_url", "") for r in rows if r.get("source_url")}
    history = [r.get("topic", "") for r in rows] + [r.get("seed", "")[:160] for r in rows]
    recent = "; ".join(r.get("topic", "")[:70] for r in rows[-12:])
    cands = [c for c in fetch_candidates(log) if c["url"] not in used_urls and not is_dup(c["title"], history, 0.3)][:18]
    story = None
    if cands:
        listing = "\n".join(f"{i}. {c['title']} ({c['source']}; buzz {c['buzz']}{', trending' if c['hot'] else ''})"
                            for i, c in enumerate(cands))
        try:
            ch = gem_json(
                "You choose the next story for an Instagram channel that promotes animal rescue and adoption. Pick the ONE "
                "headline below that is TRENDING most right now (high 'buzz' = many outlets cover it, or it is marked "
                "trending) and whose real story is emotional, realistic and heart-touching, wholesome (a rescue, recovery, "
                "reunion or adoption), safe to retell without graphic harm. Any animal is fine; follow what is trending. "
                f"Never pick a story about the SAME EVENT as one of these earlier ones, even if the headline is worded differently: {recent or 'none yet'}.{performance_hint()}\nHeadlines:\n{listing}\n\n"
                "Return ONLY JSON: {\"index\": number, \"topic\": \"<=18 words in your own words, no names of private people\", "
                "\"animal\": \"kind of animal\", \"character_description\": \"a gentle first name for the animal and a 30-50 "
                "word physical description (size, fur or feather colours, marks, eyes, ears, expression) consistent with the "
                "headline; format 'Name: a ...'\"}", None)
            c = cands[int(ch["index"])]
            if is_dup(str(ch.get("topic", "")), history, 0.3):
                raise ValueError("picked story repeats an earlier one")
            seed = research(c, gem_text, log)
            story = {"topic": str(ch["topic"]).strip(), "character_description": str(ch["character_description"]).strip(),
                     "source": c["source"], "source_url": c["url"], "seed": seed}
        except Exception as e:
            log(f"  could not build a story from the news feed: {str(e)[:160]}")
    if story is None:
        log("  no usable news story; inventing a fresh realistic one")
        for _ in range(3):
            ch = gem_json(
                "Invent ONE realistic, emotional, heart-touching animal rescue story idea for Instagram (it must be plausible, "
                "grounded in everyday rescue work in India or elsewhere, wholesome, no graphic harm). Use an animal kind and a "
                f"situation clearly different from these earlier ones: {recent or 'none'}.\nReturn ONLY JSON: {{\"topic\": "
                "\"<=18 words\", \"character_description\": \"a gentle first name and a 30-50 word physical description, "
                "format 'Name: a ...'\", \"seed\": \"80-120 words: the situation, how the rescue goes, the quiet emotional "
                "moment, and the outcome\"}", None)
            if not is_dup(ch["topic"], history):
                story = {"topic": str(ch["topic"]).strip(), "character_description": str(ch["character_description"]).strip(),
                         "source": "", "source_url": "", "seed": str(ch.get("seed", "")).strip()}
                break
        if story is None:
            raise RuntimeError("could not find a non-repeating story")
    return story


def research(c, gem_text, log):
    """Ask Gemini (with Google Search grounding when available) for the verified facts of the report."""
    prompt = (f"Find the news report titled: \"{c['title']}\" (source: {c['source']}). Summarise ONLY what the report really "
              "says in 90-140 words: what kind of animal, roughly where, what went wrong, how people helped, how the "
              "rescue went and how it ended. Leave out names of private individuals and exact addresses. If you cannot "
              "find the report, write only what the headline itself states and nothing more.")
    try:
        txt = gem_text(prompt, tools=[{"google_search": {}}])
        txt = " ".join(txt.split())
        if len(txt) > 60:
            return txt[:900]
    except Exception as e:
        log(f"  research with search failed ({str(e)[:100]}); using headline only")
    return f"Headline only: {c['title']}."
