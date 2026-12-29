#!/usr/bin/env python3
"""Vigia a taça do cão e envia um e-mail se o alimentador falhar.

Comandos:
  snapshot         guarda data/snapshot.jpg com o círculo da taça desenhado
  calibrate GRAMAS regista como fica a taça com essa quantidade (0 = vazia)
  check GRAMAS     faz já uma verificação; a dose deve cair daqui a 1 minuto
  test-email       envia um e-mail de teste
  run              fica a correr e verifica todas as refeições
"""
import io
import json
import smtplib
import subprocess
import sys
import threading
import time
import tomllib
from datetime import datetime, timedelta
from email.message import EmailMessage
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

DATA = Path("data")
CALIBRATION = DATA / "calibration.json"
WIDTH, HEIGHT = 1280, 720
FPS = 2
BASELINE_SECONDS = 30  # início da captura, usado para ver o que já estava na taça


def log(message):
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}", flush=True)


# ---------------------------------------------------------------- câmara

def frames(url, seconds):
    """Devolve imagens RGB da câmara, FPS por segundo."""
    cmd = ["ffmpeg", "-nostdin", "-loglevel", "error"]
    if url.startswith("rtsp://"):
        cmd += ["-rtsp_transport", "tcp"]
    cmd += ["-i", url, "-t", str(seconds), "-an",
            "-vf", f"fps={FPS},scale={WIDTH}:{HEIGHT}",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    size = WIDTH * HEIGHT * 3
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    # Se a câmara deixar de responder, o ffmpeg podia ficar preso para sempre.
    watchdog = threading.Timer(seconds + 45, process.kill)
    watchdog.start()
    try:
        while len(raw := process.stdout.read(size)) == size:
            yield np.frombuffer(raw, np.uint8).reshape(HEIGHT, WIDTH, 3)
    finally:
        watchdog.cancel()
        process.kill()
        process.wait()


# ---------------------------------------------------------------- análise

def bowl_box(bowl):
    cx, cy, r = bowl["x"] * WIDTH, bowl["y"] * HEIGHT, bowl["radius"] * WIDTH
    box = [round(v) for v in (cx - r, cy - r, cx + r, cy + r)]
    if box[0] < 0 or box[1] < 0 or box[2] > WIDTH or box[3] > HEIGHT:
        raise ValueError("O círculo da taça sai fora da imagem: corrige [bowl] no config.toml")
    return box


def bowl_gray(frame, bowl):
    x0, y0, x1, y1 = bowl_box(bowl)
    return frame[y0:y1, x0:x1].mean(axis=2)


def surroundings(frame, bowl):
    """Píxeis do anel à volta da taça; mudam quando o cão se debruça sobre ela."""
    cx, cy, r = bowl["x"] * WIDTH, bowl["y"] * HEIGHT, bowl["radius"] * WIDTH
    yy, xx = np.ogrid[:HEIGHT, :WIDTH]
    distance = (yy - cy) ** 2 + (xx - cx) ** 2
    ring = (distance > (1.1 * r) ** 2) & (distance < (1.5 * r) ** 2)
    return frame[ring].mean(axis=1)


def covered(ring, reference):
    change = ring - reference
    change -= np.median(change)  # ignora mudanças gerais de luz
    return (np.abs(change) > 25).mean() > 0.08


def box_mean(image, k):
    total = np.pad(image, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    return (total[k:, k:] - total[:-k, k:] - total[k:, :-k] + total[:-k, :-k]) / k**2


def food_score(gray, texture):
    """Percentagem da taça com textura de ração (funciona a cores e em infravermelhos)."""
    k = 9
    variance = box_mean(gray**2, k) - box_mean(gray, k) ** 2
    rough = np.sqrt(np.maximum(variance, 0)) > texture
    h, w = rough.shape
    yy, xx = np.ogrid[:h, :w]
    # Só o interior do círculo, para ignorar o rebordo da taça.
    inside = (yy - h / 2) ** 2 + (xx - w / 2) ** 2 < (0.9 * min(h, w) / 2) ** 2
    return 100 * float(rough[inside].mean())


def light_mode(frame):
    """Em infravermelhos a imagem é cinzenta: os três canais são quase iguais."""
    small = frame[::8, ::8].astype(int)
    return "ir" if (small.max(axis=2) - small.min(axis=2)).mean() < 4 else "cor"


def load_calibration():
    return json.loads(CALIBRATION.read_text()) if CALIBRATION.exists() else {}


def to_grams(score, mode, calibration):
    points = sorted((float(g), s) for g, s in calibration.get(mode, {}).items())
    if len(points) < 2 or points[0][0] != 0:
        raise ValueError(f"Falta calibrar o modo '{mode}' (taça vazia e pelo menos uma dose)")
    grams, scores = zip(*points)
    if any(b <= a for a, b in zip(scores, scores[1:])):
        raise ValueError(f"Calibração do modo '{mode}' incoerente: mais ração devia dar mais pontos")
    return float(np.interp(score, scores, grams))


def analyse(stream, expected, config, calibration):
    """Devolve (estado, explicação, imagem JPEG). Estado: ok, falha ou inconclusivo."""
    bowl, limits = config["bowl"], config["limits"]
    before, rings, best, best_frame, last = [], [], None, None, None
    previous, reference, still, count, hidden = None, None, 0, 0, 0

    for count, frame in enumerate(stream, 1):
        last = frame
        gray = bowl_gray(frame, bowl)
        ring = surroundings(frame, bowl)
        baseline = count <= BASELINE_SECONDS * FPS
        if baseline:
            rings.append(ring)
        else:
            if reference is None:
                reference = np.median(rings, axis=0)
            if covered(ring, reference):
                hidden += 1
                previous, still = None, 0
                continue
        # Só contam imagens paradas: com o cão a comer, a taça está sempre a mexer.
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
        return "falha", "A câmara não respondeu ou a ligação caiu a meio.", photo
    if not before or best is None:
        return "inconclusivo", "A taça esteve sempre tapada ou em movimento.", photo

    start = float(np.median(before))
    added = best - start
    wanted = (config["camera"]["before_seconds"] + config["camera"]["after_seconds"]) * FPS
    if added < limits["min_fraction"] * expected and count < 0.9 * wanted:
        return "falha", "A ligação à câmara caiu a meio da verificação.", photo
    text = f"Caíram cerca de {added:.0f} g (esperado: {expected:g} g; já lá estavam {start:.0f} g)."
    if added < limits["min_fraction"] * expected:
        if hidden:
            text += " Mas algo, talvez o cão, tapou a taça, por isso não é certo."
            return "inconclusivo", text, photo
        return "falha", text, photo
    return "ok", text, photo


# ---------------------------------------------------------------- saída

def jpeg(frame, bowl):
    image = Image.fromarray(frame)
    ImageDraw.Draw(image).ellipse(bowl_box(bowl), outline=(255, 0, 0), width=3)
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=85)
    return buffer.getvalue()


def send_email(config, subject, text, photo=None):
    mail = config["email"]
    message = EmailMessage()
    message["Subject"], message["From"], message["To"] = subject, mail["user"], mail["to"]
    message.set_content(text)
    if photo:
        message.add_attachment(photo, maintype="image", subtype="jpeg", filename="taca.jpg")
    for attempt in range(1, 4):
        try:
            with smtplib.SMTP_SSL(mail["host"], mail["port"], timeout=30) as server:
                server.login(mail["user"], mail["password"])
                server.send_message(message)
            return True
        except (OSError, smtplib.SMTPException) as error:
            log(f"E-mail falhou ({attempt}/3): {error}")
            if attempt < 3:
                time.sleep(30)
    return False


def check(config, expected, label):
    seconds = config["camera"]["before_seconds"] + config["camera"]["after_seconds"]
    try:
        status, text, photo = analyse(
            frames(config["camera"]["url"], seconds), expected, config, load_calibration())
    except Exception as error:
        status, text, photo = "falha", f"Erro na verificação: {error}", None
    log(f"{label}: {status}. {text}")
    if photo:
        name = f"{datetime.now():%Y%m%d-%H%M}-{status}.jpg"
        (DATA / name).write_bytes(photo)
        log(f"Fotografia: data/{name}")
    for old in sorted(DATA.glob("2*-*.jpg"))[:-120]:  # cerca de um mês de fotografias
        old.unlink()
    if status != "ok":
        send_email(config, f"Alimentador: {status} ({label})", text, photo)


def next_meal(meals, now):
    options = []
    for meal in meals:
        hour, minute = map(int, meal["time"].split(":"))
        when = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        options.append((when if when > now else when + timedelta(days=1), meal))
    return min(options, key=lambda option: option[0])


def run(config):
    lead = timedelta(seconds=config["camera"]["before_seconds"])
    log("Monitor iniciado")
    while True:
        when, meal = next_meal(config["meals"], datetime.now() + lead)
        log(f"Próxima verificação: {when:%d/%m %H:%M} ({meal['grams']} g)")
        # Sonos curtos, para acompanhar a mudança de hora e acertos do relógio.
        while (wait := (when - lead - datetime.now()).total_seconds()) > 0:
            time.sleep(min(wait, 60))
        check(config, meal["grams"], meal["time"])


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command not in {"snapshot", "calibrate", "check", "test-email", "run"} or (
            command in {"calibrate", "check"} and len(sys.argv) != 3):
        sys.exit(__doc__)
    DATA.mkdir(exist_ok=True)
    config = tomllib.loads(Path("config.toml").read_text())

    if command == "check":
        return check(config, float(sys.argv[2]), "teste")
    if command == "test-email":
        sys.exit(0 if send_email(config, "Alimentador: teste", "O e-mail funciona.") else 1)
    if command == "run":
        return run(config)

    images = list(frames(config["camera"]["url"], 5))
    if not images:
        sys.exit("Sem imagem da câmara: confirma o IP, o utilizador e a password")
    (DATA / "snapshot.jpg").write_bytes(jpeg(images[-1], config["bowl"]))
    if command == "calibrate":
        mode = light_mode(images[-1])
        score = float(np.median([food_score(bowl_gray(i, config["bowl"]),
                                            config["limits"]["texture"]) for i in images]))
        calibration = load_calibration()
        calibration.setdefault(mode, {})[f"{float(sys.argv[2]):g}"] = score
        CALIBRATION.write_text(json.dumps(calibration, indent=2))
        log(f"Modo {mode}: {sys.argv[2]} g = {score:.1f} pontos")
    log("Imagem guardada em data/snapshot.jpg")


if __name__ == "__main__":
    main()
