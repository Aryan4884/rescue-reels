# Free image-model bake-off

Same 6 detailed scene prompts -> every free image tool -> a blind AI judge scores them.

## Automatic (runs on GitHub, free)
Add any of these as repository secrets (more keys = more contestants). `GEMINI_API_KEY` is required for the judge.

| Secret | Gets you | Where (free) |
|---|---|---|
| `HF_TOKEN` | FLUX.1-schnell and SDXL on Hugging Face | huggingface.co -> Settings -> Access Tokens (read/inference) |
| `CF_ACCOUNT_ID` + `CF_API_TOKEN` | FLUX.1-schnell and SDXL on Cloudflare Workers AI | dash.cloudflare.com -> Workers AI -> use REST API |
| `POLLINATIONS_TOKEN` | Pollinations (optional) | you already have one |

## Manual contestants (ChatGPT, Gemini app, Meta AI, Copilot, Leonardo...)
These have no free API, so generate by hand: paste each prompt from `scenes.json` (add the `character` and `style` text), save the pictures as `scene_1.png` ... `scene_6.png`, and upload them to `bakeoff/manual/<ToolName>/` on GitHub (Add file -> Upload files). Each folder becomes one contestant.

## Run
Actions tab -> "Image bake-off" -> Run workflow. Download the `bakeoff-results` artifact: `report.md` (ranking), `contact_sheet.jpg` (all pictures side by side), `results.json`.

## How the judge stays fair
Candidates are anonymous (A, B, C), shuffled, and scored twice in different orders. Scores cover prompt match, anatomy, character match, art quality, reel suitability and absence of text/watermarks, plus one series-consistency score. It is an AI judge on one scene set, so use it to shortlist, then trust your own eyes.
