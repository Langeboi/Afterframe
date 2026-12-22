"""Add drawn labels, cut the scenes to the narration and make the comparison videos."""
import math, subprocess
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageOps
from report import DATA, load, say
from story import DESIGNS, SCENES

FONT = str(Path(__file__).with_name("PatrickHand.ttf"))
SIZE = (1920, 1080)
INK, PAPER, RED = (28, 24, 22), (250, 241, 219), (196, 44, 36)
VIDEOS = [("qwen-ryan", "pompom"), ("qwen-aiden", "pompom"), ("kokoro", "pompom"), ("qwen-ryan", "cloud"), ("qwen-ryan", "fuzzy")]


def label(im, text):
    d = ImageDraw.Draw(im)
    font = ImageFont.truetype(FONT, 92)
    x0, y0, x1, y1 = d.textbbox((0, 0), text, font=font)
    w, h = x1 - x0 + 76, y1 - y0 + 48
    d.rounded_rectangle((70, 64, 70 + w, 64 + h), 16, PAPER, INK, 7)
    d.text((70 + 38 - x0, 64 + 24 - y0), text, INK, font=font)


def chart(im):
    d = ImageDraw.Draw(im)
    x, y, w, h = 90, 90, 860, 620
    d.rounded_rectangle((x, y, x + w, y + h), 18, PAPER, INK, 8)
    d.text((x + 44, y + 22), "TULIP PRICES", INK, font=ImageFont.truetype(FONT, 84))
    left, top, right, bottom = x + 70, y + 150, x + w - 60, y + h - 95
    d.line((left, top, left, bottom, right, bottom), INK, 7, joint="curve")
    points = [(left + (right - left) * i / 40, bottom - 14 - (bottom - top - 30) * (math.exp(4 * i / 40) - 1) / (math.exp(4) - 1)
               + 5 * math.sin(i * 1.7)) for i in range(41)]
    d.line(points, RED, 13, joint="curve")
    small = ImageFont.truetype(FONT, 46)
    d.text((left, bottom + 16), "1634", INK, font=small)
    d.text((right, bottom + 16), "Feb 1637", INK, font=small, anchor="ra")
    d.text(((left + right) / 2, bottom + 16), "not to scale", (120, 108, 96), font=small, anchor="ma")


def frame(design, i):
    im = ImageOps.fit(Image.open(DATA / "images" / design / f"{i:02}.png").convert("RGB"), SIZE, Image.LANCZOS)
    scene = SCENES[i-1]
    if scene.get("label"):
        label(im, scene["label"])
    if scene.get("chart"):
        chart(im)
    return im


def sheet(design, count=len(SCENES)):
    """A contact sheet of the character and its scenes."""
    folder = DATA / "images" / design
    names = [folder / "sheet.png"] + [folder / f"{i:02}.png" for i in range(1, count + 1)]
    names = [n for n in names if n.exists()]
    if not names:
        return
    out = Image.new("RGB", (4 * 480, math.ceil(len(names) / 4) * 274), "white")
    for n, name in enumerate(names):
        out.paste(ImageOps.fit(Image.open(name).convert("RGB"), (476, 270)), (n % 4 * 480, n // 4 * 274))
    out.save(DATA / "web" / f"{design}.jpg", quality=88)


def video(voice, design):
    info = load("voices")[voice]
    frames = DATA / "frames" / design
    frames.mkdir(parents=True, exist_ok=True)
    for i in range(1, len(SCENES) + 1):
        if not (frames / f"{i:02}.png").exists():
            frame(design, i).save(frames / f"{i:02}.png")
    # Show each picture just before its line begins, on whole 30 fps frames.
    total = info["duration"] + 1.2
    cuts = [0] + [max(0, round((s - .12) * 30)) for s in info["starts"][1:]] + [round(total * 30)]
    listing = "".join(f"file '{frames}/{i+1:02}.png'\nduration {(b-a)/30:.5f}\n" for i, (a, b) in enumerate(zip(cuts, cuts[1:])))
    listing += f"file '{frames}/{len(SCENES):02}.png'\n"
    order = DATA / "frames" / f"{voice}-{design}.txt"
    order.write_text(listing)
    target = DATA / "web" / f"{voice}-{design}.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", order, "-i", DATA / "voices" / f"{voice}.wav",
                    "-map", "0:v", "-map", "1:a", "-vf", "fps=30,format=yuv420p", "-af", "loudnorm=I=-16:TP=-1.5:LRA=11,apad", "-ar", "48000",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-tune", "stillimage", "-c:a", "aac", "-b:a", "192k",
                    "-t", f"{total:.3f}", "-movflags", "+faststart", target], check=True)
    say(f"Finished {target.name}")


def main():
    for design in [*DESIGNS, "bigger"]:
        sheet(design)
    voices = load("voices")
    for voice, design in VIDEOS:
        if voice in voices and all((DATA / "images" / design / f"{i:02}.png").exists() for i in range(1, len(SCENES) + 1)):
            video(voice, design)


if __name__ == "__main__":
    main()
