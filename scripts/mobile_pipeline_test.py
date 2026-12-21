import sys
from pathlib import Path

import numpy as np
import sherpa_onnx

sys.path.insert(0, ".")
from backend.audio_utils import decode_audio

ROOT = Path(".")
ASR_MODEL = "apk_build/app/src/main/assets/model/model.int8.onnx"
TOKENS = "apk_build/app/src/main/assets/model/tokens.txt"
PUNC_MODEL = "apk_build/app/src/main/assets/model/punc.onnx"


def vad_segments(mono, sr):
    win = sr // 50
    n = len(mono) // win
    if n < 1:
        return []
    rms = np.sqrt(np.mean(mono[: n * win].reshape(-1, win) ** 2, axis=1) + 1e-12)
    voice = rms > 0.008
    runs = []
    i = 0
    while i < n:
        if voice[i]:
            j = i
            while j < n and voice[j]:
                j += 1
            runs.append([i, j])
            i = j
        else:
            i += 1
    if not runs:
        return []
    min_sil_f = int(0.35 * sr / win)
    merged = [runs[0]]
    for a, b in runs[1:]:
        if a - merged[-1][1] <= min_sil_f:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    min_dur_f = int(0.25 * sr / win)
    pad_f = int(0.15 * sr / win)
    out = []
    for a, b in merged:
        if b - a < min_dur_f:
            continue
        s = max(0, a - pad_f)
        e = min(n, b + pad_f)
        out.append((s * win / sr, e * win / sr))
    return out


def split_punc(text):
    enders = "。！？!?；;…"
    out = []
    cur = ""
    for ch in text:
        cur += ch
        if ch in enders:
            if cur.strip():
                out.append(cur.strip())
            cur = ""
    if cur.strip():
        out.append(cur.strip())
    return out


def main():
    a, sr = decode_audio("WeChatRecording_20261218102926.aac")
    rec = sherpa_onnx.OfflineRecognizer.from_paraformer(
        paraformer=ASR_MODEL, tokens=TOKENS, num_threads=2,
        sample_rate=16000, feature_dim=80, decoding_method="greedy_search", debug=False,
    )
    punc = sherpa_onnx.OfflinePunctuation(
        sherpa_onnx.OfflinePunctuationConfig(
            model=sherpa_onnx.OfflinePunctuationModelConfig(
                ct_transformer=PUNC_MODEL, num_threads=2, debug=False
            )
        )
    )
    all_segs = []
    for ch, label in ((0, "通话者1"), (1, "通话者2")):
        print(f"识别 {label} …", flush=True)
        mono = a[:, ch].astype("float32")
        for st, en in vad_segments(mono, sr):
            i0 = int(st * sr)
            i1 = min(int(en * sr), len(mono))
            if i1 - i0 < sr // 10:
                continue
            s = rec.create_stream()
            s.accept_waveform(16000, mono[i0:i1])
            rec.decode_stream(s)
            text = punc.add_punctuation(s.result.text)
            for sentence in split_punc(text):
                all_segs.append({"start": st, "end": en, "text": sentence, "speaker": ch})
    all_segs.sort(key=lambda x: x["start"])
    lines = []
    for seg in all_segs:
        t = int(seg["start"])
        h, m, ss = t // 3600, (t % 3600) // 60, t % 60
        label = "通话者1" if seg["speaker"] == 0 else "通话者2"
        lines.append(f"[{h:02d}:{m:02d}:{ss:02d}] {label}: {seg['text']}")
    out = "\n".join(lines)
    Path("output/mobile_transcript.txt").write_text(out, encoding="utf-8")
    print(f"完成，共 {len(all_segs)} 句，已保存 output/mobile_transcript.txt", flush=True)
    print(out[:1200], flush=True)


if __name__ == "__main__":
    main()

