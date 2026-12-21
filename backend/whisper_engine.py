"""轻量离线引擎：faster-whisper + 双声道分人。

不依赖 torch / FunASR，适用于打包成体积较小的离线安装包。
双声道通话录音按左右声道区分通话者；单声道仅做整段识别（不区分说话人）。
"""
from __future__ import annotations

import threading

import numpy as np

from .audio_utils import decode_audio, to_mono


class WhisperTranscriptionEngine:
    def __init__(self, model_path: str, language: str = "zh") -> None:
        self._model_path = model_path
        self._language = language
        self._lock = threading.Lock()
        self._model = None

    def _get_model(self):
        if self._model is None:
            from faster_whisper import WhisperModel

            self._model = WhisperModel(
                self._model_path, device="cpu", compute_type="int8"
            )
        return self._model

    def transcribe_stream(self, audio_path: str | bytes, emit) -> dict:
        audio, sr = decode_audio(audio_path)
        duration = audio.shape[0] / sr
        mode = self._detect_mode(audio, sr)
        emit({"type": "progress", "progress": 0.03, "message": f"音频解码完成，识别方式：{mode}"})

        model = self._get_model()
        segments: list[dict] = []

        if mode == "stereo":
            items: list[tuple[float, float, int]] = []
            for ch in (0, 1):
                for s, e in self._vad_segments(audio[:, ch], sr):
                    items.append((s, e, ch))
            items.sort(key=lambda x: (x[0], x[1]))
            total = max(len(items), 1)
            for i, (s, e, ch) in enumerate(items):
                emit({
                    "type": "progress",
                    "progress": 0.06 + 0.88 * (i / total),
                    "message": f"正在识别（{i + 1}/{total}）…",
                })
                chunk = audio[int(s * sr):int(e * sr), ch].astype(np.float32)
                seg_iter, _info = model.transcribe(
                    chunk,
                    language=self._language,
                    vad_filter=False,
                    word_timestamps=False,
                )
                for seg in seg_iter:
                    text = (seg.text or "").strip()
                    if not text:
                        continue
                    item = {
                        "start": round(s + seg.start, 2),
                        "end": round(s + seg.end, 2),
                        "text": text,
                        "speaker": ch,
                    }
                    segments.append(item)
                    emit({"type": "sentence", "segment": item})
            result = {
                "segments": segments,
                "speakers": [{"id": 0, "label": "通话者1"}, {"id": 1, "label": "通话者2"}],
                "duration": round(duration, 2),
                "mode": "stereo",
                "engine": "whisper",
                "text": self._render(segments, ["通话者1", "通话者2"]),
            }
        else:
            emit({"type": "progress", "progress": 0.1, "message": "正在识别…"})
            mono = to_mono(audio)
            seg_iter, _info = model.transcribe(
                mono, language=self._language, vad_filter=True, word_timestamps=False
            )
            for i, seg in enumerate(seg_iter):
                text = (seg.text or "").strip()
                if not text:
                    continue
                item = {
                    "start": round(seg.start, 2),
                    "end": round(seg.end, 2),
                    "text": text,
                    "speaker": 0,
                }
                segments.append(item)
                emit({
                    "type": "progress",
                    "progress": 0.1 + 0.85 * min(1.0, i / 100),
                    "message": f"已识别 {len(segments)} 句",
                })
                emit({"type": "sentence", "segment": item})
            result = {
                "segments": segments,
                "speakers": [{"id": 0, "label": "通话者1"}],
                "duration": round(duration, 2),
                "mode": "mono",
                "engine": "whisper",
                "text": self._render(segments, ["通话者1"]),
            }

        emit({"type": "done", "result": result})
        return result

    @staticmethod
    def _render(segments: list[dict], speakers: list[str]) -> str:
        lines = []
        for s in segments:
            t = int(s["start"])
            h, rem = divmod(t, 3600)
            m, sec = divmod(rem, 60)
            label = speakers[s["speaker"]] if s["speaker"] < len(speakers) else f"通话者{s['speaker'] + 1}"
            lines.append(f"[{h:02d}:{m:02d}:{sec:02d}] {label}: {s['text']}")
        return "\n".join(lines)

    @staticmethod
    def _detect_mode(audio: np.ndarray, sr: int) -> str:
        if audio.ndim != 2 or audio.shape[1] < 2:
            return "mono"
        ch0 = audio[:, 0]
        ch1 = audio[:, 1]
        corr = float(np.corrcoef(ch0, ch1)[0, 1]) if len(ch0) > 1 else 0.0
        if not np.isfinite(corr):
            corr = 0.0
        win = int(sr * 0.5)
        usable = len(ch0) // win * win
        if usable <= 0:
            return "mono"
        e0 = np.sqrt(np.mean(ch0[:usable].reshape(-1, win) ** 2, axis=1) + 1e-12)
        e1 = np.sqrt(np.mean(ch1[:usable].reshape(-1, win) ** 2, axis=1) + 1e-12)
        thr = 0.01
        only0 = int(((e0 > thr) & (e1 <= thr)).sum())
        only1 = int(((e1 > thr) & (e0 <= thr)).sum())
        both = int(((e0 > thr) & (e1 > thr)).sum())
        if abs(corr) < 0.35 and only0 > 5 and only1 > 5 and both < only0 + only1:
            return "stereo"
        return "mono"

    @staticmethod
    def _vad_segments(
        mono: np.ndarray,
        sr: int,
        thr: float = 0.008,
        min_sil: float = 0.4,
        min_dur: float = 0.3,
        pad: float = 0.2,
    ) -> list[tuple[float, float]]:
        win = int(sr * 0.02)
        n = len(mono) // win
        if n < 1:
            return []
        rms = np.sqrt(np.mean(mono[: n * win].reshape(-1, win) ** 2, axis=1) + 1e-12)
        voice = rms > thr
        runs: list[list[int]] = []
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
        min_sil_f = int(min_sil * sr / win)
        merged = [runs[0]]
        for a, b in runs[1:]:
            if a - merged[-1][1] <= min_sil_f:
                merged[-1][1] = b
            else:
                merged.append([a, b])
        min_dur_f = int(min_dur * sr / win)
        pad_f = int(pad * sr / win)
        out = []
        for a, b in merged:
            if b - a < min_dur_f:
                continue
            s = max(0, a - pad_f)
            e = min(n, b + pad_f)
            out.append((s * win / sr, e * win / sr))
        return out

