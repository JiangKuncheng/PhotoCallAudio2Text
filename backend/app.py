"""FastAPI 服务：提供本地转写 API 并托管前端页面。"""
from __future__ import annotations

import threading
import time
import uuid
import json
import queue
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .engine import TranscriptionEngine

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
UPLOAD_DIR = BASE_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

app = FastAPI(title="通话转写助手", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

engine = TranscriptionEngine()


class Job:
    def __init__(self, job_id: str) -> None:
        self.id = job_id
        self.status = "queued"
        self.progress = 0.0
        self.message = "等待处理"
        self.result = None
        self.error = None
        self.created_at = time.time()
        self.events: queue.Queue = queue.Queue()
        self.segments: list[dict] = []
        self.lock = threading.Lock()

    def to_dict(self) -> dict:
        d = {
            "id": self.id,
            "status": self.status,
            "progress": round(self.progress, 3),
            "message": self.message,
            "error": self.error,
            "result": self.result,
        }
        return d


JOBS: dict[str, Job] = {}
JOBS_LOCK = threading.Lock()


def _run_job(job: Job, audio_path: Path) -> None:
    def emit(ev: dict) -> None:
        with job.lock:
            if ev["type"] == "progress":
                job.progress = float(ev.get("progress", 0))
                job.message = str(ev.get("message", ""))
            elif ev["type"] == "sentence":
                seg = ev["segment"]
                job.segments.append(seg)
                ev["index"] = len(job.segments) - 1
            elif ev["type"] == "done":
                job.result = ev.get("result")
                job.progress = 1.0
                job.message = "转写完成"
                job.status = "done"
        job.events.put(ev)

    try:
        job.status = "processing"
        engine.transcribe_stream(str(audio_path), emit=emit)
    except Exception as exc:  # noqa: BLE001
        job.status = "error"
        job.error = f"{type(exc).__name__}: {exc}"
        job.message = "转写失败"
        job.events.put({"type": "failed", "error": job.error})
    finally:
        try:
            audio_path.unlink(missing_ok=True)
        except OSError:
            pass


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "name": "通话转写助手", "version": "1.0.0"}


@app.post("/api/transcribe")
def create_transcribe_job(file: UploadFile = File(...)) -> dict:
    suffix = Path(file.filename or "audio.bin").suffix.lower()
    allowed = {".aac", ".amr", ".m4a", ".mp3", ".wav", ".opus", ".ogg", ".flac", ".mp4", ".m4b", ".wma", ".3gp", ".caf", ".webm"}
    if suffix not in allowed:
        raise HTTPException(status_code=400, detail=f"不支持的音频格式：{suffix or '未知'}")

    job_id = uuid.uuid4().hex
    save_path = UPLOAD_DIR / f"{job_id}{suffix}"
    content = file.file.read()
    save_path.write_bytes(content)

    job = Job(job_id)
    with JOBS_LOCK:
        JOBS[job_id] = job

    threading.Thread(target=_run_job, args=(job, save_path), daemon=True).start()
    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    with JOBS_LOCK:
        job = JOBS.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return job.to_dict()


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _stream_generator(job: Job):
    with job.lock:
        status = job.status
        snapshot = list(job.segments)
        result = job.result
        error = job.error

    for idx, seg in enumerate(snapshot):
        yield _sse("sentence", {"index": idx, "segment": seg})

    if status == "done":
        yield _sse("done", {"result": result})
        return
    if status == "error":
        yield _sse("failed", {"error": error})
        return

    cursor = len(snapshot)
    while True:
        try:
            ev = job.events.get(timeout=15)
        except queue.Empty:
            yield ": keepalive\n\n"
            continue

        if ev["type"] == "sentence":
            if ev.get("index", -1) < cursor:
                continue
            yield _sse("sentence", ev)
        elif ev["type"] == "progress":
            yield _sse("progress", ev)
        elif ev["type"] == "done":
            yield _sse("done", ev)
            return
        elif ev["type"] == "failed":
            yield _sse("failed", ev)
            return


@app.get("/api/transcribe/{job_id}/stream")
def stream_job(job_id: str):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return StreamingResponse(
        _stream_generator(job),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/")
def index() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")


app.mount("/", StaticFiles(directory=FRONTEND_DIR), name="static")

