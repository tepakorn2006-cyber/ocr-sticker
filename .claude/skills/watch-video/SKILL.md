---
name: watch-video
description: Watch a video for the user. Downloads it (TikTok, YouTube, Instagram, X, Facebook, any yt-dlp site, or a local file), samples frames into timestamped contact sheets, and transcribes the speech with local Whisper (accurate for Thai). Use when the user sends a video link or file and wants to know what is in it, a summary, a transcript, or to check something said or shown. Triggers on "ดูคลิป", "ถอดเสียง", "สรุปคลิป", a vt.tiktok.com / youtu.be / instagram.com/reel link.
---

# Watch a video

Everything runs on this machine. Only the video and (once) the Whisper model are downloaded; no audio goes to any API.

## Steps

1. Run the script. Put output in the scratchpad (or a temp folder), never in the repo:

   ```bash
   python3 -I "<this skill folder>/scripts/watch_video.py" "<url or file>" --lang th --out "<scratchpad>/video-<short-id>"
   ```

   - `--lang th` for Thai speech, `--lang en` for English; leave it out to auto-detect.
   - Default model `large-v3-turbo`: accurate, about 2 to 3 minutes per 2-minute clip on 4 CPUs. First run also downloads the model (~1.6 GB).
   - `--fast` uses the small model (quick, poor for Thai). `--model large-v3` is the most accurate and about 3 times slower.
   - Videos longer than ~10 minutes: run it in the background, and raise `--frames` (default 36) only if the visuals matter.
   - `--no-audio` skips transcription.

   It prints JSON with the paths of `info.md`, `sheet_NN.jpg`, `transcript.txt`, and any `platform_subtitles`.

2. Read `info.md` (title, uploader, caption).
3. Read every `sheet_NN.jpg` with the Read tool. Each sheet is 4 × 3 frames in time order, left to right then top to bottom, with the timestamp in the top-left corner of each frame. Note on-screen text, products, tables and anything the speech doesn't say.
4. Read `transcript.txt`. If `platform_subtitles` has a file in the speech language (e.g. `subs.tha-TH.vtt`), read that too: it is usually human-checked. Prefer it for exact words, and use the Whisper transcript for timestamps.
5. Answer what the user asked. For a summary: the main point first, then key details with `[mm:ss]` times, then on-screen facts. Say plainly which parts you are unsure of: words that only Whisper heard, or text too small to read in a frame. If a detail matters, cut one full-size frame with `ffmpeg -ss <sec> -i <video> -frames:v 1 <out>.jpg` and read it.

## When it fails

- **Private or login-only posts** (most Instagram stories, private TikTok, Facebook groups) cannot be downloaded. Ask the user for a screenshot, or to save the video and send the file.
- **`yt-dlp` errors after a site change**: `python3 -m pip install -U yt-dlp` and retry once.
- **ffmpeg missing**: `apt-get install -y ffmpeg` (Linux), `winget install ffmpeg` (Windows), `brew install ffmpeg` (Mac).
- **Model download blocked or slow**: retry with `--fast`, and tell the user the transcript is lower quality.
