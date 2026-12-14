#!/usr/bin/env python3
"""ReelBot: Hindi motivation reels -> Instagram, on autopilot.

Usage:
  python reelbot.py preview            # make the next reel only (out/reel.mp4), no posting
  python reelbot.py run                # make + post the next reel, then mark it as posted
  python reelbot.py preview --id 7     # make a specific script
  python reelbot.py preview --no-tts   # silent test reel (no internet voice needed)

Settings come from environment variables (GitHub Secrets / Variables). See README.md.
"""
import argparse
import asyncio
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import requests

import fx

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
FONTS = ROOT / "fonts" if (ROOT / "fonts").is_dir() else ROOT
MUSIC = ROOT / "music"
SCRIPTS = ROOT / "scripts.json"
STATE = ROOT / "posted.json"

W, H, FPS = 1080, 1920, 30
END_CARD = 2.6  # seconds of "Follow" card after the voice ends
FONT_NAME = "Noto Sans Devanagari ExtraBold"


def env(name, default=None):
    v = os.environ.get(name, "").strip()
    return v if v else default


def log(*a):
    print("[reelbot]", *a, flush=True)


def sh(cmd):
    log(" ".join(str(c) for c in cmd[:6]), "...")
    subprocess.run(cmd, check=True)


def duration_of(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True).stdout.strip()
    return float(out)


# ---------------------------------------------------------------- scripts / state

def load_state():
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {"posted": []}


def save_state(state):
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def generate_script_with_claude(existing):
    """Optional: write a fresh script with the Claude API when the list runs out."""
    key = env("ANTHROPIC_API_KEY")
    if not key:
        return None
    recent = "\n".join(s["text"] for s in existing[-10:])
    prompt = (
        "Write ONE new Hindi (Devanagari) motivational Instagram reel voiceover, 45-60 words, "
        "spoken style, strong first line as a hook, no emojis, no hashtags. It must not repeat these:\n"
        f"{recent}\n\n"
        'Reply with JSON only: {"text": "...", "keywords": ["2-3 word english stock video search", "another"], '
        '"caption": "one short Hinglish line in Roman script"}'
    )
    r = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
        json={"model": env("CLAUDE_MODEL", "claude-haiku-5-5"), "max_tokens": 600,
              "messages": [{"role": "user", "content": prompt}]},
        timeout=60)
    r.raise_for_status()
    raw = r.json()["content"][0]["text"]
    data = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
    data["id"] = max(s["id"] for s in existing) + 1
    return data


