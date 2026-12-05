# Fully automated animal-rescue reels (free)

Every day, with no input from you: topic -> 6-scene story (Gemini) -> one picture per scene (Pollinations)
-> one voice recording per scene (edge-tts) -> soothing generated music -> captioned 1080x1920 video with
slow zoom/pan (ffmpeg) -> optional auto-post to Instagram.

How the story stays consistent: Gemini writes six scenes in order (hook, problem, turning point, care, happy
ending, call to adopt/foster/volunteer). Every scene has its own narration line, caption and a picture description of
exactly what that line says. Each line is recorded separately, so the picture and caption change exactly when
that line is spoken. The background music is created from scratch (no copyright issues) and dips under the voice.
It runs on GitHub Actions, so nothing needs to stay switched on at home.

## Setup (about 20 minutes)
1. Create a GitHub account and a **public** repository. Upload everything in this folder, keeping the
   `.github/workflows/daily.yml` path. (Public is needed for free Actions minutes and for the public video link.)
2. Get a free Gemini API key (Google AI Studio). In the repo: Settings -> Secrets and variables -> Actions ->
   New repository secret -> `GEMINI_API_KEY`.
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
- Optional secret `POLLINATIONS_TOKEN`: a key from the image service, which its docs say removes the small logo. If the key has no credit or is rejected, the run says so in the log and carries on in the free anonymous mode (logo may stay).

## What was tested, and what was not
- Tested here: video assembly (1080x1920, H.264/AAC, captions, AI label), topic queue, script validation and
  retry, auto-refill, and the posting sequence using stand-ins for the network.
- NOT tested live (my workspace cannot reach them): Gemini, Pollinations, edge-tts, Instagram's API.
  Expect to fix small things on the first real run; the run log shows exactly where.

## Known limits
- Free images come from Pollinations: anonymous, about one image per 45 seconds, small (432x768, upscaled so
  slightly soft), may carry a small logo, best-effort with no uptime guarantee, and I did not review its licence
  terms for monetised use. Gemini's free tier does not include image generation.
- The result is a gentle storybook slideshow with zoom/pan, not real animation.
- Instagram tokens expire (about every 60 days); refresh the `IG_ACCESS_TOKEN` secret before then.
- GitHub may pause scheduled runs after long repo inactivity. Check the Actions tab now and then.
- Posting with the API may require your Meta app to be in a mode that allows publishing; confirm in Meta's docs.

## Safety rules built in
Every video carries an "AI-generated story" label; scripts that mention donations, payment apps or guarantees
are rejected and regenerated; image requests use the provider's safe mode. No human reviews each reel, so for the
first week leave `AUTO_POST` off and check the downloaded reels before trusting it.
