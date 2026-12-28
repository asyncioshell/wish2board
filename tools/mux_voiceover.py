"""把外部配音音频合入 wish2board-demo.mp4（不改变画面）。

用法: python tools/mux_voiceover.py <voiceover.wav|mp3|m4a> [输出路径]
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import imageio_ffmpeg

ROOT = Path(__file__).resolve().parent.parent
VIDEO = ROOT.parent / "wish2board-demo.mp4"
DEFAULT_OUT = ROOT.parent / "wish2board-demo-voiced.mp4"


def main() -> int:
    if len(sys.argv) < 2:
        print("用法: python tools/mux_voiceover.py <配音音频路径> [输出MP4路径]", file=sys.stderr)
        return 2
    audio = Path(sys.argv[1]).expanduser().resolve()
    if not audio.is_file():
        print(f"音频不存在: {audio}", file=sys.stderr)
        return 1
    out = Path(sys.argv[2]).expanduser().resolve() if len(sys.argv) > 2 else DEFAULT_OUT
    if not VIDEO.is_file():
        print(f"原始演示视频不存在: {VIDEO}", file=sys.stderr)
        return 1

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    # 音频归一化到 -16 LUFS 左右、轻微限幅；不足片长补静音，超出则截断；淡入淡出
    af = ("loudnorm=I=-16:TP=-1.5:LRA=9,"
          "apad=whole_dur=79.2,atrim=duration=79.2,"
          "afade=t=in:st=0:d=0.3,afade=t=out:st=78.7:d=0.5")
    cmd = [ffmpeg, "-y", "-loglevel", "error",
           "-i", str(VIDEO), "-i", str(audio),
           "-filter_complex", f"[1:a]{af}[a]",
           "-map", "0:v:0", "-map", "[a]",
           "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
           "-t", "79.2", "-movflags", "+faststart", str(out)]
    print("运行:", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True)
    print(f"WROTE {out} ({out.stat().st_size / 1024 / 1024:.2f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
