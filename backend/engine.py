"""转写引擎：ASR + 说话人分离。

策略：
1. 先解码音频为 16kHz。
2. 若为双声道且两声道的相关性低、各自有独立语音活动，则判定为
   “通话双方分别录在两个声道”，直接按声道区分通话者1/通话者2。
3. 否则视为单声道混合音频，用 FunASR 的 Cam++ 说话人分离。
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field

import numpy as np

from .audio_utils import decode_audio, to_mono

SENTENCE_ENDERS = set("。！？!?；;…")


def _is_content(ch: str) -> bool:
    """判断字符是否是需要消耗一个时间戳的“内容字符”。"""
    if ch.isspace() or ch in "，。！？!?；;：:、,.":
        return False
    return True


@dataclass
class Segment:
    start: float
    end: float
    text: str
    speaker: int = 0


@dataclass
class Transcript:
    segments: list[Segment] = field(default_factory=list)
    speakers: list[str] = field(default_factory=list)
    duration: float = 0.0
    mode: str = "mono"
    engine: str = "funasr"

    def to_dict(self) -> dict:
        return {
            "segments": [
                {
                    "start": round(s.start, 2),
                    "end": round(s.end, 2),
                    "text": s.text,
                    "speaker": s.speaker,
                }
                for s in self.segments
            ],
            "speakers": [
                {"id": i, "label": f"通话者{i + 1}"}
                for i in range(len(self.speakers) if self.speakers else 1)
            ],
            "duration": round(self.duration, 2),
            "mode": self.mode,
            "engine": self.engine,
            "text": "\n".join(self._line(s) for s in self.segments),
        }

    @staticmethod
    def _fmt_time(sec: float) -> str:
        sec = int(sec)
        h, rem = divmod(sec, 3600)
        m, s = divmod(rem, 60)
        return f"{h:02d}:{m:02d}:{s:02d}"

    def _line(self, s: Segment) -> str:
        prefix = f"[{self._fmt_time(s.start)}] "
        if self.speakers:
            return f"{prefix}通话者{s.speaker + 1}: {s.text}"
        return f"{prefix}{s.text}"


class TranscriptionEngine:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._asr_model = None
        self._dia_model = None

    def _get_asr_model(self):
        if self._asr_model is None:
            from funasr import AutoModel

            self._asr_model = AutoModel(
                model="paraformer-zh",
                vad_model="fsmn-vad",
                punc_model="ct-punc",
                disable_update=True,
                device="cpu",
            )
        return self._asr_model

    def _get_dia_model(self):
        if self._dia_model is None:
            from funasr import AutoModel

            self._dia_model = AutoModel(
                model="paraformer-zh",
                vad_model="fsmn-vad",
                punc_model="ct-punc",
                spk_model="cam++",
                disable_update=True,
                device="cpu",
            )
        return self._dia_model

    def transcribe(self, audio_path: str | bytes, progress_cb=None) -> Transcript:
        audio, sr = decode_audio(audio_path)
        duration = audio.shape[0] / sr

        def report(p: float, msg: str) -> None:
            if progress_cb:
                progress_cb(p, msg)

        mode = self._detect_mode(audio, sr)
        report(0.05, f"音频解码完成，时长 {duration / 60:.1f} 分钟，识别方式：{mode}")

        if mode == "stereo":
            return self._transcribe_stereo(audio, duration, report)
        return self._transcribe_mono(audio, duration, report)

    def transcribe_stream(self, audio_path: str | bytes, emit) -> Transcript:
        """流式转写：每识别完一句就回调 emit。

        emit 接收一个 dict，约定：
          {"type": "progress", "progress": 0.0-1.0, "message": "..."}
          {"type": "sentence", "segment": {"start", "end", "text", "speaker"}}
          {"type": "done", "result": {...}}
        """
        audio, sr = decode_audio(audio_path)
        duration = audio.shape[0] / sr
        mode = self._detect_mode(audio, sr)
        emit({"type": "progress", "progress": 0.03, "message": f"音频解码完成，识别方式：{mode}"})

        if mode == "stereo":
            return self._stream_stereo(audio, sr, duration, emit)
        return self._stream_mono(audio, sr, duration, emit)

    def _stream_stereo(self, audio: np.ndarray, sr: int, duration: float, emit) -> Transcript:
        model = self._get_asr_model()
        items: list[tuple[float, float, int]] = []
        for ch in (0, 1):
            for s, e in self._vad_segments(audio[:, ch], sr):
                items.append((s, e, ch))
        items.sort(key=lambda x: (x[0], x[1]))

        segments: list[Segment] = []
        total = max(len(items), 1)
        for i, (s, e, ch) in enumerate(items):
            emit({
                "type": "progress",
                "progress": 0.06 + 0.88 * (i / total),
                "message": f"正在识别（{i + 1}/{total}）…",
            })
            chunk = audio[int(s * sr):int(e * sr), ch].astype(np.float32)
            for seg in self._run_asr(model, chunk, speaker=ch, offset=s):
                segments.append(seg)
                emit({"type": "sentence", "segment": {
                    "start": round(seg.start, 2),
                    "end": round(seg.end, 2),
                    "text": seg.text,
                    "speaker": seg.speaker,
                }})

        tr = Transcript(
            segments=segments,
            speakers=["通话者1", "通话者2"],
            duration=duration,
            mode="stereo",
            engine="funasr",
        )
        emit({"type": "done", "result": tr.to_dict()})
        return tr

    def _stream_mono(self, audio: np.ndarray, sr: int, duration: float, emit) -> Transcript:
        # 单声道说话人分离需要全局聚类，先整体计算，再逐句推送结果。
        tr = self._transcribe_mono(audio, duration, lambda p, m: emit(
            {"type": "progress", "progress": 0.1 + 0.8 * p, "message": m}
        ))
        for seg in tr.segments:
            emit({"type": "sentence", "segment": {
                "start": round(seg.start, 2),
                "end": round(seg.end, 2),
                "text": seg.text,
                "speaker": seg.speaker,
            }})
        emit({"type": "done", "result": tr.to_dict()})
        return tr

    def _detect_mode(self, audio: np.ndarray, sr: int) -> str:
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

    def _transcribe_stereo(self, audio: np.ndarray, duration: float, report) -> Transcript:
        model = self._get_asr_model()
        tr = Transcript(
            duration=duration,
            mode="stereo",
            engine="funasr",
            speakers=["通话者1", "通话者2"],
        )
        all_segments: list[Segment] = []

        for ch_idx, label in ((0, 0), (1, 1)):
            report(0.1 + 0.42 * ch_idx, f"正在识别声道 {ch_idx + 1}（通话者{ch_idx + 1}）…")
            mono = audio[:, ch_idx].astype(np.float32)
            segs = self._run_asr(model, mono, speaker=label)
            all_segments.extend(segs)

        all_segments.sort(key=lambda s: (s.start, s.end))
        tr.segments = self._dedupe_merge(all_segments)
        report(0.96, "整理结果…")
        return tr

    def _transcribe_mono(self, audio: np.ndarray, duration: float, report) -> Transcript:
        mono = to_mono(audio)
        report(0.1, "正在做语音识别与说话人分离…")
        try:
            model = self._get_dia_model()
            segs, speakers = self._run_diarization(model, mono)
            if speakers:
                report(0.96, "整理结果…")
                return Transcript(
                    segments=segs,
                    speakers=speakers,
                    duration=duration,
                    mode="mono",
                    engine="funasr",
                )
        except Exception:
            pass

        # 兜底：仅做 ASR，不区分说话人
        model = self._get_asr_model()
        segs = self._run_asr(model, mono, speaker=0)
        report(0.96, "整理结果…")
        return Transcript(
            segments=segs,
            speakers=[],
            duration=duration,
            mode="mono",
            engine="funasr",
        )

    def _run_asr(self, model, mono: np.ndarray, speaker: int, offset: float = 0.0) -> list[Segment]:
        res = model.generate(input=mono, batch_size_s=60)
        return self._parse_result(res, speaker=speaker, offset=offset)

    def _run_diarization(self, model, mono: np.ndarray) -> tuple[list[Segment], list[str]]:
        res = model.generate(input=mono, batch_size_s=60)
        segs: list[Segment] = []
        spk_ids: set[int] = set()
        for item in res or []:
            for si in item.get("sentence_info", []) or []:
                text = (si.get("text") or "").strip()
                if not text:
                    continue
                start = float(si.get("start", 0)) / 1000.0
                end = float(si.get("end", 0)) / 1000.0
                if end <= start:
                    continue
                spk = int(si.get("spk", 0))
                spk_ids.add(spk)
                segs.append(Segment(start=start, end=end, text=text, speaker=spk))
        if segs and len(spk_ids) > 1:
            speakers = [f"通话者{i + 1}" for i in sorted(spk_ids)]
            return segs, speakers
        return [], []

    def _parse_result(self, res, speaker: int, offset: float = 0.0) -> list[Segment]:
        """把 SeacoParaformer 的 text + 逐字 timestamp 还原成逐句。"""
        segs: list[Segment] = []
        for item in res or []:
            text = (item.get("text") or "").strip()
            ts = item.get("timestamp") or []
            if not text:
                continue
            if not ts:
                segs.append(Segment(start=offset, end=offset, text=text, speaker=speaker))
                continue

            for s_text, s_start, s_end in self._split_sentences(text, ts):
                if s_text:
                    segs.append(Segment(
                        start=offset + s_start,
                        end=offset + s_end,
                        text=s_text,
                        speaker=speaker,
                    ))
        return segs

    @staticmethod
    def _vad_segments(
        mono: np.ndarray,
        sr: int,
        thr: float = 0.008,
        min_sil: float = 0.35,
        min_dur: float = 0.25,
        pad: float = 0.18,
    ) -> list[tuple[float, float]]:
        """基于短时能量的语音活动检测，返回 [(start, end), ...]（秒）。"""
        win = int(sr * 0.02)
        n = len(mono) // win
        if n < 1:
            return []
        rms = np.sqrt(np.mean(mono[: n * win].reshape(-1, win) ** 2, axis=1) + 1e-12)
        voice = rms > thr

        runs: list[tuple[int, int]] = []
        i = 0
        while i < n:
            if voice[i]:
                j = i
                while j < n and voice[j]:
                    j += 1
                runs.append((i, j))
                i = j
            else:
                i += 1
        if not runs:
            return []

        min_sil_frames = int(min_sil * sr / win)
        merged = [list(runs[0])]
        for a, b in runs[1:]:
            if a - merged[-1][1] <= min_sil_frames:
                merged[-1][1] = b
            else:
                merged.append([a, b])

        min_dur_frames = int(min_dur * sr / win)
        pad_frames = int(pad * sr / win)
        out: list[tuple[float, float]] = []
        for a, b in merged:
            if b - a < min_dur_frames:
                continue
            s = max(0, a - pad_frames)
            e = min(n, b + pad_frames)
            out.append((s * win / sr, e * win / sr))
        return out

    @staticmethod
    def _split_sentences(text: str, ts: list) -> list[tuple[str, float, float]]:
        """按句末标点切句，并把每个内容字符对齐到对应时间戳。"""
        char_ts: list[tuple[str, float, float]] = []
        ti = 0
        for ch in text:
            if ch.isspace():
                continue
            if _is_content(ch):
                if ti < len(ts):
                    start = float(ts[ti][0]) / 1000.0
                    end = float(ts[ti][1]) / 1000.0
                    char_ts.append((ch, start, end))
                    ti += 1
                else:
                    char_ts.append((ch, 0.0, 0.0))
            else:
                if char_ts:
                    prev = list(char_ts[-1])
                    prev[0] += ch
                    char_ts[-1] = tuple(prev)

        sentences: list[tuple[str, float, float]] = []
        buf = ""
        buf_start = None
        buf_end = 0.0
        for ch, start, end in char_ts:
            if buf_start is None:
                buf_start = start
            buf += ch
            buf_end = max(buf_end, end)
            if ch in SENTENCE_ENDERS:
                sentences.append((buf, buf_start, buf_end))
                buf = ""
                buf_start = None
        if buf:
            sentences.append((buf, buf_start or 0.0, buf_end))
        return sentences

    def _dedupe_merge(self, segs: list[Segment]) -> list[Segment]:
        if not segs:
            return []
        segs = sorted(segs, key=lambda s: (s.start, s.end))
        merged: list[Segment] = []
        for s in segs:
            if (
                merged
                and merged[-1].speaker == s.speaker
                and s.start <= merged[-1].end + 0.6
                and (s.text == merged[-1].text or s.start <= merged[-1].start + 0.05)
            ):
                prev = merged[-1]
                if s.text == prev.text:
                    prev.end = max(prev.end, s.end)
                    continue
            merged.append(s)
        return merged