def pick_script(script_id=None):
    scripts = json.loads(SCRIPTS.read_text(encoding="utf-8"))
    if script_id is not None:
        return next(s for s in scripts if s["id"] == script_id)
    posted = set(load_state()["posted"])
    for s in scripts:
        if s["id"] not in posted:
            return s
    new = generate_script_with_claude(scripts)
    if new:
        scripts.append(new)
        SCRIPTS.write_text(json.dumps(scripts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        log("generated new script", new["id"])
        return new
    log("All scripts posted; starting again from the top (add more to scripts.json).")
    st = load_state()
    st["posted"] = []
    save_state(st)
    return scripts[0]


# ---------------------------------------------------------------- voice + caption timing

async def _tts(text, mp3_path):
    import edge_tts
    comm = edge_tts.Communicate(
        text, env("VOICE", "hi-IN-MadhurNeural"),
        rate=env("VOICE_RATE", "+16%"), pitch=env("VOICE_PITCH", "-2Hz"), boundary="WordBoundary")
    words = []
    with open(mp3_path, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                start = chunk["offset"] / 1e7
                words.append({"w": chunk["text"], "start": start, "end": start + chunk["duration"] / 1e7})
    return words


def make_voice(text, no_tts=False):
    mp3 = OUT / "voice.mp3"
    if no_tts:
        dur = max(8.0, len(text) / 14.0)
        sh(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
            "-t", f"{dur:.2f}", str(mp3)])
        return mp3, []
    for attempt in range(3):
        try:
            words = asyncio.run(_tts(text, mp3))
            return mp3, words
        except Exception as e:  # network hiccups
            log("TTS failed, retrying:", e)
            time.sleep(5)
    raise RuntimeError("Voice generation failed 3 times")


def caption_chunks(text, words, total):
    """Group words into 1-3 word chunks with start/end times."""
    tokens = text.split()
    if not words:  # spread evenly by length
        weights = [len(t) + 2 for t in tokens]
        scale = (total - 0.4) / sum(weights)
        t, words = 0.2, []
        for tok, wt in zip(tokens, weights):
            words.append({"w": tok, "start": t, "end": t + wt * scale})
            t += wt * scale
    else:  # re-attach punctuation from the script text to the spoken words
        it = iter(tokens)
        for w in words:
            for tok in it:
                if w["w"] in tok or tok.strip("।,?!.") in w["w"]:
                    w["w"] = tok
                    break
    chunks, cur = [], []
    for w in words:
        cur.append(w)
        ends_clause = w["w"][-1:] in "।,?!."
        if len(cur) >= 2 or ends_clause or len(" ".join(x["w"] for x in cur)) > 12:
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    out = []
    for i, c in enumerate(chunks):
        start = c[0]["start"]
        end = chunks[i + 1][0]["start"] if i + 1 < len(chunks) else total
        out.append((start, end, [(x["w"].strip("।,"), x["start"], x["end"]) for x in c]))
    return out


def ass_time(t):
    t = max(0.0, t)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def hook_line(text):
    for sep in ("?", "।", ",", "."):
        i = text.find(sep)
        if 0 < i < 60:
            return text[: i + (1 if sep == "?" else 0)].strip()
    words = text.split()
    return " ".join(words[:5])


def write_ass(chunks, path, handle=None, hook=None):
    accent = env("ACCENT_COLOR", "&H0033D4FF")  # ASS colour is &HAABBGGRR -> warm yellow
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 0", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
        "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        # karaoke: words turn from white (secondary) to accent (primary) as they are spoken
        f"Style: Cap,{FONT_NAME},138,{accent},&H00FFFFFF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,8,4,5,70,70,0,1",
        f"Style: Hook,{FONT_NAME},104,&H00FFFFFF,&H00FFFFFF,&H101F1FD9,&H00000000,0,0,0,0,100,100,0,0,3,22,0,8,90,90,300,1",
        f"Style: End,{FONT_NAME},96,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,7,3,5,70,70,0,1",
        f"Style: Handle,{FONT_NAME},44,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,3,0,2,40,40,170,1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    pop = r"{\fscx70\fscy70\t(0,90,\fscx108\fscy108)\t(90,150,\fscx100\fscy100)}"
    for s, e, words in chunks:
        parts, cursor = [], s
        for w, ws, we in words:
            lead = max(0, round((ws - cursor) * 100))
            dur = max(5, round((we - ws) * 100))
            if lead:
                parts.append(r"{\k%d}" % lead)
            parts.append(r"{\kf%d}%s " % (dur, w))
            cursor = ws + dur / 100
        lines.append(f"Dialogue: 0,{ass_time(s)},{ass_time(e)},Cap,,0,0,0,,{pop}{''.join(parts).strip()}")
    if hook:
        lines.append(f"Dialogue: 1,{ass_time(0)},{ass_time(2.6)},Hook,,0,0,0,,"
                     r"{\fad(0,200)\fscx150\fscy150\t(0,160,\fscx100\fscy100)\t(160,260,\fscx106\fscy106)"
                     r"\t(260,360,\fscx100\fscy100)}" + hook)
    if handle:
        lines.append(f"Dialogue: 0,{ass_time(0)},{ass_time(chunks[-1][1])},Handle,,0,0,0,,{handle}")
        end = chunks[-1][1]
        lines.append(f"Dialogue: 2,{ass_time(end)},{ass_time(end + END_CARD)},End,,0,0,0,,"
                     r"{\fad(200,0)\fscx85\fscy85\t(0,220,\fscx100\fscy100)}"
                     r"Follow करें\N{\c&H0033D4FF&}" + handle + r"{\c&H00FFFFFF&}\N{\fs60}रोज़ की motivation के लिए")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- background video

def _download(url, dest):
    with requests.get(url, stream=True, timeout=120) as d:
        d.raise_for_status()
        with open(dest, "wb") as f:
            shutil.copyfileobj(d.raw, f)


def pixabay_clips(keywords, need):
    key = env("PIXABAY_API_KEY")
    if not key:
        return []
    files, seen = [], set()
    for q in keywords + ["motivation", "sunrise mountain", "city night"]:
        try:
            r = requests.get("https://pixabay.com/api/videos/",
                             params={"key": key, "q": q, "per_page": 20, "safesearch": "true"}, timeout=30)
            r.raise_for_status()
        except Exception as e:
            log("pixabay search failed:", e)
            continue
        hits = [h for h in r.json().get("hits", []) if h["id"] not in seen and h.get("duration", 0) >= 5]
        random.shuffle(hits)
        for h in hits[:2]:
            v = h.get("videos", {})
            pick = next((v[k] for k in ("large", "medium") if v.get(k, {}).get("url") and v[k].get("height", 0) >= 720), None)
            if not pick:
                continue
            seen.add(h["id"])
            dest = OUT / f"bg_{len(files)}.mp4"
            try:
                _download(pick["url"], dest)
            except Exception as e:
                log("download failed:", e)
                continue
            files.append(dest)
            if len(files) >= need:
                return files
    return files


CREDITS = []  # photo credits for the caption (needed for CC BY / BY-SA photos)
UA = {"User-Agent": "ReelBot/1.0 (personal motivation reels; github.com/sadanandpaswan-2025/reelbot)"}


def _save_image(url, dest):
    try:
        with requests.get(url, stream=True, timeout=60, headers=UA) as d:
            d.raise_for_status()
            with open(dest, "wb") as f:
                shutil.copyfileobj(d.raw, f)
        subprocess.run(["ffprobe", "-v", "error", str(dest)], check=True, capture_output=True)
        return True
    except Exception as e:
        log("image download failed:", e)
        dest.unlink(missing_ok=True)
        return False


def openverse_images(keywords, need):
    """Free openly-licensed photos via Openverse (no API key)."""
    files, seen = [], set()
    for q in keywords + ["sunrise mountain", "running athlete", "city night", "road journey"]:
        try:
            r = requests.get("https://api.openverse.org/v1/images/",
                             params={"q": q, "license": "cc0,pdm,by,by-sa", "page_size": 20,
                                     "mature": "false", "category": "photograph"},
                             headers=UA, timeout=30)
            r.raise_for_status()
        except Exception as e:
            log("openverse search failed:", e)
            continue
        hits = [h for h in r.json().get("results", [])
                if h.get("url") and h["url"] not in seen and (h.get("height") or 0) >= 900]
        random.shuffle(hits)
        for h in hits[:3]:
            seen.add(h["url"])
            dest = OUT / f"bg_{len(files)}.jpg"
            if not _save_image(h["url"], dest):
                continue
            if (h.get("license") or "") not in ("cc0", "pdm"):
                CREDITS.append(f"{h.get('creator') or 'Unknown'} ({(h.get('license') or '').upper()})")
            files.append(dest)
            if len(files) >= need:
                return files
    return files


def commons_images(keywords, need):
    """Photos from Wikimedia Commons (no API key). Credits go into the caption."""
    files, seen = [], set()
    for q in keywords + ["sunrise mountain", "marathon runner", "city skyline night"]:
        try:
            r = requests.get("https://commons.wikimedia.org/w/api.php", headers=UA, timeout=30, params={
                "action": "query", "format": "json", "generator": "search",
                "gsrsearch": f"filetype:bitmap {q}", "gsrnamespace": 6, "gsrlimit": 25,
                "prop": "imageinfo", "iiprop": "url|size|extmetadata", "iiurlwidth": 1200})
            r.raise_for_status()
        except Exception as e:
            log("commons search failed:", e)
            continue
        pages = list(r.json().get("query", {}).get("pages", {}).values())
        random.shuffle(pages)
        got = 0
        for pg in pages:
            if got >= 3:
                break
            info = (pg.get("imageinfo") or [{}])[0]
            url = info.get("thumburl")
            meta = info.get("extmetadata", {})
            lic = (meta.get("LicenseShortName", {}).get("value") or "")
            if not url or url in seen or (info.get("height") or 0) < 900:
                continue
            if not any(x in lic.upper() for x in ("CC0", "PUBLIC DOMAIN", "CC BY")) or "NC" in lic.upper():
                continue
            seen.add(url)
            dest = OUT / f"bg_{len(files)}.jpg"
            if not _save_image(url, dest):
                continue
            artist = re.sub(r"<[^>]+>", "", meta.get("Artist", {}).get("value") or "").strip()[:40]
            if "CC BY" in lic.upper():
                CREDITS.append(f"{artist or 'Wikimedia Commons'} ({lic}, Wikimedia Commons)")
            files.append(dest)
            got += 1
            if len(files) >= need:
                return files
    return files


def pexels_clips(keywords, need):
    key = env("PEXELS_API_KEY")
    if not key:
        return []
    files, seen = [], set()
    for q in keywords + ["motivation", "sunrise"]:
        try:
            r = requests.get("https://api.pexels.com/videos/search",
                             params={"query": q, "orientation": "portrait", "size": "medium", "per_page": 12},
                             headers={"Authorization": key}, timeout=30)
            r.raise_for_status()
        except Exception as e:
            log("pexels search failed:", e)
            continue
        vids = [v for v in r.json().get("videos", []) if v["id"] not in seen and v.get("duration", 0) >= 5]
        random.shuffle(vids)
        for v in vids[:2]:
            best = [f for f in v["video_files"] if f.get("height") and f["height"] >= f.get("width", 0)
                    and f["height"] >= 1280 and f.get("file_type") == "video/mp4"]
            if not best:
                continue
            best.sort(key=lambda f: abs(f["height"] - 1920))
            seen.add(v["id"])
            dest = OUT / f"bg_{len(files)}.mp4"
            with requests.get(best[0]["link"], stream=True, timeout=120) as d:
                d.raise_for_status()
                with open(dest, "wb") as f:
                    shutil.copyfileobj(d.raw, f)
            files.append(dest)
            if len(files) >= need:
                return files
    return files


def build_video(script, voice, ass_path, no_bg=False):
    total = duration_of(voice) + END_CARD
    n = max(4, min(10, int(total // 2.4)))  # a new shot roughly every 2.4 s
    kw = script.get("keywords", [])
    clips = []
    if not no_bg:
        clips = pixabay_clips(kw, max(3, n // 2)) or pexels_clips(kw, max(3, n // 2))
        if not clips:
            clips = openverse_images(kw, n)
            if len(clips) < n:
                clips += commons_images(kw, n - len(clips))
    if not no_bg:
        log(f"background clips: {len(clips)}")
    final = OUT / "reel.mp4"

    inputs, filters = [], []
    if clips:
        seg = total / len(clips)
        for i, c in enumerate(clips):
            flash = f"fade=t=in:st=0:d=0.18:color=white," if i else ""
            if c.suffix == ".jpg":  # still photo: punchy zoom-in (zoom-out on alternate shots)
                inputs += ["-loop", "1", "-framerate", str(FPS), "-t", f"{seg:.3f}", "-i", str(c)]
                frames = max(2, int(seg * FPS))
                z = (f"1.0+0.22*on/{frames}" if i % 2 == 0 else f"1.22-0.22*on/{frames}")
                filters.append(f"[{i}:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                               f"scale={int(W*1.5)}:{int(H*1.5)},"
                               f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:"
                               f"s={W}x{H}:fps={FPS},setsar=1,{flash}format=yuv420p[v{i}]")
                continue
            inputs += ["-stream_loop", "-1", "-t", f"{seg:.3f}", "-i", str(c)]
            zoom = 1.12
            filters.append(f"[{i}:v]scale={int(W*zoom)}:{int(H*zoom)}:force_original_aspect_ratio=increase,"
                           f"crop={W}:{H}:x='(in_w-{W})/2+(in_w-{W})/2*sin(t/{seg:.2f}*1.2)*{1 if i % 2 else -1}':"
                           f"y='(in_h-{H})/2',setsar=1,fps={FPS},{flash}format=yuv420p[v{i}]")
        filters.append("".join(f"[v{i}]" for i in range(len(clips))) + f"concat=n={len(clips)}:v=1:a=0[bg]")
        vin = len(clips)
    else:  # text + animated gradient background
        c1, c2 = random.choice([("0x0b1a2e", "0x3a1c12"), ("0x050a14", "0x1e3a4a"),
                                ("0x120818", "0x3a2410"), ("0x07161a", "0x2a1a3a")])
        inputs += ["-f", "lavfi", "-t", f"{total:.3f}", "-i",
                   f"gradients=s={W}x{H}:r={FPS}:c0={c1}:c1={c2}:speed=0.008:type=linear"]
        filters.append("[0:v]format=yuv420p[bg]")
        vin = 1

    inputs += ["-i", str(voice)]
    vi = vin
    music = sorted(MUSIC.glob("*.mp3")) if MUSIC.exists() else []
    if env("NO_MUSIC"):
        music_file = None
    elif music:
        music_file = random.choice(music)
    else:
        music_file = fx.make_music(total, OUT / "music.wav", seed=script.get("id"))
    if music_file:
        inputs += ["-stream_loop", "-1", "-i", str(music_file)]
        vol = env("MUSIC_VOLUME", "0.55")
        # music ducks down while the voice speaks, and rises in the gaps and the end card
        filters.append(f"[{vi}:a]apad=whole_dur={total:.3f},asplit=2[vo][key];"
                       f"[{vi + 1}:a]atrim=0:{total:.3f},volume={vol}[m0];"
                       f"[m0][key]sidechaincompress=threshold=0.02:ratio=8:attack=15:release=350[m];"
                       f"[vo][m]amix=inputs=2:duration=first:normalize=0,aresample=48000[a]")
    else:
        filters.append(f"[{vi}:a]apad=whole_dur={total:.3f},aresample=48000[a]")

    # floating lights + warm light-leak, screen-blended on top
    fx.make_light_overlay(total, OUT / "fx.mp4", fps=FPS, seed=script.get("id"))
    inputs += ["-i", str(OUT / "fx.mp4")]
    fxi = len([x for x in inputs if x == "-i"]) - 1

    sub = str(ass_path).replace(":", r"\:")
    fonts = str(FONTS).replace(":", r"\:")
    look = "eq=brightness=-0.16:saturation=1.1:contrast=1.05," if clips else "eq=contrast=1.05,"
    inputs += ["-f", "lavfi", "-t", f"{total:.3f}", "-i", f"color=c=0xFFD433:s={W}x14:r={FPS}"]
    bar = len([x for x in inputs if x == "-i"]) - 1
    filters.append(f"[{fxi}:v]scale={W}:{H},format=gbrp[lights]")
    filters.append(f"[bg]{look}format=gbrp[base]")
    filters.append(f"[base][lights]blend=all_mode=screen:shortest=1,format=yuv420p,"
                   f"vignette=PI/4,noise=alls=7:allf=t,"
                   f"ass={sub}:fontsdir={fonts}:shaping=complex[txt]")
    filters.append(f"[txt][{bar}:v]overlay=x='-W+W*t/{total:.3f}':y=H-14:eval=frame:shortest=1[v]")

    sh(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(filters),
        "-map", "[v]", "-map", "[a]", "-t", f"{total:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-profile:v", "high", "-pix_fmt", "yuv420p",
        "-r", str(FPS), "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-movflags", "+faststart", str(final)])
    return final


def make_reel(script, no_tts=False, no_bg=False):
    OUT.mkdir(exist_ok=True)
    for old in list(OUT.glob("bg_*.mp4")) + list(OUT.glob("bg_*.jpg")) + list(OUT.glob("fx.mp4")):
        old.unlink()
    CREDITS.clear()
    log(f"script #{script['id']}")
    voice, words = make_voice(script["text"], no_tts)
    total = duration_of(voice)
    chunks = caption_chunks(script["text"], words, total)
    ass = OUT / "captions.ass"
    write_ass(chunks, ass, env("HANDLE", "@sadda.sagar"), hook_line(script["text"]))
    video = build_video(script, voice, ass, no_bg)
    tags = env("HASHTAGS", "#motivation #hindimotivation #motivationalquotes #success #mindset")
    handle = env("HANDLE", "@sadda.sagar")
    cta = ("\n\n💬 Agar ye baat dil ko chhu gayi to comment mein 'हाँ' likho"
           + (f"\n🔔 Roz ki motivation ke liye follow karo {handle}" if handle else ""))
    credit = ("\n\n📸 " + "; ".join(dict.fromkeys(CREDITS))[:600]) if CREDITS else ""
    caption = f"{script.get('caption', '')}{cta}\n\n{tags}{credit}".strip()
    (OUT / "caption.txt").write_text(caption, encoding="utf-8")
    log(f"done: {video} ({duration_of(video):.1f}s)")
    return video, caption


# ---------------------------------------------------------------- Instagram

def ig_base():
    ver = env("IG_API_VERSION", "v27.0")
    if env("IG_LOGIN", "instagram") == "facebook":
        return f"https://graph.facebook.com/{ver}"
    return f"https://graph.instagram.com/{ver}"


def ig_call(method, url, **kw):
    r = requests.request(method, url, timeout=120, **kw)
    if r.status_code >= 400:
        raise RuntimeError(f"Instagram API error {r.status_code}: {r.text[:500]}")
    return r.json()


def host_video_on_github(video, script_id):
    """Upload the reel to a GitHub Release so Instagram can fetch it by URL."""
    repo = env("GITHUB_REPOSITORY")
    if not repo:
        raise RuntimeError("No public video URL: run inside GitHub Actions, or set IG_LOGIN=facebook")
    name = f"reel-{script_id}-{int(time.time())}.mp4"
    dest = OUT / name
    shutil.copy(video, dest)
    if subprocess.run(["gh", "release", "view", "reels"], capture_output=True).returncode != 0:
        sh(["gh", "release", "create", "reels", "--title", "Reels", "--notes", "Auto-uploaded reels"])
    sh(["gh", "release", "upload", "reels", str(dest), "--clobber"])
    return f"https://github.com/{repo}/releases/download/reels/{name}"


def post_to_instagram(video, caption, script_id):
    ig_id, token = env("IG_USER_ID"), env("IG_ACCESS_TOKEN")
    if not ig_id or not token:
        raise RuntimeError("Set IG_USER_ID and IG_ACCESS_TOKEN")
    base = ig_base()
    if env("IG_LOGIN", "instagram") == "facebook":
        c = ig_call("POST", f"{base}/{ig_id}/media", data={
            "media_type": "REELS", "upload_type": "resumable", "caption": caption,
            "share_to_feed": "true", "access_token": token})
        cid = c["id"]
        ver = env("IG_API_VERSION", "v27.0")
        size = video.stat().st_size
        with open(video, "rb") as f:
            ig_call("POST", f"https://rupload.facebook.com/ig-api-upload/{ver}/{cid}",
                    headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size)},
                    data=f)
    else:
        url = host_video_on_github(video, script_id)
        log("video url:", url)
        c = ig_call("POST", f"{base}/{ig_id}/media", data={
            "media_type": "REELS", "video_url": url, "caption": caption,
            "share_to_feed": "true", "access_token": token})
        cid = c["id"]
    log("container", cid, "processing...")
    for _ in range(40):  # up to ~10 minutes
        time.sleep(15)
        st = ig_call("GET", f"{base}/{cid}", params={"fields": "status_code,status", "access_token": token})
        code = st.get("status_code")
        log("status:", code)
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram could not process the video: {st}")
    else:
        raise RuntimeError("Instagram took too long to process the video")
    pub = ig_call("POST", f"{base}/{ig_id}/media_publish", data={"creation_id": cid, "access_token": token})
    log("PUBLISHED media id:", pub.get("id"))
    return pub.get("id")


def post_to_facebook_page(video, caption):
    """Publish the reel to a Facebook Page (needs FB_PAGE_ID and a Page token)."""
    page_id = env("FB_PAGE_ID")
    token = env("FB_PAGE_TOKEN") or env("IG_ACCESS_TOKEN")
    if not page_id or not token:
        log("Facebook Page not configured, skipping")
        return None
    ver = env("IG_API_VERSION", "v27.0")
    base = f"https://graph.facebook.com/{ver}"
    start = ig_call("POST", f"{base}/{page_id}/video_reels",
                    data={"upload_phase": "start", "access_token": token})
    vid = start["video_id"]
    size = video.stat().st_size
    with open(video, "rb") as f:
        ig_call("POST", f"https://rupload.facebook.com/video-upload/{ver}/{vid}",
                headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size)}, data=f)
    ig_call("POST", f"{base}/{page_id}/video_reels", data={
        "upload_phase": "finish", "video_id": vid, "video_state": "PUBLISHED",
        "description": caption, "access_token": token})
    log("Facebook reel published, video id:", vid)
    return vid


def refresh_instagram_token():
    """Instagram-login tokens last 60 days; refreshing gives a fresh 60 days."""
    token = env("IG_ACCESS_TOKEN")
    if not token or env("IG_LOGIN", "instagram") == "facebook":
        return
    try:
        r = requests.get("https://graph.instagram.com/refresh_access_token",
                         params={"grant_type": "ig_refresh_token", "access_token": token}, timeout=30)
        new = r.json().get("access_token")
        if new:
            (OUT / ".new_token").write_text(new)
            log("token refreshed (valid ~60 more days)")
    except Exception as e:
        log("token refresh skipped:", e)


# ---------------------------------------------------------------- main

def resolve_page_token():
    """With Facebook login, turn the long-lived user token into a Page token (used for IG + FB)."""
    if env("IG_LOGIN", "instagram") != "facebook" or not env("FB_PAGE_ID") or env("FB_PAGE_TOKEN"):
        return
    user_token = env("IG_ACCESS_TOKEN")
    if not user_token:
        return
    ver = env("IG_API_VERSION", "v27.0")
    try:
        r = ig_call("GET", f"https://graph.facebook.com/{ver}/{env('FB_PAGE_ID')}",
                    params={"fields": "access_token", "access_token": user_token})
        if r.get("access_token"):
            os.environ["FB_PAGE_TOKEN"] = r["access_token"]
            os.environ["IG_ACCESS_TOKEN"] = r["access_token"]
            log("using Page token")
    except Exception as e:
        log("could not get Page token, using token as given:", e)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["preview", "run"])
    ap.add_argument("--id", type=int)
    ap.add_argument("--no-tts", action="store_true")
    ap.add_argument("--no-bg", action="store_true", help="text + gradient only, no stock video")
    a = ap.parse_args()

    script = pick_script(a.id)
    video, caption = make_reel(script, a.no_tts, a.no_bg)
    if a.mode == "preview":
        return
    resolve_page_token()
    posted_any = False
    if env("IG_USER_ID"):
        try:
            post_to_instagram(video, caption, script["id"])
            posted_any = True
        except Exception as e:
            log("Instagram failed:", e)
    if env("FB_PAGE_ID"):
        try:
            post_to_facebook_page(video, caption)
            posted_any = True
        except Exception as e:
            log("Facebook failed:", e)
    if not posted_any:
        raise RuntimeError("Nothing was posted (see errors above)")
    state = load_state()
    state["posted"].append(script["id"])
    import datetime
    ist = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
    state["last_date"] = datetime.datetime.now(ist).strftime("%Y-%m-%d")
    save_state(state)
    refresh_instagram_token()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log("ERROR:", e)
        sys.exit(1)
