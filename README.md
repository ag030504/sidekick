# Sidekick

Paste any hands-on YouTube tutorial. Sidekick watches you follow it, and stops you the moment you go wrong.

- **Live demo:** https://sidekick-75ukxyufsa-as.a.run.app
- **Demo video:** [TODO: video link]

## Why

Learning a hands-on skill from video means pausing, rewinding and guessing, because a video cannot see you. Sidekick turns the tutorial into a coach that watches you and corrects you in the teacher's own method. The demo teaches the Chinese character 永, which calligraphy students traditionally learn first because it contains the basic strokes.

## How it works

```text
YouTube URL -> step script -> live webcam -> learner pauses -> 4 frames -> verdict
  -> spoken message + tutorial jumps to the right second + arrow/box drawn on the live feed
```

Where Gemini does the work:

| Part | Model & settings | Role |
| --- | --- | --- |
| Step script | `gemini-4-neon`, structured output | Watches the public YouTube video directly (what is shown and said) and returns steps with timestamps, what a correct result looks like, and common mistakes. A hand-checked script is preloaded for the demo video. |
| Frame check | `gemini-4-hydrogen`, structured output, media resolution `MEDIUM`, thinking `LOW` | Compares 4 recent frames to the current step and returns a verdict, a short spoken message, a tutorial seek second, and annotations. |
| Annotations | Gemini spatial understanding | Returns points, boxes, and arrows in 0–1000 coordinates on the last frame, drawn over the live feed. |

Deployed on Cloud Run as a single container: FastAPI serves the API at `/api` and the built React frontend at `/`.

## How we checked it

**Method:** We filmed 16 short clips from above of one person writing 永 with a marker: 10 with a deliberate mistake (each one from the step script's `common_mistakes` list) and 6 correct. `eval/run_eval.py` extracts 4 frames from each clip the same way the app does and calls the same check function twice: **Sidekick** (with the step script) and **Baseline** (same model and settings, same instructions, but given only the tutorial title, not the step script).

**Results** (media resolution `MEDIUM`, thinking `LOW`):

| Config | Mistakes caught | False alarms | Unsure | Median latency | p90 latency |
| --- | --- | --- | --- | --- | --- |
| Sidekick | 8/10 | 0/6 | 0 | 4.9 s | 7.1 s |
| Baseline | 2/10 | 0/6 | 0 | 3.6 s | 4.8 s |

On mistakes the step script anticipates, Sidekick caught 8 of 10; plain Gemini caught 2. Both had 0/6 false alarms.

**Repeat runs:** [TODO: range over 3 runs]

**Limits:** This is a small set (16 clips) covering one task, one person, and one camera setup, using the same model family for both configs, with each clip run once per config so far. Unlisted mistakes were not systematically tested; in a spot check, a dot slanted the wrong way (not in the list) was missed. Framing also matters: the character must fill much of the frame.

## Settings we tried

| Media resolution | Sidekick caught | Baseline caught | Sidekick median latency |
| --- | --- | --- | --- |
| `MEDIUM` | 8/10 | 2/10 | 4.9 s |
| `LOW` | 7/10 | 3/10 | 4.5 s |

`LOW` saved about 0.4 s and cost one catch, so we kept `MEDIUM`. `MINIMAL` thinking is not supported by `gemini-4-hydrogen`; `LOW` is the lowest available. Single runs vary by about one clip.

## Run it locally

**Prerequisites:** Python 3.12 and Node.

1. Configure your Gemini API key:

   ```bash
   cp .env.example backend/.env
   ```

   Edit `backend/.env` and set `GEMINI_API_KEY`.

2. Start the backend (listens on port 8080):

   ```bash
   cd backend
   python3.12 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   uvicorn app.main:app --reload --port 8080 --env-file .env
   ```

3. Start the frontend in a second terminal (Vite proxies `/api` to `http://localhost:8080`):

   ```bash
   cd frontend
   npm install
   npm run dev
   ```

4. Run the evaluation script (from the repo root):

   ```bash
   backend/.venv/bin/pip install -r eval/requirements.txt
   set -a && source backend/.env && set +a
   backend/.venv/bin/python eval/run_eval.py
   ```

   Recorded clips are not included in the repository (`eval/clips/` is git-ignored).

## Deploy

[TODO: deploy command]

## Privacy

When you pause, a few webcam frames are sent to the Gemini API for analysis. Sidekick does not store them. Eval clips are not in the repo.

## Team & License

- **Team:** Aditi and Jonathan
- **License:** [MIT](LICENSE)
