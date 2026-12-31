#!/usr/bin/env python3
"""Watches the dog's bowl and exits with an error if the feeder fails.

Commands:
  snapshot         saves data/snapshot.jpg with the bowl circle drawn on it
  calibrate GRAMS  records what the bowl looks like with that amount (0 = empty)
  check GRAMS      checks one meal; the food should drop 1 minute from now

Exit codes for check: 0 = ok, 1 = failed, 2 = inconclusive.
"""
import io
import json
import subprocess
import sys
import threading
import tomllib
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

DATA = Path("data")
CALIBRATION = DATA / "calibration.json"
WIDTH, HEIGHT = 1280, 720
FPS = 2
EXIT_CODES = {"ok": 0, "failed": 1, "inconclusive": 2}
MAX_SHIFT = 25   # how far the bowl may move, in pixels, and still be found
MIN_MATCH = 0.5  # how similar its rim must be to the reference photo (0 to 1)
BASELINE_SECONDS = 30  # start of the capture, used to see what was already in the bowl


def log(message):
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}", flush=True)


# ---------------------------------------------------------------- camera

def frames(url, seconds):
    """Yields RGB frames from the camera, FPS per second."""
    cmd = ["ffmpeg", "-nostdin", "-loglevel", "error"]
    if url.startswith("rtsp://"):
        cmd += ["-rtsp_transport", "tcp"]
    cmd += ["-i", url, "-t", str(seconds), "-an",
            "-vf", f"fps={FPS},scale={WIDTH}:{HEIGHT}",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    size = WIDTH * HEIGHT * 3
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    # If the camera stops responding, ffmpeg could hang forever.
    watchdog = threading.Timer(seconds + 45, process.kill)
    watchdog.start()
    try:
        while len(raw := process.stdout.read(size)) == size:
            yield np.frombuffer(raw, np.uint8).reshape(HEIGHT, WIDTH, 3)
    finally:
        watchdog.cancel()
        process.kill()
        process.wait()


# ---------------------------------------------------------------- analysis

def bowl_box(bowl):
    cx, cy, r = bowl["x"] * WIDTH, bowl["y"] * HEIGHT, bowl["radius"] * WIDTH
    box = [round(v) for v in (cx - r, cy - r, cx + r, cy + r)]
    if box[0] < 0 or box[1] < 0 or box[2] > WIDTH or box[3] > HEIGHT:
        raise ValueError("The bowl circle falls outside the image: fix [bowl] in config.toml")
    return box


def bowl_gray(frame, bowl):
    x0, y0, x1, y1 = bowl_box(bowl)
    return frame[y0:y1, x0:x1].mean(axis=2)


@lru_cache(maxsize=4)
def ring_pixels(x, y, radius):
    """Positions in the ring around the bowl, sorted by angle."""
    cx, cy, r = x * WIDTH, y * HEIGHT, radius * WIDTH
    yy, xx = np.mgrid[:HEIGHT, :WIDTH]
    distance = (yy - cy) ** 2 + (xx - cx) ** 2
    # Starts well outside the circle: shiny bowl walls reflect the food and change with it.
    rows, cols = np.nonzero((distance > (1.5 * r) ** 2) & (distance < (2.2 * r) ** 2))
    order = np.argsort(np.arctan2(rows - cy, cols - cx))
    return rows[order], cols[order]


def surroundings(frame, bowl):
    """Pixels around the bowl; they change when the dog leans over it."""
    return frame[ring_pixels(bowl["x"], bowl["y"], bowl["radius"])].mean(axis=1)


def covered(ring, reference):
    """The dog comes from one side, so look at the slice of the ring that changed the most."""
    change = ring - reference
    change -= np.median(change)  # ignore overall lighting changes
    slices = np.array_split(np.abs(change) > 25, 12)
    return max(part.mean() for part in slices) > 0.2


def box_mean(image, k):
    total = np.pad(image, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    return (total[k:, k:] - total[:-k, k:] - total[k:, :-k] + total[:-k, :-k]) / k**2


def food_score(gray, texture):
    """Percentage of the bowl with kibble texture (works in color and infrared)."""
    k = 9
    variance = box_mean(gray**2, k) - box_mean(gray, k) ** 2
    rough = np.sqrt(np.maximum(variance, 0)) > texture
    h, w = rough.shape
    yy, xx = np.ogrid[:h, :w]
    # Only the inside of the circle, to ignore the rim of the bowl.
    inside = (yy - h / 2) ** 2 + (xx - w / 2) ** 2 < (0.9 * min(h, w) / 2) ** 2
    return 100 * float(rough[inside].mean())


def edges(gray):
    dy, dx = np.gradient(gray.astype(float))
    return np.minimum(np.hypot(dx, dy), 40)


def locate(frame, reference, bowl):
    """Finds the bowl near its usual place by matching its rim with the reference photo.

    Returns the bowl with the corrected circle, or None if the rim is hidden or too far away.
    """
    cx, cy, r = round(bowl["x"] * WIDTH), round(bowl["y"] * HEIGHT), bowl["radius"] * WIDTH
    yy, xx = np.mgrid[:HEIGHT, :WIDTH]
    distance = np.hypot(yy - cy, xx - cx)
    # Only the rim: the inside changes with the food.
    rows, cols = np.nonzero((distance > 1.12 * r) & (distance < 1.45 * r))
    step = max(1, len(rows) // 4000)
    rows, cols = rows[::step], cols[::step]
    wanted, seen = edges(reference)[rows, cols], edges(frame.mean(axis=2))
    wanted = (wanted - wanted.mean()) / (wanted.std() + 1e-9)
    best, shift = -1.0, (0, 0)
    for dy in range(-MAX_SHIFT, MAX_SHIFT + 1):
        for dx in range(-MAX_SHIFT, MAX_SHIFT + 1):
            values = seen[np.clip(rows + dy, 0, HEIGHT - 1), np.clip(cols + dx, 0, WIDTH - 1)]
            match = float(((values - values.mean()) * wanted).mean() / (values.std() + 1e-9))
            if match > best:
                best, shift = match, (dx, dy)
    if best < MIN_MATCH:
        return None
    return {**bowl, "x": bowl["x"] + shift[0] / WIDTH, "y": bowl["y"] + shift[1] / HEIGHT}


def light_mode(frame):
    """Infrared images are gray: the three channels are almost equal."""
    small = frame[::8, ::8].astype(int)
    return "ir" if (small.max(axis=2) - small.min(axis=2)).mean() < 4 else "color"


def load_calibration():
    return json.loads(CALIBRATION.read_text()) if CALIBRATION.exists() else {}


def reference_path(mode):
    return DATA / f"reference-{mode}.png"


def load_references():
    """Photos of the empty bowl, saved by "calibrate 0", one per light mode."""
    return {mode: np.asarray(Image.open(reference_path(mode)))
            for mode in ("color", "ir") if reference_path(mode).exists()}


def to_grams(score, mode, calibration):
    points = sorted((float(g), s) for g, s in calibration.get(mode, {}).items())
    if len(points) < 2 or points[0][0] != 0:
        raise ValueError(f"Mode '{mode}' is not calibrated (needs the empty bowl and at least one amount)")
    grams, scores = zip(*points)
    if any(b <= a for a, b in zip(scores, scores[1:])):
        raise ValueError(f"Inconsistent calibration for mode '{mode}': more food should score higher")
    return float(np.interp(score, scores, grams))


def analyse(stream, expected, config, calibration, references):
    """Returns (status, explanation, JPEG image). Status: ok, failed or inconclusive."""
    bowl, limits = config["bowl"], config["limits"]
    before, rings, best, best_frame, last = [], [], None, None, None
    previous, reference, still, count, hidden = None, None, 0, 0, 0
    located = False

    for count, frame in enumerate(stream, 1):
        last = frame
        baseline = count <= BASELINE_SECONDS * FPS
        if not located:
            if not baseline or count % 4 != 1:  # one attempt every 2 seconds is enough
                continue
            photo_of_empty = references.get(light_mode(frame))
            found = bowl if photo_of_empty is None else locate(frame, photo_of_empty, bowl)
            if found is None:
                continue
            bowl, located = found, True
        gray = bowl_gray(frame, bowl)
        ring = surroundings(frame, bowl)
        if baseline:
            rings.append(ring)
        else:
            if reference is None:
                reference = np.median(rings, axis=0)
            if covered(ring, reference):
                hidden += 1
                previous, still = None, 0
                continue
        # Only still frames count: while the dog is eating, the bowl keeps moving.
        moving = previous is None or np.abs(gray - previous).mean() > limits["motion"]
        previous = gray
        still = 0 if moving else still + 1
        if still < 2:
            continue
        grams = to_grams(food_score(gray, limits["texture"]), light_mode(frame), calibration)
        if baseline:
            before.append((grams, ring))
        elif best is None or grams > best:
            best, best_frame = grams, frame

    if reference is not None:
        before = [grams for grams, ring in before if not covered(ring, reference)]
    photo = None if last is None else jpeg(best_frame if best_frame is not None else last, bowl)
    if count <= BASELINE_SECONDS * FPS:
        return "failed", "The camera did not respond or the connection dropped.", photo
    if not located:
        return "inconclusive", "The bowl was not found: it was covered or moved too far.", photo
    if not before or best is None:
        return "inconclusive", "The bowl was covered or moving the whole time.", photo

    start = float(np.median(before))
    added = best - start
    wanted = (config["camera"]["before_seconds"] + config["camera"]["after_seconds"]) * FPS
    if added < limits["min_fraction"] * expected and count < 0.9 * wanted:
        return "failed", "The camera connection dropped during the check.", photo
    text = f"About {added:.0f} g dropped (expected: {expected:g} g; already there: {start:.0f} g)."
    if added < limits["min_fraction"] * expected:
        if hidden:
            text += " But something, maybe the dog, covered the bowl, so this is not certain."
            return "inconclusive", text, photo
        # Above the largest calibrated amount, extra food cannot be detected.
        ceiling = max(float(g) for points in calibration.values() for g in points)
        if start + limits["min_fraction"] * expected > ceiling:
            text += " The bowl already looked full, or the dog was in front the whole time, so this is not certain."
            return "inconclusive", text, photo
        return "failed", text, photo
    return "ok", text, photo


# ---------------------------------------------------------------- output

def jpeg(frame, bowl):
    image = Image.fromarray(frame)
    ImageDraw.Draw(image).ellipse(bowl_box(bowl), outline=(255, 0, 0), width=3)
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=85)
    return buffer.getvalue()


def check(config, expected):
    """Checks one meal and returns the exit code."""
    seconds = config["camera"]["before_seconds"] + config["camera"]["after_seconds"]
    try:
        status, text, photo = analyse(
            frames(config["camera"]["url"], seconds), expected, config,
            load_calibration(), load_references())
    except Exception as error:
        status, text, photo = "failed", f"Check error: {error}", None
    log(f"{status.upper()}: {text}")
    if photo:
        name = f"{datetime.now():%Y%m%d-%H%M}-{status}.jpg"
        (DATA / name).write_bytes(photo)
        log(f"Photo: data/{name}")
    for old in sorted(DATA.glob("2*-*.jpg"))[:-120]:  # about a month of photos
        old.unlink()
    return EXIT_CODES[status]


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command not in {"snapshot", "calibrate", "check"} or (
            command in {"calibrate", "check"} and len(sys.argv) != 3):
        sys.exit(__doc__)
    DATA.mkdir(exist_ok=True)
    config = tomllib.loads(Path("config.toml").read_text())

    if command == "check":
        sys.exit(check(config, float(sys.argv[2])))

    images = list(frames(config["camera"]["url"], 5))
    if not images:
        sys.exit("No image from the camera: check the IP, username and password")
    bowl, mode = config["bowl"], light_mode(images[-1])
    empty = command == "calibrate" and float(sys.argv[2]) == 0
    reference = None if empty else load_references().get(mode)
    if reference is not None:
        found = locate(images[-1], reference, bowl)
        if found is None:
            log("The bowl was not found: it is covered or was moved too far")
            if command == "calibrate":
                sys.exit(1)
        else:
            dx, dy = (found["x"] - bowl["x"]) * WIDTH, (found["y"] - bowl["y"]) * HEIGHT
            log(f"Circle adjusted by {dx:.0f} px across and {dy:.0f} px down")
            bowl = found
    (DATA / "snapshot.jpg").write_bytes(jpeg(images[-1], bowl))
    if command == "calibrate":
        score = float(np.median([food_score(bowl_gray(i, bowl),
                                            config["limits"]["texture"]) for i in images]))
        calibration = load_calibration()
        calibration.setdefault(mode, {})[f"{float(sys.argv[2]):g}"] = score
        CALIBRATION.write_text(json.dumps(calibration, indent=2))
        if empty:
            Image.fromarray(images[-1].mean(axis=2).astype(np.uint8)).save(reference_path(mode))
        log(f"Mode {mode}: {sys.argv[2]} g = {score:.1f} points")
    log("Image saved to data/snapshot.jpg")


if __name__ == "__main__":
    main()
