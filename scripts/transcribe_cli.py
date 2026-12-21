"""命令行转写工具：本地跑一次转写并输出 JSON/TXT。

用法：
    python scripts/transcribe_cli.py 音频文件 [--out 输出目录]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("MODELSCOPE_CACHE", str(PROJECT_ROOT / "models"))
os.environ.setdefault("PYTHONIOENCODING", "utf-8")

sys.path.insert(0, str(PROJECT_ROOT))

from backend.engine import TranscriptionEngine  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="本地通话录音转写")
    parser.add_argument("audio", help="音频文件路径")
    parser.add_argument("--out", default="output", help="输出目录")
    args = parser.parse_args()

    audio_path = Path(args.audio)
    if not audio_path.exists():
        print(f"文件不存在：{audio_path}", file=sys.stderr)
        return 1

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    engine = TranscriptionEngine()

    def progress(p: float, msg: str) -> None:
        print(f"[{p * 100:5.1f}%] {msg}", flush=True)

    print(f"开始转写：{audio_path.name}", flush=True)
    transcript = engine.transcribe(str(audio_path), progress_cb=progress)
    result = transcript.to_dict()

    json_path = out_dir / (audio_path.stem + ".json")
    txt_path = out_dir / (audio_path.stem + ".txt")
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    txt_path.write_text(result["text"], encoding="utf-8")

    print(f"完成。结果已保存到：", flush=True)
    print(f"  {json_path}", flush=True)
    print(f"  {txt_path}", flush=True)
    print("---- 转写预览 ----", flush=True)
    print(result["text"][:2000], flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

