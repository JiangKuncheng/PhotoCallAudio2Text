"use strict";

const state = {
  jobId: null,
  es: null,
  result: null,
  mediaRecorder: null,
  recording: false,
  chunks: [],
  recordTimer: null,
  recordSeconds: 0,
};

const $ = (id) => document.getElementById(id);

const els = {
  tabs: document.querySelectorAll(".tab"),
  panels: document.querySelectorAll(".tab-panel"),
  dropzone: $("dropzone"),
  fileInput: $("fileInput"),
  engineSelect: $("engineSelect"),
  speakerSelect: $("speakerSelect"),
  progressCard: $("progressCard"),
  progressMsg: $("progressMsg"),
  progressPct: $("progressPct"),
  progressFill: $("progressFill"),
  resultCard: $("resultCard"),
  resultMeta: $("resultMeta"),
  transcript: $("transcript"),
  speakerLegend: $("speakerLegend"),
  copyBtn: $("copyBtn"),
  downloadTxt: $("downloadTxt"),
  downloadSrt: $("downloadSrt"),
  recordBtn: $("recordBtn"),
  recordStatus: $("recordStatus"),
  recordTimer: $("recordTimer"),
  howtoBtn: $("howtoBtn"),
  howtoDialog: $("howtoDialog"),
  closeDialog: $("closeDialog"),
};

