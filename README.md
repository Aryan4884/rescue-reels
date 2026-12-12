# Fully automated animal-rescue reels (free)

Every day, with no input from you: topic -> 6-scene story (Gemini) -> real free stock footage matched to each
line (Pixabay) -> one voice recording per scene (edge-tts) -> soothing generated music -> edited 1080x1920 reel
(colour grade, dissolves, speech-timed subtitles, fades) -> optional auto-post to Instagram.

How the pictures match the story: Gemini writes six scenes in order (hook, problem, turning point, care, happy
ending, call to adopt/foster/volunteer). Each scene has a narration line and a stock-footage search phrase for
exactly what should be on screen. Each line is recorded separately, so the picture and subtitles change exactly
when that line is spoken. If no video is found it tries a photo, then a plain background. There is no watermark
and no on-screen label; the caption says "AI-narrated story" and credits the footage source and creators.

## Setup (about 20 minutes)
1. Create a GitHub account and a **public** repository. Upload everything in this folder, keeping the
   `.github/workflows/daily.yml` path. (Public is needed for free Actions minutes and for the public video link.)
2. Get a free Gemini API key (Google AI Studio) and a free Pixabay API key (sign up at pixabay.com, then open pixabay.com/api/docs: your key is shown
   there). In the repo: Settings -> Secrets and variables -> Actions -> New repository secret: `GEMINI_API_KEY` and
   `PIXABAY_API_KEY`. (Pexels has paused new keys; if you already have one, `PEXELS_API_KEY` is used as an extra source.)
3. Actions tab -> "Daily rescue reel" -> Run workflow. After ~10 minutes, open the run and download the `reel` artifact.
   It then repeats daily at 9:00 India time.
4. **Auto-posting (optional, do after step 3 works):** needs an Instagram Professional (Business/Creator) account and a
   Meta developer app using "Instagram API with Instagram Login" (no Facebook Page needed). Generate an access token in
   the app dashboard (valid 60 days) and add it as secret `IG_ACCESS_TOKEN` (optionally `IG_USER_ID`; default `me`).
   Then add a repository **variable** `AUTO_POST` = `true`. Renew the token before it expires.
   Until then the reel is produced daily and you can post it yourself.

## Free mode: Gemini draws the pictures (no Pixabay needed)
With only `GEMINI_API_KEY`, the reel needs no other key. Gemini (free text model) writes a detailed brief for each scene
and draws it as a vector illustration; the puppy is drawn once and re-used so it looks the same in every scene.
Set variable `IMAGE_SOURCE` = `svg` to force this even when a stock key exists. Quality is "simple storybook", not photo-real.

## Optional upgrade: AI illustrations (about 6 USD / 500 INR a month)
Free by default (stock footage). To get an AI picture drawn for each scene instead, turn on billing for the Google
project behind your Gemini key (Gemini image models are not on the free tier), then add a repository **variable**
(Settings -> Secrets and variables -> Actions -> Variables) named `IMAGE_SOURCE` with the value `ai`.
- Six pictures a day at the cheapest Gemini image rate is roughly 0.20 USD a day (price from Google's pricing page;
  check the current one). A failed picture may be retried on another model, so allow a little extra.
- The first picture is sent as a reference so the animal stays recognisable in later scenes.
- If the key cannot generate images, the run says so in the log and uses stock footage instead (no charge).
- The caption then says "AI-generated story". Set a budget alert in Google Cloud Billing; alerts warn but do not
  stop spending. Remove the variable (or set it to `stock`) to go back to free.
- Optional variable `IMAGE_MODEL` overrides the automatically chosen image model.

## Files
- `make_reel.py` - the whole pipeline (`make`, `post`, `selftest`)
- `topics.csv` - the queue. Edit freely. When it runs out, Gemini adds 10 new topics automatically.
- `.github/workflows/daily.yml` - the daily schedule
- Optional variables: `TTS_VOICE` (leave empty for the default, a warm US storyteller voice with fallbacks), `TTS_RATE` (default -6%), `GEMINI_MODEL`, `IG_GRAPH_VERSION`.

## What was tested, and what was not
- Tested here: video assembly (1080x1920, H.264/AAC, captions, AI label), topic queue, script validation and
  retry, auto-refill, and the posting sequence using stand-ins for the network.
- NOT tested live (my workspace cannot reach them): Gemini, Pixabay, edge-tts, Instagram's API.
  Expect to fix small things on the first real run; the run log shows exactly where.

## Known limits
- Footage is generic stock: the "puppy" will look different from scene to scene, so the story never describes
  colours, collars or markings. Search results vary; a scene may get a close-but-not-perfect clip.
- Pixabay allows 100 requests per minute and asks that the source is shown (the caption credits it). Its search
  has no portrait filter for videos, so landscape clips are cropped to vertical from the sharper 4K file when possible.
- Instagram tokens expire (about every 60 days); refresh the `IG_ACCESS_TOKEN` secret before then.
- GitHub may pause scheduled runs after long repo inactivity. Check the Actions tab now and then.
- Posting with the API may require your Meta app to be in a mode that allows publishing; confirm in Meta's docs.

## Safety rules built in
Every caption says "AI-narrated story" (turn on Instagram's own AI label too if it offers one); scripts that mention donations, payment apps or guarantees
are rejected and regenerated. No human reviews each reel, so for the
first week leave `AUTO_POST` off and check the downloaded reels before trusting it.


## Daily automation (what runs by itself)
- 09:00 India time every day (and a 15:00 safety retry that does nothing if today's reel is already posted).
- **A new story every day, never repeated:** it reads fresh animal-rescue news (Google News feeds), skips sad/violent or
  already-used reports, researches the facts, and retells them with a different animal each time. Every story, its source
  link and its look-alike words are logged in `topics.csv` and checked before the next one is chosen. If the news feed is
  unreachable it invents a new realistic story instead.
- Pictures: free Gemini drawings by default; if you add `CF_ACCOUNT_ID`+`CF_API_TOKEN` and/or `HF_TOKEN` (free), those
  image models are used first. Stock footage is used only if you add a Pixabay key.
- Posts to Instagram automatically when `IG_ACCESS_TOKEN` is set. Set variable `AUTO_POST` = `false` to pause posting.
- **Status email** after every run: add secrets `MAIL_USERNAME` (your Gmail address), `MAIL_PASSWORD` (a Gmail *app
  password*) and `MAIL_TO` (where to send it).
