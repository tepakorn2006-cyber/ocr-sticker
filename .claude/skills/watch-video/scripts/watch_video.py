#!/usr/bin/env python3
"""Watch a video for Claude: download it, cut frame sheets, transcribe the speech.

Usage:
    python3 watch_video.py <url-or-file> [--out DIR] [--lang th] [--model large-v3-turbo]
                           [--frames 36] [--fast]

Output (in --out, default ./watch-video-out/<id>):
    info.md          title, uploader, duration, caption/description
    sheet_NN.jpg     frame contact sheets (4 x 3 frames, timestamp burned into each frame)
    transcript.txt   speech with [mm:ss] timestamps
    transcript.srt   the same as subtitles
    subs.*.vtt       the platform's own subtitles, when the video has them

Everything runs locally. Only the video download and the one-time Whisper model
download touch the network. No audio is sent to any API.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys


def ensure_packages():
    missing = []
    try:
        import yt_dlp  # noqa: F401
    except ImportError:
        missing.append("yt-dlp")
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        missing.append("faster-whisper")
    if missing:
        print(f"installing {' '.join(missing)} ...", file=sys.stderr)
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", *missing], check=True)
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        sys.exit("ffmpeg/ffprobe not found: install ffmpeg first (apt-get install -y ffmpeg)")


def run(cmd):
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


def download(url, out):
    import yt_dlp

    opts = {
        "outtmpl": os.path.join(out, "video.%(ext)s"),
        "format": "bv*[height<=720]+ba/b[height<=720]/b",
        "merge_output_format": "mp4",
        "writesubtitles": True,
        "writeautomaticsub": True,
        "subtitleslangs": ["th", "th.*", "en", "en.*"],
        "subtitlesformat": "vtt",
        "quiet": True,
        "noprogress": True,
        "no_warnings": True,
        "ignoreerrors": False,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    path = None
    for f in os.listdir(out):
        if f.startswith("video.") and not f.endswith(".vtt"):
            path = os.path.join(out, f)
        elif f.startswith("video.") and f.endswith(".vtt"):
            os.replace(os.path.join(out, f), os.path.join(out, "subs" + f[len("video"):]))
    if not path:
        sys.exit("download failed: no video file")
    return path, info


def duration_of(path):
    return float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                      "-of", "csv=p=0", path]).strip())


def make_sheets(path, out, dur, frames):
    interval = max(1.0, dur / max(1, frames))
    font = None
    for cand in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                 "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
                 "C:/Windows/Fonts/arialbd.ttf",
                 "/System/Library/Fonts/Supplemental/Arial Bold.ttf"):
        if os.path.exists(cand):
            font = cand
            break
    stamp = ""
    if font:
        f = font.replace("\\", "/").replace(":", "\\:")
        stamp = (f",drawtext=fontfile='{f}':text='%{{pts\\:hms}}':x=6:y=6:fontsize=22:"
                 "fontcolor=yellow:box=1:boxcolor=black@0.6")
    vf = f"fps=1/{interval:.3f},scale=320:-2{stamp},tile=4x3"
    for f in os.listdir(out):
        if f.startswith("sheet_"):
            os.remove(os.path.join(out, f))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", path, "-vf", vf,
                    "-q:v", "3", os.path.join(out, "sheet_%02d.jpg")], check=True)
    return interval, sorted(f for f in os.listdir(out) if f.startswith("sheet_"))


def load_audio(path):
    import numpy as np

    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", "16000",
                          "-f", "s16le", "-"], check=True, capture_output=True).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0


def ts(sec, srt=False):
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if srt:
        return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int((s % 1) * 1000):03d}"
    return f"{int(h)}:{int(m):02d}:{int(s):02d}" if h else f"{int(m):02d}:{int(s):02d}"


def build_prompt(info):
    # Vocabulary hints (names, model numbers, hashtags) make Whisper spell them right.
    text = " ".join(filter(None, [info.get("title"), info.get("description")]))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:400] or None


def transcribe(path, out, lang, model_name, prompt):
    from faster_whisper import WhisperModel

    audio = load_audio(path)
    threads = os.cpu_count() or 4
    model = WhisperModel(model_name, device="cpu", compute_type="int8", cpu_threads=threads)
    segments, info = model.transcribe(
        audio,
        language=lang or None,
        beam_size=5,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 400},
        condition_on_previous_text=False,  # stops one bad segment poisoning the rest
        initial_prompt=prompt,
        temperature=[0.0, 0.2, 0.4],
        compression_ratio_threshold=2.2,
        no_speech_threshold=0.6,
    )
    lines, srt = [], []
    for i, s in enumerate(segments, 1):
        text = s.text.strip()
        if not text:
            continue
        lines.append(f"[{ts(s.start)}] {text}")
        srt.append(f"{i}\n{ts(s.start, True)} --> {ts(s.end, True)}\n{text}\n")
    with open(os.path.join(out, "transcript.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    with open(os.path.join(out, "transcript.srt"), "w", encoding="utf-8") as f:
        f.write("\n".join(srt))
    return info.language, len(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("source", help="video URL or local file")
    ap.add_argument("--out", help="output folder")
    ap.add_argument("--lang", default=None, help="speech language code, e.g. th or en (default: detect)")
    ap.add_argument("--model", default="large-v3-turbo",
                    help="Whisper model: large-v3-turbo (default, accurate), large-v3 (most accurate, slow), small (fast)")
    ap.add_argument("--fast", action="store_true", help="use the small model (quick but less accurate)")
    ap.add_argument("--frames", type=int, default=36, help="about how many frames to sample (default 36)")
    ap.add_argument("--no-audio", action="store_true", help="frames only, skip transcription")
    a = ap.parse_args()

    ensure_packages()
    is_file = os.path.exists(a.source)
    if is_file:
        vid_id = os.path.splitext(os.path.basename(a.source))[0]
    else:
        vid_id = re.sub(r"[^A-Za-z0-9]+", "-", a.source.split("?")[0].rstrip("/").split("/")[-1])[:40] or "video"
    out = os.path.abspath(a.out or os.path.join("watch-video-out", vid_id))
    os.makedirs(out, exist_ok=True)

    if is_file:
        path, info = os.path.abspath(a.source), {"title": os.path.basename(a.source)}
    else:
        print("downloading ...", file=sys.stderr)
        path, info = download(a.source, out)

    dur = duration_of(path)
    interval, sheets = make_sheets(path, out, dur, a.frames)

    with open(os.path.join(out, "info.md"), "w", encoding="utf-8") as f:
        f.write(f"# {info.get('title') or ''}\n\n")
        for k in ("uploader", "channel", "upload_date", "webpage_url", "view_count", "like_count"):
            if info.get(k):
                f.write(f"- {k}: {info[k]}\n")
        f.write(f"- duration: {ts(dur)}\n- frame every: {interval:.1f} s\n\n")
        if info.get("description"):
            f.write("## Description\n\n" + info["description"] + "\n")

    lang, nseg = None, 0
    if not a.no_audio:
        model = "small" if a.fast else a.model
        print(f"transcribing with {model} ...", file=sys.stderr)
        lang, nseg = transcribe(path, out, a.lang, model, build_prompt(info))

    subs = sorted(f for f in os.listdir(out) if f.startswith("subs"))
    print(json.dumps({
        "out": out,
        "duration_s": round(dur, 1),
        "frame_interval_s": round(interval, 1),
        "sheets": [os.path.join(out, s) for s in sheets],
        "transcript": os.path.join(out, "transcript.txt") if nseg else None,
        "language": lang,
        "segments": nseg,
        "platform_subtitles": [os.path.join(out, s) for s in subs],
        "info": os.path.join(out, "info.md"),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