function fmtTime(sec) {
  sec = Math.max(0, Math.round(sec || 0));
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  const pad = (n) => String(n).padStart(2, "0");
  return h > 0 ? `${pad(h)}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
}

function fmtClock(sec) {
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  const pad = (n) => String(n).padStart(2, "0");
  return `${pad(h)}:${pad(m)}:${pad(s)}`;
}

// Tabs
els.tabs.forEach((tab) => {
  tab.addEventListener("click", () => {
    els.tabs.forEach((t) => t.classList.remove("active"));
    els.panels.forEach((p) => p.classList.remove("active"));
    tab.classList.add("active");
    $("panel-" + tab.dataset.tab).classList.add("active");
  });
});

// File select
els.fileInput.addEventListener("change", (e) => {
  const f = e.target.files && e.target.files[0];
  if (f) startTranscribe(f);
  els.fileInput.value = "";
});

["dragover", "dragenter"].forEach((ev) =>
  els.dropzone.addEventListener(ev, (e) => {
    e.preventDefault();
    els.dropzone.classList.add("dragover");
  })
);
["dragleave", "drop"].forEach((ev) =>
  els.dropzone.addEventListener(ev, (e) => {
    e.preventDefault();
    els.dropzone.classList.remove("dragover");
  })
);
els.dropzone.addEventListener("drop", (e) => {
  const f = e.dataTransfer.files && e.dataTransfer.files[0];
  if (f) startTranscribe(f);
});

// Recording
els.recordBtn.addEventListener("click", toggleRecording);

async function toggleRecording() {
  if (state.recording) {
    state.mediaRecorder.stop();
    return;
  }
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    els.recordStatus.textContent = "当前环境不支持录音";
    return;
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const mime = MediaRecorder.isTypeSupported("audio/mp4")
      ? "audio/mp4"
      : MediaRecorder.isTypeSupported("audio/webm")
      ? "audio/webm"
      : "";
    const rec = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
    state.mediaRecorder = rec;
    state.chunks = [];
    rec.ondataavailable = (e) => {
      if (e.data && e.data.size) state.chunks.push(e.data);
    };
    rec.onstop = () => {
      stream.getTracks().forEach((t) => t.stop());
      const blob = new Blob(state.chunks, { type: rec.mimeType || "audio/webm" });
      const ext = (rec.mimeType || "").includes("mp4") ? "m4a" : "webm";
      const file = new File([blob], `recording_${Date.now()}.${ext}`, { type: blob.type });
      startTranscribe(file);
    };
    rec.start();
    state.recording = true;
    state.recordSeconds = 0;
    els.recordBtn.classList.add("recording");
    els.recordStatus.textContent = "录音中，点击停止并转写";
    els.recordTimer.textContent = "00:00";
    state.recordTimer = setInterval(() => {
      state.recordSeconds++;
      els.recordTimer.textContent = fmtClock(state.recordSeconds);
    }, 1000);
  } catch (err) {
    els.recordStatus.textContent = "无法访问麦克风：" + (err && err.message ? err.message : err);
  }
}

function stopRecordingUI() {
  state.recording = false;
  clearInterval(state.recordTimer);
  els.recordBtn.classList.remove("recording");
  els.recordStatus.textContent = "点击开始录音";
}

// Transcribe flow
async function startTranscribe(file) {
  if (state.es) {
    state.es.close();
    state.es = null;
  }
  els.resultCard.classList.add("hidden");
  els.progressCard.classList.remove("hidden");
  setProgress(0, "正在上传…");

  const fd = new FormData();
  fd.append("file", file);
  fd.append("engine", els.engineSelect.value);
  fd.append("speakers", els.speakerSelect.value);

  try {
    const res = await fetch("/api/transcribe", { method: "POST", body: fd });
    if (!res.ok) {
      const j = await res.json().catch(() => ({}));
      throw new Error(j.detail || ("上传失败 " + res.status));
    }
    const j = await res.json();
    state.jobId = j.job_id;
    openStream(j.job_id);
  } catch (err) {
    els.progressCard.classList.add("hidden");
    alert("转写失败：" + err.message);
  }
}

function openStream(jobId) {
  const es = new EventSource("/api/transcribe/" + jobId + "/stream");
  state.es = es;

  es.addEventListener("open", () => {
    // 每次建立连接（含断线重连）都从服务器快照重新渲染，避免重复
    state.result = { segments: [], speakers: [], duration: 0, mode: "", engine: "" };
    els.transcript.innerHTML = "";
    els.resultCard.classList.remove("hidden");
    els.speakerLegend.innerHTML = "";
    els.resultMeta.textContent = "正在识别…";
  });

  es.addEventListener("progress", (e) => {
    const d = JSON.parse(e.data);
    setProgress(d.progress, d.message || "");
  });

  es.addEventListener("sentence", (e) => {
    const d = JSON.parse(e.data);
    appendSegment(d.segment);
  });

  es.addEventListener("done", (e) => {
    const d = JSON.parse(e.data);
    finishResult(d.result);
    es.close();
    state.es = null;
  });

  es.addEventListener("failed", (e) => {
    const d = JSON.parse(e.data);
    els.progressCard.classList.add("hidden");
    alert("转写失败：" + (d.error || "未知错误"));
    es.close();
    state.es = null;
  });

  es.onerror = () => {
    // 网络层错误：若已彻底关闭则提示
    if (es.readyState === EventSource.CLOSED) {
      els.progressCard.classList.add("hidden");
      alert("连接中断，请重试");
    }
  };
}

function setProgress(p, msg) {
  const pct = Math.round(p * 100);
  els.progressFill.style.width = pct + "%";
  els.progressPct.textContent = pct + "%";
  if (msg) els.progressMsg.textContent = msg;
}

function appendSegment(seg) {
  if (!state.result) state.result = { segments: [], speakers: [], duration: 0, mode: "", engine: "" };
  state.result.segments.push(seg);
  const colors = ["s0", "s1", "s2", "s3"];
  const div = document.createElement("div");
  div.className = "seg " + colors[seg.speaker % colors.length];
  const label = "通话者" + (seg.speaker + 1);
  div.innerHTML = `
    <div class="seg-head">
      <div class="seg-speaker">${label}</div>
      <div class="seg-time">${fmtTime(seg.start)}</div>
    </div>
    <div class="seg-text"></div>`;
  div.querySelector(".seg-text").textContent = seg.text;
  els.transcript.appendChild(div);
  els.resultCard.classList.remove("hidden");
}

function finishResult(result) {
  state.result = result;
  els.progressCard.classList.add("hidden");
  els.resultCard.classList.remove("hidden");

  const modeText =
    result.mode === "stereo" ? "双声道区分通话双方" : "AI 说话人分离";
  els.resultMeta.textContent =
    `时长 ${fmtTime(result.duration)} · ${result.segments.length} 句 · ${modeText}`;

  els.speakerLegend.innerHTML = "";
  const speakerCount = result.speakers && result.speakers.length ? result.speakers.length : 2;
  const colors = ["s0", "s1", "s2", "s3"];
  for (let i = 0; i < speakerCount; i++) {
    const label = result.speakers[i] ? result.speakers[i].label : `通话者${i + 1}`;
    const item = document.createElement("div");
    item.className = "legend-item";
    item.innerHTML = `<span class="legend-dot ${colors[i % colors.length]}"></span>${label}`;
    els.speakerLegend.appendChild(item);
  }

  els.transcript.innerHTML = "";
  result.segments.forEach((seg) => {
    const div = document.createElement("div");
    div.className = "seg " + colors[seg.speaker % colors.length];
    const label =
      result.speakers && result.speakers[seg.speaker]
        ? result.speakers[seg.speaker].label
        : `通话者${seg.speaker + 1}`;
    div.innerHTML = `
      <div class="seg-head">
        <div class="seg-speaker">${label}</div>
        <div class="seg-time">${fmtTime(seg.start)}</div>
      </div>
      <div class="seg-text"></div>`;
    div.querySelector(".seg-text").textContent = seg.text;
    els.transcript.appendChild(div);
  });
  window.scrollTo({ top: els.resultCard.offsetTop - 20, behavior: "smooth" });
}

function buildTxt() {
  const r = state.result;
  if (!r) return "";
  const lines = r.segments.map((seg) => {
    const label =
      r.speakers && r.speakers[seg.speaker] ? r.speakers[seg.speaker].label : `通话者${seg.speaker + 1}`;
    return `[${fmtClock(seg.start)}] ${label}：${seg.text}`;
  });
  return lines.join("\n");
}

function buildSrt() {
  const r = state.result;
  if (!r) return "";
  const pad = (n) => String(n).padStart(2, "0");
  const ts = (sec) => {
    const ms = Math.round((sec % 1) * 1000);
    const s = Math.floor(sec);
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const ss = s % 60;
    return `${pad(h)}:${pad(m)}:${pad(ss)},${String(ms).padStart(3, "0")}`;
  };
  return r.segments
    .map((seg, i) => {
      const label =
        r.speakers && r.speakers[seg.speaker] ? r.speakers[seg.speaker].label : `通话者${seg.speaker + 1}`;
      return `${i + 1}\n${ts(seg.start)} --> ${ts(seg.end)}\n${label}：${seg.text}\n`;
    })
    .join("\n");
}

function download(filename, content, mime) {
  const blob = new Blob([content], { type: mime });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

els.copyBtn.addEventListener("click", async () => {
  if (!state.result) return;
  try {
    await navigator.clipboard.writeText(buildTxt());
    els.copyBtn.textContent = "已复制";
    setTimeout(() => (els.copyBtn.textContent = "复制全文"), 1500);
  } catch (err) {
    alert("复制失败，请手动选择文本复制");
  }
});
els.downloadTxt.addEventListener("click", () => {
  if (state.result) download("转写结果.txt", buildTxt(), "text/plain;charset=utf-8");
});
els.downloadSrt.addEventListener("click", () => {
  if (state.result) download("转写结果.srt", buildSrt(), "text/plain;charset=utf-8");
});

els.howtoBtn.addEventListener("click", () => els.howtoDialog.showModal());
els.closeDialog.addEventListener("click", () => els.howtoDialog.close());

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("sw.js").catch(() => {});
  });
}

