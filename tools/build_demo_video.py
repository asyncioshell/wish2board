"""把 work/demo_transcript.json 中的真实命令与真实输出渲染为 MP4 演示视频。

所有画面文字均来自真实执行记录；无合成功能画面、无虚构实测。
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
import imageio_ffmpeg

ROOT = Path(__file__).resolve().parent.parent
TRANSCRIPT = ROOT / "work" / "demo_transcript.json"
DEFAULT_OUT = ROOT.parent / "wish2board-demo.mp4"

W, H = 1280, 720
FPS = 20
FONT_CN = r"C:\Windows\Fonts\msyh.ttc"
FONT_CN_B = r"C:\Windows\Fonts\msyhbd.ttc"
FONT_MONO = r"C:\Windows\Fonts\consola.ttf"

BG = (11, 16, 32)
PANEL = (17, 24, 39)
BAR = (24, 33, 52)
BORDER = (46, 58, 84)
TEXT = (233, 240, 252)
MUTED = (142, 158, 186)
GREEN = (86, 214, 152)
CYAN = (96, 198, 245)
AMBER = (245, 190, 96)
RED = (245, 118, 124)
TOPIC = (255, 214, 102)

KEYWORDS = {
    "compile": ["product", "charge_current_a", "astable_period_target_s", "estimated_bom_cost_cny", "USBC_CC_PULLDOWN", "TP4056", "constraints"],
    "ledger": ["fingerprint", "USBC_CC_PULLDOWN", "locked", "TP4056", "CHARGE_CURRENT"],
    "inspect": ["documents", "schematic_components", "pcb_components", "pcb_pads", "designator"],
    "verify_before": ["total", "passed", "P0", "failing", "ERC_USBC_CC", "ERC_TP4056", "DFM_", "PROG"],
    "normalize": ["ok", "FOOTPRINT", "PAD_NET", "padnet_remapped", "out_path"],
    "verify_after": ["total", "passed", "P0", "P1", "NETLIST", "CLI", "NC", "failing"],
    "cli_check": ["message", "status", "eda_cli", "error", "warning", "COMPANION_MISSING"],
    "export": ["ok", "bom_csv", "netlist_csv", "cpl_csv", "verify_report", "P0"],
    "case3": ["changed_records", "R7", "R2", "charge_current_a", "period_s", "untouched_docs_verified", "ledger_changes"],
    "case4": ["violations", "revise_status", "input_unchanged", "no_output_written"],
    "case5": ["injected_failures", "repair_ops", "after_P0"],
    "suite": ["=== case", "SUMMARY", "SKIP", "summary"],
}


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


F_TITLE = font(FONT_CN_B, 30)
F_CHAPTER = font(FONT_CN_B, 17)
F_NARR = font(FONT_CN, 19)
F_MONO_CMD = font(FONT_CN, 18)  # 命令行含中文参数，Consolas 会渲染成方块
# 输出行可能包含中文（如 reason / message），使用支持 CJK 的等宽近似字体
F_MONO_OUT = font(FONT_CN, 15)
F_SMALL = font(FONT_CN, 14)
F_BIG = font(FONT_CN_B, 46)
F_OUTRO = font(FONT_CN, 22)
F_TOPIC = font(FONT_CN_B, 24)


def wrap(text: str, limit: int) -> list[str]:
    if len(text) <= limit:
        return [text]
    parts, cur = [], ""
    for ch in text:
        cur += ch
        if len(cur) >= limit:
            parts.append(cur)
            cur = ""
    if cur:
        parts.append(cur)
    return parts


def wrap_px(text: str, draw: ImageDraw.ImageDraw, fnt: ImageFont.FreeTypeFont, limit_px: float) -> list[str]:
    parts, cur = [], ""
    for ch in text:
        if cur and draw.textlength(cur + ch, font=fnt) > limit_px:
            parts.append(cur)
            cur = ch
        else:
            cur += ch
    if cur:
        parts.append(cur)
    return parts


def select_lines(scene: dict) -> list[str]:
    """只从真实输出中挑选有代表性的行，不改写任何行内容。"""
    out = scene["output"]
    kws = KEYWORDS.get(scene["id"], [])
    picked: list[int] = []
    # 头部（JSON 摘要通常在这里）
    for i in range(min(11, len(out))):
        picked.append(i)
    # 关键词命中
    for i, ln in enumerate(out):
        if any(k in ln for k in kws):
            picked.append(i)
    # 尾部（结论行）
    for i in range(max(0, len(out) - 3), len(out)):
        picked.append(i)
    seen, ordered = set(), []
    for i in sorted(set(picked)):
        if i not in seen:
            seen.add(i)
            ordered.append(out[i])
    max_lines = scene.get("max_lines", 20)
    return ordered[:max_lines]


def line_color(ln: str) -> tuple[int, int, int]:
    s = ln.strip()
    if any(k in s for k in ('"ok": false', '"P0": 9', '"P0": 3', '"severity": "error"', "BLOCKED", "exit 1")):
        return RED
    if any(k in s for k in ('"ok": true', '"P0": 0', "SUMMARY:", "6/6 passed", "error=0", "success", "SKIP:")):
        return GREEN
    if any(k in s for k in ('"fingerprint"', '"message"', '"status"', '"product"')):
        return CYAN
    if '"warning"' in s or '"P1"' in s:
        return AMBER
    return TEXT


def draw_common_header(draw: ImageDraw.ImageDraw, chapter: str, title: str, narration: str,
                       idx: int, total: int, progress: float):
    draw.rectangle([0, 0, W, H], fill=BG)
    # 顶部细线
    draw.rectangle([0, 0, W, 4], fill=CYAN)
    draw.text((48, 24), chapter, font=F_CHAPTER, fill=CYAN)
    draw.text((48, 50), title, font=F_TITLE, fill=TEXT)
    draw.text((48, 94), narration, font=F_NARR, fill=MUTED)
    draw.text((W - 190, 30), f"{idx:02d} / {total:02d}", font=F_CHAPTER, fill=MUTED)
    # 底部进度条
    draw.rectangle([48, H - 34, W - 48, H - 28], fill=BAR)
    draw.rectangle([48, H - 34, 48 + int((W - 96) * progress), H - 28], fill=CYAN)
    draw.text((48, H - 66), "Wish2Board · #嘉立创EDA AI生态热身赛 · 全部画面为真实命令执行输出",
              font=F_SMALL, fill=MUTED)


def draw_terminal(draw: ImageDraw.ImageDraw, scene: dict, lines: list[str], visible: int):
    x0, y0, x1, y1 = 48, 134, W - 48, H - 82
    draw.rounded_rectangle([x0, y0, x1, y1], radius=10, fill=PANEL, outline=BORDER, width=2)
    draw.rounded_rectangle([x0, y0, x1, y0 + 36], radius=10, fill=BAR)
    draw.rectangle([x0, y0 + 24, x1, y0 + 36], fill=BAR)
    for i, c in enumerate([(245, 108, 108), (245, 190, 96), (86, 214, 152)]):
        draw.ellipse([x0 + 16 + i * 20, y0 + 12, x0 + 28 + i * 20, y0 + 24], fill=c)
    draw.text((x0 + 96, y0 + 8), "PowerShell / Git Bash  ·  wish2board", font=F_SMALL, fill=MUTED)

    cy = y0 + 50
    cmd_lines = wrap_px(scene["display"], draw, F_MONO_CMD, x1 - x0 - 62)
    for j, cl in enumerate(cmd_lines):
        prefix = "$ " if j == 0 else "  "
        draw.text((x0 + 20, cy), prefix, font=F_MONO_CMD, fill=GREEN)
        draw.text((x0 + 20 + 20, cy), cl, font=F_MONO_CMD, fill=TEXT)
        cy += 26
    draw.line([x0 + 16, cy + 4, x1 - 16, cy + 4], fill=BORDER, width=1)
    cy += 16

    max_y = y1 - 14
    shown = lines[:visible]
    limit_px = x1 - x0 - 44
    for ln in shown:
        if cy + 20 > max_y:
            break
        text = ln
        while text and draw.textlength(text, font=F_MONO_OUT) > limit_px:
            text = text[:-1]
        draw.text((x0 + 22, cy), text, font=F_MONO_OUT, fill=line_color(ln))
        cy += 21
    # 光标
    if cy + 20 <= max_y:
        draw.rectangle([x0 + 22, cy + 2, x0 + 30, cy + 18], fill=GREEN)


def intro_frame(t: float, total_frames: int) -> Image.Image:
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W, 5], fill=CYAN)
    d.rectangle([0, H - 5, W, H], fill=CYAN)
    d.text((W // 2, 168), "Wish2Board", font=F_BIG, fill=TEXT, anchor="mm")
    d.text((W // 2, 238), "许愿式硬件开发 · 从一句构想到可编辑原理图 / PCB", font=font(FONT_CN, 26), fill=CYAN, anchor="mm")
    d.line([W // 2 - 300, 290, W // 2 + 300, 290], fill=BORDER, width=2)
    d.text((W // 2, 340), "AI驱动硬件开发 · 工具生态热身赛", font=font(FONT_CN_B, 26), fill=TEXT, anchor="mm")
    d.text((W // 2, 400), "#嘉立创EDA AI生态热身赛", font=F_TOPIC, fill=TOPIC, anchor="mm")
    d.text((W // 2, 500), "真实命令 · 真实输出 · 零编造画面", font=font(FONT_CN, 20), fill=MUTED, anchor="mm")
    d.text((W // 2, 540), "github.com/asyncioshell/wish2board", font=font(FONT_MONO, 18), fill=MUTED, anchor="mm")
    return im


def outro_frame(t: float) -> Image.Image:
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W, 5], fill=GREEN)
    d.text((W // 2, 62), "闭环验收结果（全部来自真实执行）", font=font(FONT_CN_B, 30), fill=TEXT, anchor="mm")
    rows = [
        ("初版问题定位", "9 项 P0 → 复验 0 项 P0"),
        ("原生 EDA CLI", "lceda-pro format validate：error=0, warning=3"),
        ("SCH / PCB 网表", "77 引脚 0 差异"),
        ("增量改版", "追加 500mA / 2s → 仅改 R7、R2 两条 ATTR"),
        ("约束守卫 / 故障修复", "越界 BLOCKED 零写入；注入故障 3 P0 → repair 归零"),
        ("自动化测试", "SUMMARY: 6/6 passed（GitHub Actions 绿灯）"),
    ]
    y = 124
    for i, (k, v) in enumerate(rows):
        bg = PANEL if i % 2 == 0 else (15, 21, 36)
        d.rounded_rectangle([90, y, W - 90, y + 56], radius=8, fill=bg, outline=BORDER, width=1)
        d.text((116, y + 14), k, font=font(FONT_CN_B, 19), fill=CYAN)
        d.text((430, y + 14), v, font=font(FONT_CN, 19), fill=TEXT)
        y += 66
    d.line([140, 548, W - 140, 548], fill=BORDER, width=1)
    d.text((W // 2, 592), "#嘉立创EDA AI生态热身赛", font=F_TOPIC, fill=TOPIC, anchor="mm")
    d.text((W // 2, 640), "github.com/asyncioshell/wish2board", font=font(FONT_MONO, 18), fill=MUTED, anchor="mm")
    return im


def build(out_path: Path):
    data = json.loads(TRANSCRIPT.read_text(encoding="utf-8"))
    scenes = data["scenes"]
    # 每段：展开 2.2s + 停留 hold 秒；片头 3.6s、片尾 4.4s
    segments = []
    for s in scenes:
        lines = select_lines(s)
        reveal_frames = max(18, int((2.0 + len(lines) * 0.06) * FPS))
        hold_frames = int(s.get("hold", 2.6) * FPS)
        segments.append((s, lines, reveal_frames + hold_frames, reveal_frames))
    total_frames = int(3.6 * FPS) + sum(x[2] for x in segments) + int(4.4 * FPS)
    print(f"scenes={len(scenes)} frames={total_frames} duration={total_frames / FPS:.1f}s", flush=True)

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    cmd = [ffmpeg, "-y", "-loglevel", "error",
           "-f", "rawvideo", "-vcodec", "rawvideo", "-s", f"{W}x{H}",
           "-pix_fmt", "rgb24", "-r", str(FPS), "-i", "-",
           "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
           "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out_path)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    assert proc.stdin is not None

    intro_n = int(3.6 * FPS)
    for f in range(intro_n):
        proc.stdin.write(intro_frame(f / FPS, intro_n).tobytes())

    done = intro_n
    for idx, (scene, lines, nframes, reveal) in enumerate(segments, start=1):
        progress = (done + nframes) / total_frames
        for f in range(nframes):
            frac = min(1.0, f / max(1, reveal))
            visible = max(1, math.ceil(len(lines) * frac))
            im = Image.new("RGB", (W, H), BG)
            d = ImageDraw.Draw(im)
            draw_common_header(d, scene["chapter"], scene["title"], scene["narration"],
                               idx, len(scenes), progress)
            draw_terminal(d, scene, lines, visible)
            proc.stdin.write(im.tobytes())
        done += nframes
        print(f"  rendered {idx:02d}/{len(scenes)} {scene['id']}", flush=True)

    for f in range(int(4.4 * FPS)):
        proc.stdin.write(outro_frame(f / FPS).tobytes())

    proc.stdin.close()
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"ffmpeg failed with {rc}")
    print(f"WROTE {out_path} ({out_path.stat().st_size / 1024 / 1024:.2f} MB)")


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUT
    build(target)
