"""Generated extras for ReelBot: cinematic background music and a light/bokeh overlay.

Everything here is made from scratch (no downloads, no copyright), so it always works.
"""
import random
import subprocess
import wave

import numpy as np

SR = 44100


def _midi(n):
    return 440.0 * 2 ** ((n - 69) / 12)


def _env(n, attack, release):
    e = np.ones(n)
    a, r = int(attack * SR), int(release * SR)
    if a:
        e[:a] = np.linspace(0, 1, a)
    if r:
        e[-r:] *= np.linspace(1, 0, r)
    return e


def make_music(seconds, path, seed=None):
    """Write a calm, emotional minor-key piano + pad track to `path` (wav)."""
    rng = random.Random(seed)
    n = int(seconds * SR)
    t = np.arange(n) / SR
    left = np.zeros(n)
    right = np.zeros(n)

    root = rng.choice([57, 55, 52, 50])  # A3, G3, E3, D3
    progressions = [
        [[0, 3, 7], [-4, 0, 3], [3, 7, 10], [-2, 2, 5]],   # i  VI III VII
        [[0, 3, 7], [-2, 2, 5], [-4, 0, 3], [-5, -1, 2]],  # i  VII VI V
        [[-4, 0, 3], [3, 7, 10], [-2, 2, 5], [0, 3, 7]],   # VI III VII i
    ]
    prog = rng.choice(progressions)
    bar = rng.choice([3.6, 4.0, 4.4])

    # soft cinematic "boom" at the start
    k = int(2.5 * SR)
    f = np.linspace(70, 38, k)
    boom = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-np.arange(k) / SR * 1.8) * 0.5
    left[:k] += boom
    right[:k] += boom

    i = 0
    start = 0.0
    while start < seconds:
        chord = prog[i % len(prog)]
        s = int(start * SR)
        e = min(n, int((start + bar + 1.2) * SR))
        seg = np.arange(e - s) / SR
        env = _env(e - s, 1.2, 1.2)
        # pad: detuned sines, gently panned
        for j, iv in enumerate(chord):
            fr = _midi(root + iv)
            tone = sum(np.sin(2 * np.pi * fr * d * seg) for d in (0.997, 1.0, 1.003)) / 3
            tone += 0.25 * np.sin(2 * np.pi * fr * 2 * seg)
            pan = 0.3 + 0.2 * j
            left[s:e] += tone * env * 0.07 * (1 - pan)
            right[s:e] += tone * env * 0.07 * pan
        # bass
        b = np.sin(2 * np.pi * _midi(root + chord[0] - 12) * seg) * env * 0.12
        left[s:e] += b
        right[s:e] += b
        # piano arpeggio (starts after the intro)
        if start >= bar * 0.5:
            notes = [root + 12 + iv for iv in chord] + [root + 24 + chord[0]]
            step = bar / 8
            for q in range(8):
                nt = notes[[0, 1, 2, 3, 2, 1, 2, 3][q]]
                ns = int((start + q * step) * SR)
                ln = int(2.2 * SR)
                if ns >= n:
                    break
                ne = min(n, ns + ln)
                tt = np.arange(ne - ns) / SR
                fr = _midi(nt)
                p = (np.sin(2 * np.pi * fr * tt) + 0.35 * np.sin(2 * np.pi * fr * 2 * tt)
                     + 0.12 * np.sin(2 * np.pi * fr * 3 * tt))
                p *= np.exp(-tt * 2.2) * np.minimum(1, tt / 0.004)
                vel = rng.uniform(0.55, 1.0) * 0.09
                pan = rng.uniform(0.35, 0.65)
                left[ns:ne] += p * vel * (1 - pan) * 2
                right[ns:ne] += p * vel * pan * 2
        start += bar
        i += 1

    fade = _env(n, 0.05, 2.0)
    stereo = np.stack([left * fade, right * fade], axis=1)
    stereo /= max(1e-6, np.abs(stereo).max())
    stereo *= 0.8
    raw = path.with_suffix(".dry.wav")
    with wave.open(str(raw), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((stereo * 32767).astype(np.int16).tobytes())
    # add a hall-like reverb and soften the top end
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-af",
                    "aecho=0.8:0.75:73|151|263|397:0.45|0.33|0.24|0.16,lowpass=f=7000,"
                    "highpass=f=35,loudnorm=I=-18:TP=-2", "-ar", "48000", str(path)], check=True)
    raw.unlink(missing_ok=True)
    return path


def make_light_overlay(seconds, path, fps=30, w=540, h=960, seed=None):
    """Floating bokeh lights + a slow warm light-leak on black. Screen-blend it over the video."""
    import cv2

    rng = np.random.default_rng(seed)
    frames = int(seconds * fps)
    count = 38
    px = rng.uniform(0, w, count)
    py = rng.uniform(0, h, count)
    rad = rng.uniform(5, 24, count)
    speed = rng.uniform(6, 22, count)          # px per second, upward
    sway = rng.uniform(4, 16, count)
    phase = rng.uniform(0, 6.28, count)
    warm = rng.random(count) < 0.7
    alpha = rng.uniform(0.18, 0.55, count)

    # light-leak blob, drawn once and moved each frame
    leak = np.zeros((h, 3 * w), np.uint8)  # wide canvas so the soft edge is never cut
    cv2.ellipse(leak, (3 * w // 2, h // 5), (w // 3, h // 7), 20, 0, 360, 255, -1, cv2.LINE_AA)
    leak = cv2.GaussianBlur(leak, (0, 0), 70)
    leak_c = np.dstack([leak * 0.25, leak * 0.55, leak * 0.95]).astype(np.uint8)  # BGR warm orange

    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24",
           "-s", f"{w}x{h}", "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "20", "-pix_fmt", "yuv420p", str(path)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    small = (w // 2, h // 2)
    for f in range(frames):
        tm = f / fps
        canvas = np.zeros((h // 2, w // 2, 3), np.uint8)
        for k in range(count):
            y = (py[k] - speed[k] * tm) % (h + 60) - 30
            x = px[k] + sway[k] * np.sin(tm * 0.6 + phase[k])
            tw = 0.75 + 0.25 * np.sin(tm * 1.3 + phase[k] * 2)
            col = (90, 180, 255) if warm[k] else (255, 220, 150)
            a = alpha[k] * tw
            cv2.circle(canvas, (int(x / 2), int(y / 2)), max(1, int(rad[k] / 2)),
                       tuple(int(c * a) for c in col), -1, cv2.LINE_AA)
        canvas = cv2.GaussianBlur(canvas, (0, 0), 1.6)
        frame = cv2.resize(canvas, (w, h), interpolation=cv2.INTER_LINEAR)
        # moving light leak in the top part
        dx = int((tm / max(seconds, 1)) * w * 1.2 - w * 0.6) - w
        m = np.float32([[1, 0, dx], [0, 1, 0]])
        moved = cv2.warpAffine(leak_c, m, (w, h))
        frame = cv2.add(frame, moved)
        proc.stdin.write(frame.tobytes())
    proc.stdin.close()
    proc.wait()
    return path
