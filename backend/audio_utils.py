"""音频解码与预处理工具。

统一把任意常见格式（AAC/AMR/M4A/MP3/WAV/OPUS 等）解码为
16kHz、s16、保持原始声道数的 float32 numpy 数组。解码使用 PyAV
（自带 FFmpeg），不依赖系统 ffmpeg。
"""
from __future__ import annotations

import io

import av
import numpy as np

TARGET_SAMPLE_RATE = 16000


def decode_audio(path: str | bytes, target_sr: int = TARGET_SAMPLE_RATE) -> tuple[np.ndarray, int]:
    """解码音频，返回 (samples, sample_rate)。

    samples 形状为 (num_samples, num_channels)，float32，范围约 [-1, 1]。
    """
    if isinstance(path, bytes):
        container = av.open(io.BytesIO(path))
    else:
        container = av.open(path)
    stream = container.streams.audio[0]

    resampler = av.AudioResampler(format="s16", rate=target_sr)
    chunks: list[np.ndarray] = []

    for frame in container.decode(stream):
        for rf in resampler.resample(frame):
            chunks.append(_frame_to_ndarray(rf))
    for rf in resampler.resample(None):
        chunks.append(_frame_to_ndarray(rf))
    container.close()

    if not chunks:
        raise ValueError("音频文件没有可解码的内容")

    audio = np.concatenate(chunks, axis=0).astype(np.float32) / 32768.0
    return audio, target_sr


def _frame_to_ndarray(frame: av.AudioFrame) -> np.ndarray:
    """把重采样后的 s16 packed 帧转成 (samples, channels) 的 int16 数组。"""
    channels = len(frame.layout.channels)
    buf = frame.planes[0]
    arr = np.frombuffer(buf, dtype=np.int16)
    if arr.size == 0:
        return np.empty((0, channels), dtype=np.int16)
    return arr.reshape(-1, channels)


def to_mono(audio: np.ndarray) -> np.ndarray:
    """多声道转单声道（平均混合），返回一维 float32 数组。"""
    if audio.ndim == 1:
        return audio.astype(np.float32)
    return audio.mean(axis=1).astype(np.float32)


def write_wav(path: str, audio: np.ndarray, sr: int) -> None:
    """把 float32 音频写入 16bit PCM WAV，便于试听或调试。"""
    import wave

    if audio.ndim == 1:
        audio = audio[:, None]
    pcm = np.clip(audio, -1.0, 1.0)
    pcm = (pcm * 32767.0).astype(np.int16)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(audio.shape[1])
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())

