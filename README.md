# Fully automated animal-rescue reels (free)

Every day, with no input from you: topic -> 6-scene story (Gemini) -> real free stock footage matched to each
line (Pexels) -> one voice recording per scene (edge-tts) -> soothing generated music -> edited 1080x1920 reel
(colour grade, dissolves, speech-timed subtitles, fades) -> optional auto-post to Instagram.

How the pictures match the story: Gemini writes six scenes in order (hook, problem, turning point, care, happy
ending, call to adopt/foster/volunteer). Each scene has a narration line and a stock-footage search phrase for
exactly what should be on screen. Each line is recorded separately, so the picture and subtitles change exactly
when that line is spoken. If no video is found it tries a photo, then a plain background. There is no watermark
and no on-screen label; the caption says "AI-narrated story" and credits Pexels, as Pexels asks.

## Setup (about 20 minutes)
1. Create a GitHub account and a **public** repository. Upload everything in this folder, keeping the
   `.github/workflows/daily.yml` path. (Public is needed for free Actions minutes and for the public video link.)
2. Get a free Gemini API key (Google AI Studio) and a free Pexels API key (pexels.com/api). In the repo:
   Settings -> Secrets and variables -> Actions -> New repository secret: `GEMINI_API_KEY` and `PEXELS_API_KEY`.
3. Actions tab -> "Daily rescue reel" -> Run workflow. After ~10 minutes, open the run and download the `reel` artifact.
   It then repeats daily at 9:00 India time.
4. **Auto-posting (optional, do after step 3 works):** you need an Instagram Business/Creator account linked to a
   Facebook Page, plus a Meta developer app and a long-lived access token. Add secrets `IG_USER_ID` and
   `IG_ACCESS_TOKEN`, then add a repository **variable** `AUTO_POST` = `true`.
   Until then the reel is produced daily and you can post it yourself.

## Files
- `make_reel.py` - the whole pipeline (`make`, `post`, `selftest`)
- `topics.csv` - the queue. Edit freely. When it runs out, Gemini adds 10 new topics automatically.
- `.github/workflows/daily.yml` - the daily schedule
- Optional variables: `TTS_VOICE` (leave empty for the default, a warm US storyteller voice with fallbacks), `TTS_RATE` (default -6%), `GEMINI_MODEL`, `IG_GRAPH_VERSION`.

## What was tested, and what was not
- Tested here: video assembly (1080x1920, H.264/AAC, captions, AI label), topic queue, script validation and
  retry, auto-refill, and the posting sequence using stand-ins for the network.
- NOT tested live (my workspace cannot reach them): Gemini, Pollinations, edge-tts, Instagram's API.
  Expect to fix small things on the first real run; the run log shows exactly where.

## Known limits
- Footage is generic stock: the "puppy" will look different from scene to scene, so the story never describes
  colours, collars or markings. Pexels search results vary; a scene may get a close-but-not-perfect clip.
- Pexels allows 200 requests per hour and asks for a credit link (the caption includes it).
- Instagram tokens expire (about every 60 days); refresh the `IG_ACCESS_TOKEN` secret before then.
- GitHub may pause scheduled runs after long repo inactivity. Check the Actions tab now and then.
- Posting with the API may require your Meta app to be in a mode that allows publishing; confirm in Meta's docs.

## Safety rules built in
Every caption says "AI-narrated story" (turn on Instagram's own AI label too if it offers one); scripts that mention donations, payment apps or guarantees
are rejected and regenerated. No human reviews each reel, so for the
first week leave `AUTO_POST` off and check the downloaded reels before trusting it.
