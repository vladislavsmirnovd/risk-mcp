"""Record docs/demo.gif: run the real agent CLI in a pseudo-terminal and draw what it prints, in real time.

Nothing is scripted except the question: the text, the order and the pauses come from the live run. The model's chart is
shown at the end. The raw recording is kept in runs/, so `--replay` can redraw the GIF without asking the model again.
"""
from __future__ import annotations

import argparse
import json
import os
import pty
import re
import sys
import time

from PIL import Image, ImageDraw, ImageFont

from risk_mcp.config import ROOT, load_config

QUESTION = ("Show the 2014 Q1 vintage curve and the best cut-off at a 6% cost of funds. "
            "And how large can our peso position be with 50 million USD of capital and a 0.5% VaR budget?")
COLS, ROWS, SIZE, PAD, BAR = 104, 30, 15, 18, 34
BG, FG, DIM, CYAN, RED, GREEN, BAR_BG = "#11151c", "#d7dce5", "#7d8798", "#6cc7d9", "#ef7d7d", "#8fd18b", "#1d232e"
TYPE_S, HOLD_TEXT_S, HOLD_CHART_S = 0.045, 14, 10
RAW = ROOT / "runs" / "demo_recording.json"


def record(model: str) -> dict:
    cmd = [sys.executable, "-m", "risk_mcp.agent", QUESTION, "--model", model]
    events, t0 = [], time.time()
    pid, fd = pty.fork()
    if pid == 0:
        os.execv(cmd[0], cmd)
    while True:
        try:
            chunk = os.read(fd, 65536)
        except OSError:
            break
        if not chunk:
            break
        events.append((round(time.time() - t0, 2), chunk.decode("utf-8", "replace")))
    status = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
    if status:
        sys.exit("The agent run failed:\n" + "".join(e[1] for e in events))
    rec = {"model": model, "events": events, "seconds": round(time.time() - t0, 2)}
    RAW.write_text(json.dumps(rec))
    return rec


def cells(text: str) -> list[list[tuple[str, str, bool]]]:
    """Text with ANSI colours -> wrapped rows of (character, colour, bold)."""
    rows, colour, bold = [[]], FG, False
    for part in re.split(r"(\x1b\[[0-9;]*m)", text.replace("\r", "")):
        if part.startswith("\x1b["):
            code = part[2:-1]
            colour, bold = {"2": (DIM, False), "1": (FG, True), "36": (CYAN, False), "31": (RED, False)}.get(code, (FG, False))
            continue
        for word in re.findall(r"\n|[^\s]+|[^\S\n]+", part):
            if word == "\n":
                rows.append([])
                continue
            if len(rows[-1]) + len(word) > COLS and not word.isspace() and len(word) <= COLS:
                rows.append([])
            for ch in word:
                if len(rows[-1]) >= COLS:
                    rows.append([])
                rows[-1].append((ch, colour, bold))
    return rows


class Screen:
    def __init__(self, model: str):
        path = "/System/Library/Fonts/Menlo.ttc"
        self.font, self.bold = (ImageFont.truetype(path, SIZE, index=i) for i in (0, 1))
        self.cw, self.lh = self.font.getlength("M"), int(SIZE * 1.42)
        self.size = (int(self.cw * COLS) + 2 * PAD, self.lh * ROWS + 2 * PAD + BAR)
        self.title = f"risk-mcp agent · {model} · real time"

    def frame(self, text: str, clock: float, cursor: bool = True) -> Image.Image:
        im = Image.new("RGB", self.size, BG)
        d = ImageDraw.Draw(im)
        self._bar(d, clock)
        rows = cells(text)[-ROWS:]
        for y, row in enumerate(rows):
            for x, (ch, colour, bold) in enumerate(row):
                if ch != " ":
                    d.text((PAD + x * self.cw, BAR + PAD + y * self.lh), ch, font=self.bold if bold else self.font, fill=colour)
        if cursor:
            x, y = PAD + len(rows[-1]) * self.cw, BAR + PAD + (len(rows) - 1) * self.lh
            d.rectangle((x, y, x + self.cw, y + SIZE + 2), fill=DIM)
        return im

    def chart(self, png, clock: float) -> Image.Image:
        im = Image.new("RGB", self.size, BG)
        self._bar(ImageDraw.Draw(im), clock, "chart returned by vintage_curve")
        c = Image.open(png).convert("RGB")
        c.thumbnail((self.size[0] - 2 * PAD, self.size[1] - BAR - 2 * PAD))
        im.paste(c, ((self.size[0] - c.width) // 2, BAR + (self.size[1] - BAR - c.height) // 2))
        return im

    def _bar(self, d, clock, title=None):
        d.rectangle((0, 0, self.size[0], BAR), fill=BAR_BG)
        d.text((PAD, 8), title or self.title, font=self.font, fill=FG)
        s = f"{int(clock) // 60}:{int(clock) % 60:02d}"
        d.text((self.size[0] - PAD - self.font.getlength(s), 8), s, font=self.font, fill=GREEN)


def render(rec: dict) -> None:
    scr, frames = Screen(rec["model"]), []
    prompt, cmd = "$ ", f'python -m risk_mcp.agent "{QUESTION}" --model {rec["model"]}'
    add = lambda im, sec: frames.append((im, int(sec * 1000)))
    add(scr.frame(prompt, 0), 1)
    for i in range(4, len(cmd) + 4, 4):
        add(scr.frame(prompt + cmd[:i], 0), TYPE_S * 4)
    text, t = prompt + cmd + "\n", 0.0
    stops = sorted({e[0] for e in rec["events"]} | {float(s) for s in range(1, int(rec["seconds"]) + 1)} | {rec["seconds"]})
    for s in stops:  # one frame per output chunk and one per second for the clock
        if s - t >= 0.02:
            add(scr.frame(text, t), s - t)
            t = s
        text += "".join(c for when, c in rec["events"] if when == s)
    add(scr.frame(text, t), HOLD_TEXT_S)
    charts = re.findall(r"chart saved: (\S+\.png)", re.sub(r"\x1b\[[0-9;]*m", "", text))
    if charts:
        add(scr.chart(ROOT / charts[0], t), HOLD_CHART_S)
    out = ROOT / "docs" / "demo.gif"
    imgs = [f.quantize(64) for f, _ in frames]
    imgs[0].save(out, save_all=True, append_images=imgs[1:], duration=[ms for _, ms in frames], loop=0, optimize=False, disposal=1)
    print(f"{out.relative_to(ROOT)}: {sum(ms for _, ms in frames) / 1000:.0f} s, {len(frames)} frames, {out.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default=load_config()["agent"]["default_model"])
    ap.add_argument("--replay", action="store_true", help="redraw from the saved recording")
    a = ap.parse_args()
    render(json.loads(RAW.read_text()) if a.replay else record(a.model))
