const state = {
  activeTab: "live",
  recordings: [],
  selectedRecordingId: null,
  selectedRecording: null,
  recViewMode: "cards",
  speakers: [],
  liveViewMode: "cards",
  liveAudioSource: "mic",
  liveRecordingId: null,
  liveSegments: [],
  liveSrtBlocks: [],
  reportDate: new Date().toISOString().slice(0, 10),
  reportData: null,
  reportViewMode: "structured",
  todoFilter: "mine",
  identifyTarget: null,
};

function $(id) { return document.getElementById(id); }

function toast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(el._timer);
  el._timer = setTimeout(() => el.classList.add("hidden"), 3000);
}

function escapeHtml(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function nowTimestampTitle() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

function fmtSec(sec) {
  const s = Math.max(0, Math.floor(sec || 0));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  return h > 0
    ? `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`
    : `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
}

function fmtSrtTime(sec) {
  const msTotal = Math.max(0, Math.round((sec || 0) * 1000));
  const ms = msTotal % 1000;
  const sTotal = Math.floor(msTotal / 1000);
  const s = sTotal % 60;
  const mTotal = Math.floor(sTotal / 60);
  const m = mTotal % 60;
  const h = Math.floor(mTotal / 60);
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")},${String(ms).padStart(3, "0")}`;
}

async function api(url, opts = {}) {
  const resp = await fetch(url, opts);
  if (!resp.ok) {
    let detail = resp.statusText;
    try { const j = await resp.json(); detail = j.detail || JSON.stringify(j); } catch {}
    throw new Error(detail);
  }
  const ct = resp.headers.get("content-type") || "";
  return ct.includes("application/json") ? resp.json() : resp.text();
}

function downloadText(filename, text) {
  const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  URL.revokeObjectURL(a.href);
}

function renderSpeakerTag(id, name, color, isSelf, recId) {
  const selfHtml = isSelf ? `<span class="self-badge">本人</span>` : "";
  return `
    <span class="speaker-tag" onclick="openIdentifyModal('${id}', '${escapeHtml(name)}', '${recId || ""}', ${isSelf ? "true" : "false"})">
      <span class="speaker-dot" style="background:${color || "#2563eb"}"></span>
      <span>${escapeHtml(name)}</span>
      ${selfHtml}
    </span>
  `;
}

// ---------- Navigation ----------
function switchTab(tab) {
  state.activeTab = tab;
  document.querySelectorAll(".nav-tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tab}`));
  if (tab === "recordings") loadRecordings();
  if (tab === "speakers") loadSpeakers();
  if (tab === "report") loadReport();
}
document.querySelectorAll(".nav-tab").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));

async function checkHealth() {
  try {
    const h = await api("/api/health");
    const shortAsr = (h.asr_model || "").split("/").pop();
    $("healthText").textContent = `${shortAsr} · ${h.asr_device}`;
  } catch {
    $("healthText").textContent = "服务离线";
  }
}

async function refreshEnrolledBadge() {
  try {
    const data = await api("/api/speakers?enrolled_only=true");
    $("liveEnrolledInfo").textContent = `已建档声纹 ${data.speakers.length} 人`;
  } catch {}
}

// ---------- Live Recording ----------
let liveWs = null, audioCtx = null, mediaStream = null, systemStream = null, processorNode = null;
let liveStartTs = 0, liveTimerHandle = null;

document.querySelectorAll("[data-audio-source]").forEach((btn) => {
  btn.addEventListener("click", () => {
    state.liveAudioSource = btn.dataset.audioSource;
    document.querySelectorAll("[data-audio-source]").forEach((b) => b.classList.toggle("active", b === btn));
    $("liveStatusText").textContent =
      state.liveAudioSource === "meeting"
        ? "会议模式：开始后请在弹窗中选择屏幕/标签页并勾选「共享系统音频」，将同时采集麦克风与会议声音"
        : "点击开始录音，自动按时间戳保存并实时输出字幕";
  });
});

function downsampleTo16kInt16(float32Buffer, inputRate) {
  const targetRate = 16000;
  if (inputRate === targetRate) {
    const out = new Int16Array(float32Buffer.length);
    for (let i = 0; i < float32Buffer.length; i++) {
      const s = Math.max(-1, Math.min(1, float32Buffer[i]));
      out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
    }
    return out;
  }
  const ratio = inputRate / targetRate;
  const newLen = Math.round(float32Buffer.length / ratio);
  const out = new Int16Array(newLen);
  let offRes = 0, offBuf = 0;
  while (offRes < out.length) {
    const nextBuf = Math.round((offRes + 1) * ratio);
    let acc = 0, cnt = 0;
    for (let i = offBuf; i < nextBuf && i < float32Buffer.length; i++) { acc += float32Buffer[i]; cnt++; }
    const s = Math.max(-1, Math.min(1, cnt ? acc / cnt : 0));
    out[offRes++] = s < 0 ? s * 0x8000 : s * 0x7fff;
    offBuf = nextBuf;
  }
  return out;
}

function drawWaveform(samples) {
  const canvas = $("waveCanvas");
  const ctx = canvas.getContext("2d");
  const w = canvas.width, h = canvas.height;
  ctx.clearRect(0, 0, w, h);
  ctx.strokeStyle = "#2563eb";
  ctx.lineWidth = 1.6;
  ctx.beginPath();
  const step = Math.max(1, Math.floor(samples.length / w));
  for (let x = 0; x < w; x++) {
    const v = samples[x * step] || 0;
    const y = (0.5 - v * 0.45) * h;
    if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  }
  ctx.stroke();
}

function renderLiveSubtitles() {
  const cardsEl = $("liveCardsView");
  const srtEl = $("liveSrtView");
  if (!state.liveSegments.length) {
    cardsEl.innerHTML = `<div class="empty-box">正在监听麦克风输入...</div>`;
    srtEl.textContent = "";
    return;
  }
  cardsEl.innerHTML = state.liveSegments.map((seg) => `
    <div class="seg-row">
      <div class="seg-head">
        <div class="row gap-8">
          ${renderSpeakerTag(seg.speaker_id, seg.speaker_name, seg.speaker_color, seg.speaker_is_self, state.liveRecordingId)}
          <span class="text-sub">${seg.speaker_is_enrolled ? "已匹配声纹" : "待标识"}</span>
        </div>
        <span class="seg-time">#${seg.seq_index}  ${fmtSrtTime(seg.start_sec)} --> ${fmtSrtTime(seg.end_sec)}</span>
      </div>
      <div class="seg-text">${escapeHtml(seg.text)}</div>
    </div>
  `).join("");
  cardsEl.scrollTop = cardsEl.scrollHeight;
  srtEl.textContent = state.liveSrtBlocks.join("\n");
  srtEl.scrollTop = srtEl.scrollHeight;
}

async function startLiveRecording() {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    return toast("当前环境不支持麦克风录音，请使用 HTTPS 或 localhost 访问");
  }
  try {
    mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch (err) {
    return toast("麦克风授权失败：" + err.message);
  }

  if (state.liveAudioSource === "meeting") {
    if (!navigator.mediaDevices.getDisplayMedia) {
      cleanupLiveAudio();
      return toast("当前浏览器不支持捕获系统音频，请使用最新版 Chrome 或 Edge");
    }
    try {
      systemStream = await navigator.mediaDevices.getDisplayMedia({
        video: true,
        audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
      });
      // Immediately stop unused video tracks to save CPU
      systemStream.getVideoTracks().forEach((t) => t.stop());
      if (!systemStream.getAudioTracks().length) {
        toast("未勾选「共享系统音频」，本次仅使用麦克风录制");
      }
    } catch (err) {
      cleanupLiveAudio();
      return toast("已取消系统音频授权：" + err.message);
    }
  }

  const autoTitle = nowTimestampTitle();
  state.liveSegments = [];
  state.liveSrtBlocks = [];
  state.liveRecordingId = null;
  renderLiveSubtitles();

  const proto = location.protocol === "https:" ? "wss" : "ws";
  liveWs = new WebSocket(`${proto}://${location.host}/ws/realtime`);
  liveWs.binaryType = "arraybuffer";

  liveWs.onopen = () => {
    liveWs.send(JSON.stringify({
      type: "start",
      title: autoTitle,
      recorded_date: new Date().toISOString().slice(0, 10),
    }));

    audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    const mixNode = audioCtx.createGain();
    const micSource = audioCtx.createMediaStreamSource(mediaStream);
    micSource.connect(mixNode);

    if (systemStream && systemStream.getAudioTracks().length > 0) {
      const sysOnlyStream = new MediaStream(systemStream.getAudioTracks());
      const sysSource = audioCtx.createMediaStreamSource(sysOnlyStream);
      const sysGain = audioCtx.createGain();
      sysGain.gain.value = 1.0;
      sysSource.connect(sysGain);
      sysGain.connect(mixNode);
    }

    processorNode = audioCtx.createScriptProcessor(4096, 1, 1);
    processorNode.onaudioprocess = (ev) => {
      const input = ev.inputBuffer.getChannelData(0);
      drawWaveform(input);
      if (liveWs && liveWs.readyState === WebSocket.OPEN) {
        liveWs.send(downsampleTo16kInt16(input, audioCtx.sampleRate).buffer);
      }
    };
    mixNode.connect(processorNode);
    processorNode.connect(audioCtx.destination);

    liveStartTs = Date.now();
    liveTimerHandle = setInterval(() => {
      $("liveTimer").textContent = fmtSec((Date.now() - liveStartTs) / 1000);
    }, 500);

    $("startLiveBtn").classList.add("hidden");
    $("stopLiveBtn").classList.remove("hidden");
    $("openLiveRecBtn").classList.add("hidden");
    $("downloadLiveSrtBtn").disabled = true;
    $("liveSessionTag").textContent = autoTitle;
    $("liveSessionTag").classList.remove("hidden");
    $("liveStatusText").textContent = "正在录制并实时转写";
  };

  liveWs.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.type === "started") {
      state.liveRecordingId = msg.recording_id;
      $("liveEnrolledInfo").textContent = `已建档声纹 ${msg.enrolled_count} 人`;
    } else if (msg.type === "segment") {
      state.liveSegments.push(msg.segment);
      state.liveSrtBlocks.push(msg.segment.srt_block);
      renderLiveSubtitles();
      $("downloadLiveSrtBtn").disabled = false;
    } else if (msg.type === "finalized") {
      state.liveRecordingId = msg.recording.id;
      $("liveStatusText").textContent = `已保存记录「${msg.recording.title}」，共 ${msg.recording.segments.length} 条字幕`;
      $("openLiveRecBtn").classList.remove("hidden");
      $("downloadLiveSrtBtn").disabled = false;
      toast("录音已保存");
    } else if (msg.type === "error") {
      toast("转写异常：" + msg.message);
    }
  };
  liveWs.onclose = () => cleanupLiveAudio();
}

function cleanupLiveAudio() {
  clearInterval(liveTimerHandle);
  if (processorNode) { try { processorNode.disconnect(); } catch {} processorNode = null; }
  if (audioCtx) { try { audioCtx.close(); } catch {} audioCtx = null; }
  if (mediaStream) { mediaStream.getTracks().forEach((t) => t.stop()); mediaStream = null; }
  if (systemStream) { systemStream.getTracks().forEach((t) => t.stop()); systemStream = null; }
  $("startLiveBtn").classList.remove("hidden");
  $("stopLiveBtn").classList.add("hidden");
}

function stopLiveRecording() {
  if (liveWs && liveWs.readyState === WebSocket.OPEN) {
    $("liveStatusText").textContent = "正在保存录音...";
    liveWs.send(JSON.stringify({ type: "stop" }));
  }
  cleanupLiveAudio();
}

$("startLiveBtn").addEventListener("click", startLiveRecording);
$("stopLiveBtn").addEventListener("click", stopLiveRecording);

document.querySelectorAll("[data-live-view]").forEach((btn) => {
  btn.addEventListener("click", () => {
    state.liveViewMode = btn.dataset.liveView;
    document.querySelectorAll("[data-live-view]").forEach((b) => b.classList.toggle("active", b === btn));
    $("liveCardsView").classList.toggle("hidden", state.liveViewMode !== "cards");
    $("liveSrtView").classList.toggle("hidden", state.liveViewMode !== "srt");
  });
});

$("copyLiveSrtBtn").addEventListener("click", () => {
  const txt = state.liveSrtBlocks.join("\n");
  if (!txt) return toast("暂无可复制的字幕");
  navigator.clipboard.writeText(txt);
  toast("已复制 SRT 字幕");
});

$("downloadLiveSrtBtn").addEventListener("click", () => {
  if (state.liveRecordingId) window.open(`/api/recordings/${state.liveRecordingId}/srt`, "_blank");
  else if (state.liveSrtBlocks.length) downloadText("live.srt", state.liveSrtBlocks.join("\n"));
});

$("openLiveRecBtn").addEventListener("click", async () => {
  if (!state.liveRecordingId) return;
  switchTab("recordings");
  await selectRecording(state.liveRecordingId);
});

// ---------- Recordings ----------
$("pickFileBtn").addEventListener("click", (e) => { e.stopPropagation(); $("uploadFileInput").click(); });
$("uploadDropZone").addEventListener("click", () => $("uploadFileInput").click());
$("uploadFileInput").addEventListener("change", (e) => {
  if (e.target.files?.[0]) uploadAudioFile(e.target.files[0]);
  e.target.value = "";
});

const dropZone = $("uploadDropZone");
dropZone.addEventListener("dragover", (e) => { e.preventDefault(); dropZone.classList.add("drag-over"); });
dropZone.addEventListener("dragleave", () => dropZone.classList.remove("drag-over"));
dropZone.addEventListener("drop", (e) => {
  e.preventDefault();
  dropZone.classList.remove("drag-over");
  if (e.dataTransfer.files?.[0]) uploadAudioFile(e.dataTransfer.files[0]);
});

async function uploadAudioFile(file) {
  const st = $("uploadStatus");
  st.classList.remove("hidden");
  st.textContent = `正在处理音频「${file.name}」，请稍候...`;
  const fd = new FormData();
  fd.append("file", file);
  fd.append("title", `${nowTimestampTitle()} ${file.name.replace(/\.[^.]+$/, "")}`);
  fd.append("recorded_date", new Date().toISOString().slice(0, 10));
  try {
    const rec = await api("/api/recordings/upload", { method: "POST", body: fd });
    st.textContent = `转写完成：共 ${rec.segments.length} 条字幕，识别 ${rec.speakers.length} 位说话人`;
    await loadRecordings();
    await selectRecording(rec.id);
    toast("转写完成");
  } catch (err) {
    st.textContent = `处理失败：${err.message}`;
  }
}

async function loadRecordings() {
  const data = await api("/api/recordings");
  state.recordings = data.recordings || [];
  $("recordingCount").textContent = `${state.recordings.length} 条`;
  const el = $("recordingList");
  if (!state.recordings.length) {
    el.innerHTML = `<div class="empty-box">暂无录音记录</div>`;
    return;
  }
  el.innerHTML = state.recordings.map((r) => `
    <div class="rec-row ${r.id === state.selectedRecordingId ? "active" : ""}" onclick="selectRecording('${r.id}')">
      <div class="rec-row-title">${escapeHtml(r.title)}</div>
      <div class="rec-row-meta">
        <span>${r.recorded_date} · ${fmtSec(r.duration_sec)}</span>
        <span>${r.speaker_count || 0} 人 / ${r.segment_count || 0} 句</span>
      </div>
    </div>
  `).join("");
  if (!state.selectedRecordingId && state.recordings.length) selectRecording(state.recordings[0].id);
}

async function selectRecording(recId) {
  state.selectedRecordingId = recId;
  const rec = await api(`/api/recordings/${recId}`);
  state.selectedRecording = rec;
  renderRecordingDetail(rec);
  document.querySelectorAll(".rec-row").forEach((c, i) => {
    c.classList.toggle("active", state.recordings[i]?.id === recId);
  });
}

function renderRecordingDetail(rec) {
  const pane = $("recordingDetailPane");
  const spkHtml = (rec.speakers || []).map((sp) => `
    <div class="speaker-pill-item">
      ${renderSpeakerTag(sp.id, sp.name, sp.color, sp.is_self, rec.id)}
      <span class="text-sub">${sp.segment_count}句</span>
      ${sp.sample_audio_path ? `<button class="btn btn-outline btn-sm" onclick="playSnippet('/api/speakers/${sp.id}/sample')">试听</button>` : ""}
    </div>
  `).join("");

  const segsHtml = (rec.segments || []).map((seg, idx) => `
    <div class="seg-row" data-seg-idx="${idx}" data-start="${seg.start_sec}" data-end="${seg.end_sec}">
      <div class="seg-head">
        <div class="row gap-8">
          ${renderSpeakerTag(seg.speaker_id, seg.speaker_name, seg.speaker_color, seg.speaker_is_self, rec.id)}
          ${seg.confidence > 0 ? `<span class="text-sub">${(seg.confidence * 100).toFixed(0)}%</span>` : ""}
        </div>
        <span class="seg-time" onclick="seekAudio(${seg.start_sec})">#${seg.seq_index}  ${fmtSrtTime(seg.start_sec)} --> ${fmtSrtTime(seg.end_sec)}</span>
      </div>
      <div class="seg-text">${escapeHtml(seg.text)}</div>
    </div>
  `).join("");

  pane.innerHTML = `
    <div class="surface-header">
      <div>
        <h2 class="surface-title">${escapeHtml(rec.title)}</h2>
        <div class="text-sub">${rec.recorded_date} · 时长 ${fmtSec(rec.duration_sec)} · 点击说话人标签可命名或合并</div>
      </div>
      <div class="row gap-8 wrap">
        <button class="btn btn-outline btn-sm" onclick="copyRecSrt()">复制 SRT</button>
        <a class="btn btn-outline btn-sm" href="/api/recordings/${rec.id}/srt" target="_blank">导出 .srt</a>
        <button class="btn btn-outline btn-sm" onclick="goReportForDate('${rec.recorded_date}')">查看日报</button>
        <button class="btn btn-danger-outline btn-sm" onclick="deleteRec('${rec.id}')">删除</button>
      </div>
    </div>

    <audio id="recAudioPlayer" controls class="w-full" src="/api/recordings/${rec.id}/audio"></audio>
    <div class="speaker-bar">${spkHtml}</div>

    <div class="row gap-8 mb-12">
      <div class="segmented">
        <button class="seg-item ${state.recViewMode === "cards" ? "active" : ""}" onclick="setRecView('cards')">时间轴</button>
        <button class="seg-item ${state.recViewMode === "srt" ? "active" : ""}" onclick="setRecView('srt')">SRT 格式</button>
      </div>
    </div>

    <div id="recCardsView" class="transcript-list ${state.recViewMode !== "cards" ? "hidden" : ""}">${segsHtml || '<div class="empty-box">暂无字幕</div>'}</div>
    <pre id="recSrtView" class="srt-code ${state.recViewMode !== "srt" ? "hidden" : ""}">${escapeHtml(rec.srt || "")}</pre>
  `;

  const player = $("recAudioPlayer");
  if (player) {
    player.addEventListener("timeupdate", () => {
      const t = player.currentTime;
      document.querySelectorAll("#recCardsView .seg-row").forEach((row) => {
        const s = parseFloat(row.dataset.start), e = parseFloat(row.dataset.end);
        row.classList.toggle("playing", t >= s && t <= e + 0.15);
      });
    });
  }
}

window.setRecView = (m) => { state.recViewMode = m; if (state.selectedRecording) renderRecordingDetail(state.selectedRecording); };
window.seekAudio = (sec) => { const p = $("recAudioPlayer"); if (p) { p.currentTime = Math.max(0, sec); p.play(); } };
window.copyRecSrt = () => { if (state.selectedRecording) { navigator.clipboard.writeText(state.selectedRecording.srt || ""); toast("已复制 SRT 字幕"); } };
window.goReportForDate = (d) => { state.reportDate = d; $("reportDateInput").value = d; switchTab("report"); };
window.deleteRec = async (id) => {
  if (!confirm("确定删除该条录音记录？")) return;
  await api(`/api/recordings/${id}`, { method: "DELETE" });
  state.selectedRecordingId = null;
  state.selectedRecording = null;
  $("recordingDetailPane").innerHTML = `<div class="empty-box">已删除</div>`;
  await loadRecordings();
  toast("录音已删除");
};
let snippetAudio = null;
window.playSnippet = (url) => { if (snippetAudio) snippetAudio.pause(); snippetAudio = new Audio(url); snippetAudio.play().catch(() => toast("暂无音频样本")); };
$("refreshRecordingsBtn").addEventListener("click", (e) => { e.stopPropagation(); loadRecordings(); });

// ---------- Speakers ----------
$("toggleEnrollBtn").addEventListener("click", () => $("enrollDrawer").classList.toggle("hidden"));

async function loadSpeakers() {
  const data = await api("/api/speakers");
  state.speakers = data.speakers || [];
  const enrolled = state.speakers.filter((s) => s.is_enrolled);
  const temp = state.speakers.filter((s) => !s.is_enrolled);
  $("liveEnrolledInfo").textContent = `已建档声纹 ${enrolled.length} 人`;
  $("enrolledNamesList").innerHTML = enrolled.map((s) => `<option value="${escapeHtml(s.name)}"></option>`).join("");

  $("enrolledSpeakersGrid").innerHTML = enrolled.length ? enrolled.map((sp) => `
    <div class="speaker-box">
      <div class="row" style="justify-content:space-between">
        ${renderSpeakerTag(sp.id, sp.name, sp.color, sp.is_self, "")}
        <span class="text-sub">${sp.sample_count} 样本 · ${sp.prototype_count || 1} 原型</span>
      </div>
      <div class="text-sub">
        自适应阈值：${sp.match_threshold != null ? Number(sp.match_threshold).toFixed(2) : "默认"} · 纠偏学习 ${sp.feedback_count || 0} 次
      </div>
      ${sp.sample_audio_path ? `<audio controls class="w-full" style="height:32px" src="/api/speakers/${sp.id}/sample"></audio>` : ""}
      <div class="row gap-8 wrap">
        <button class="btn btn-outline btn-sm" onclick="openIdentifyModal('${sp.id}', '${escapeHtml(sp.name)}', '', ${sp.is_self ? "true" : "false"})">编辑</button>
        ${!sp.is_self ? `<button class="btn btn-outline btn-sm" onclick="setAsSelf('${sp.id}', '${escapeHtml(sp.name)}')">设为本人</button>` : ""}
        ${sp.match_threshold != null || (sp.feedback_count || 0) > 0 ? `<button class="btn btn-outline btn-sm" onclick="resetAdaptation('${sp.id}', '${escapeHtml(sp.name)}')">重置学习</button>` : ""}
        <button class="btn btn-outline btn-sm" onclick="removeSpeaker('${sp.id}')">删除</button>
      </div>
    </div>
  `).join("") : `<div class="empty-box">暂无已标识说话人</div>`;

  $("tempSpeakersGrid").innerHTML = temp.length ? temp.map((sp) => `
    <div class="speaker-box">
      <div class="row" style="justify-content:space-between">
        ${renderSpeakerTag(sp.id, sp.name, sp.color, false, "")}
        <span class="text-sub">${sp.sample_count} 份样本</span>
      </div>
      ${sp.sample_audio_path ? `<audio controls class="w-full" style="height:32px" src="/api/speakers/${sp.id}/sample"></audio>` : ""}
      <div class="quick-input-row">
        <input id="qname-${sp.id}" type="text" class="input" list="enrolledNamesList" placeholder="输入姓名（同名自动合并）"
          onkeydown="if(event.key==='Enter') quickIdentify('${sp.id}')" />
        <button class="btn btn-primary btn-sm" onclick="quickIdentify('${sp.id}')">确认</button>
        <button class="btn btn-outline btn-sm" onclick="removeSpeaker('${sp.id}')">删除</button>
      </div>
    </div>
  `).join("") : `<div class="empty-box">全部说话人均已完成标识</div>`;
}

window.quickIdentify = async (id) => {
  const name = $(`qname-${id}`)?.value.trim();
  if (!name) return toast("请输入姓名");
  const res = await api(`/api/speakers/${id}/identify`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  });
  const p = res.propagation || {};
  toast(`已保存为「${name}」${p.auto_merged_speakers ? `，同步归并 ${p.auto_merged_speakers} 条历史声纹` : ""}`);
  await loadSpeakers();
};

window.setAsSelf = async (id, name) => {
  await api(`/api/speakers/${id}/identify`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, is_self: true }),
  });
  await loadSpeakers();
  toast(`已将「${name}」设为本人`);
};

window.resetAdaptation = async (id, name) => {
  await api(`/api/speakers/${id}/reset-adaptation`, { method: "POST" });
  await loadSpeakers();
  toast(`已重置「${name}」的自适应阈值与原型`);
};

window.removeSpeaker = async (id) => {
  if (!confirm("确定删除该声纹记录？")) return;
  await api(`/api/speakers/${id}`, { method: "DELETE" });
  await loadSpeakers();
  toast("已删除");
};

$("enrollSubmitBtn").addEventListener("click", async () => {
  const name = $("enrollNameInput").value.trim();
  const file = $("enrollFileInput").files[0];
  if (!name || !file) return toast("请填写姓名并选择音频样本");
  const fd = new FormData();
  fd.append("name", name);
  fd.append("is_self", $("enrollIsSelfInput").checked ? "true" : "false");
  fd.append("file", file);
  try {
    await api("/api/speakers/enroll", { method: "POST", body: fd });
    $("enrollNameInput").value = "";
    $("enrollFileInput").value = "";
    $("enrollDrawer").classList.add("hidden");
    await loadSpeakers();
    toast(`已完成「${name}」声纹建档`);
  } catch (err) { toast("建档失败：" + err.message); }
});

$("globalRelinkBtn").addEventListener("click", async () => {
  const btn = $("globalRelinkBtn");
  btn.disabled = true;
  btn.textContent = "归并处理中...";
  try {
    const res = await api("/api/speakers/global-relink", { method: "POST" });
    await loadSpeakers();
    toast(`归并完成：同名合并 ${res.merged_same_name || 0}、匹配建档 ${res.matched_to_enrolled}、跨录音聚类 ${res.merged_unknown_clusters}`);
  } catch (err) {
    toast("归并失败：" + err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "全局聚类与归并";
  }
});
$("refreshSpeakersBtn").addEventListener("click", loadSpeakers);

window.openIdentifyModal = async (speakerId, currentName, recordingId, isSelf) => {
  state.identifyTarget = { speakerId, recordingId };
  $("identifyCurrentName").textContent = currentName;
  $("identifyNewName").value = currentName.startsWith("说话人 ") ? "" : currentName;
  $("identifyIsSelf").checked = !!isSelf;
  const preview = $("identifyAudioPreview");
  preview.src = `/api/speakers/${speakerId}/sample`;
  preview.classList.remove("hidden");
  preview.onerror = () => preview.classList.add("hidden");

  const data = await api("/api/speakers?enrolled_only=true");
  const enr = data.speakers || [];
  $("enrolledNamesList").innerHTML = enr.map((s) => `<option value="${escapeHtml(s.name)}"></option>`).join("");
  $("identifyMergeSelect").innerHTML = `<option value="">不合并，按上方姓名保存</option>` +
    enr.filter((s) => s.id !== speakerId).map((s) => `<option value="${s.id}">${escapeHtml(s.name)}${s.is_self ? "（本人）" : ""}</option>`).join("");
  $("identifyModal").classList.remove("hidden");
};

$("confirmIdentifyBtn").addEventListener("click", async () => {
  if (!state.identifyTarget) return;
  const { speakerId, recordingId } = state.identifyTarget;
  const mergeId = $("identifyMergeSelect").value || null;
  const name = $("identifyNewName").value.trim();
  const isSelf = $("identifyIsSelf").checked;
  if (!mergeId && !name) return toast("请输入姓名或选择合并对象");
  try {
    const res = await api(`/api/speakers/${speakerId}/identify`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, is_self: isSelf, merge_into_speaker_id: mergeId, recording_id: recordingId || null }),
    });
    $("identifyModal").classList.add("hidden");
    const p = res.propagation || {};
    toast(`已更新声纹${p.auto_merged_speakers || p.auto_updated_segments ? `，同步关联 ${p.auto_merged_speakers || 0} 人 / ${p.auto_updated_segments || 0} 条字幕` : ""}`);
    refreshEnrolledBadge();
    if (liveWs && liveWs.readyState === WebSocket.OPEN) liveWs.send(JSON.stringify({ type: "refresh_speakers" }));
    if (state.activeTab === "recordings" && state.selectedRecordingId) { await selectRecording(state.selectedRecordingId); await loadRecordings(); }
    else if (state.activeTab === "speakers") await loadSpeakers();
  } catch (err) { toast("保存失败：" + err.message); }
});

// ---------- Daily Report & To-Do ----------
$("reportDateInput").value = state.reportDate;
function shiftReportDate(days) {
  const d = new Date(state.reportDate + "T00:00:00");
  d.setDate(d.getDate() + days);
  state.reportDate = d.toISOString().slice(0, 10);
  $("reportDateInput").value = state.reportDate;
  loadReport();
}
$("prevDayBtn").addEventListener("click", () => shiftReportDate(-1));
$("nextDayBtn").addEventListener("click", () => shiftReportDate(1));
$("todayBtn").addEventListener("click", () => { state.reportDate = new Date().toISOString().slice(0, 10); $("reportDateInput").value = state.reportDate; loadReport(); });
$("reportDateInput").addEventListener("change", (e) => { state.reportDate = e.target.value; loadReport(); });

async function loadReport() {
  const data = await api(`/api/reports/${state.reportDate}`);
  state.reportData = data;
  renderReport(data);
}

$("generateReportBtn").addEventListener("click", async () => {
  const btn = $("generateReportBtn");
  btn.disabled = true;
  btn.textContent = "生成中...";
  try {
    const data = await api(`/api/reports/${state.reportDate}/generate`, { method: "POST" });
    state.reportData = data;
    renderReport(data);
    toast("日报与待办已更新");
  } catch (err) { toast("生成失败：" + err.message); }
  finally { btn.disabled = false; btn.textContent = "生成日报与待办"; }
});

function renderReport(data) {
  const rep = data.report;
  const badge = $("reportModeBadge");
  if (rep) {
    badge.classList.remove("hidden");
    badge.textContent = rep.generator_mode === "local" ? "本地规则提取" : rep.generator_mode.replace(/^llm:/, "");
    $("reportMarkdownEditor").value = rep.markdown || "";
    const doneHtml = (rep.completed_work || []).length
      ? `<ul class="rep-list">${rep.completed_work.map((x) => `<li>${escapeHtml(x.content)}${x.source ? ` <span class="text-sub">（${escapeHtml(x.source)}）</span>` : ""}</li>`).join("")}</ul>`
      : `<div class="text-sub">暂无记录</div>`;
    const discHtml = (rep.key_discussions || []).length
      ? `<ul class="rep-list">${rep.key_discussions.map((x) => `<li><strong>${escapeHtml(x.topic)}</strong>${x.speakers ? ` <span class="text-sub">（${escapeHtml(x.speakers)}）</span>` : ""}：${escapeHtml(x.content)}</li>`).join("")}</ul>`
      : `<div class="text-sub">暂无记录</div>`;
    $("reportStructuredView").innerHTML = `
      <div class="rep-section"><h3>今日概述</h3><div>${escapeHtml(rep.summary)}</div></div>
      <div class="rep-section"><h3>已完成工作</h3>${doneHtml}</div>
      <div class="rep-section"><h3>讨论与决策要点</h3>${discHtml}</div>
    `;
  } else {
    badge.classList.add("hidden");
    $("reportMarkdownEditor").value = "";
    $("reportStructuredView").innerHTML = `<div class="empty-box">${state.reportDate} 共有 ${(data.recordings || []).length} 段录音，点击右上角「生成日报与待办」</div>`;
  }
  renderTodos(data.todos || []);
}

function renderTodos(todos) {
  const list = state.todoFilter === "mine" ? todos.filter((t) => t.is_mine) : todos;
  const el = $("todoList");
  if (!list.length) { el.innerHTML = `<div class="empty-box">暂无待办事项</div>`; return; }
  const pri = { high: "高优先", medium: "中优先", low: "低优先" };
  el.innerHTML = list.map((t) => `
    <div class="todo-card ${t.status === "done" ? "done" : ""}">
      <input type="checkbox" ${t.status === "done" ? "checked" : ""} onchange="toggleTodo('${t.id}', this.checked)" />
      <div class="flex-1">
        <div class="todo-text">${escapeHtml(t.title)}</div>
        <div class="todo-sub">
          <span class="pri-${t.priority}">${pri[t.priority] || "中优先"}</span>
          <span>负责人：${escapeHtml(t.assignee)}${t.is_mine ? "（本人）" : ""}</span>
          ${t.due_hint ? `<span>截止：${escapeHtml(t.due_hint)}</span>` : ""}
        </div>
        ${t.source_quote ? `<div class="text-sub mt-8">${escapeHtml(t.source_quote)}</div>` : ""}
      </div>
      <button class="btn-icon" onclick="deleteTodoItem('${t.id}')" aria-label="删除">&times;</button>
    </div>
  `).join("");
}

document.querySelectorAll("[data-todo-filter]").forEach((b) => {
  b.addEventListener("click", () => {
    state.todoFilter = b.dataset.todoFilter;
    document.querySelectorAll("[data-todo-filter]").forEach((x) => x.classList.toggle("active", x === b));
    if (state.reportData) renderTodos(state.reportData.todos || []);
  });
});

window.toggleTodo = async (id, checked) => {
  await api(`/api/todos/${id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ status: checked ? "done" : "pending" }) });
  await loadReport();
};
window.deleteTodoItem = async (id) => { await api(`/api/todos/${id}`, { method: "DELETE" }); await loadReport(); };

async function submitNewTodo() {
  const title = $("newTodoTitle").value.trim();
  if (!title) return;
  await api("/api/todos", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ report_date: state.reportDate, title, priority: $("newTodoPriority").value, due_hint: $("newTodoDue").value.trim(), assignee: "我", is_mine: true }),
  });
  $("newTodoTitle").value = "";
  $("newTodoDue").value = "";
  await loadReport();
}
$("addTodoBtn").addEventListener("click", submitNewTodo);
$("newTodoTitle").addEventListener("keydown", (e) => { if (e.key === "Enter") submitNewTodo(); });

document.querySelectorAll("[data-report-view]").forEach((btn) => {
  btn.addEventListener("click", () => {
    state.reportViewMode = btn.dataset.reportView;
    document.querySelectorAll("[data-report-view]").forEach((b) => b.classList.toggle("active", b === btn));
    $("reportStructuredView").classList.toggle("hidden", state.reportViewMode !== "structured");
    $("reportMarkdownView").classList.toggle("hidden", state.reportViewMode !== "markdown");
  });
});

$("saveReportMdBtn").addEventListener("click", async () => {
  await api(`/api/reports/${state.reportDate}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ markdown: $("reportMarkdownEditor").value }) });
  toast("日报已保存");
});
$("copyReportBtn").addEventListener("click", () => { const md = $("reportMarkdownEditor").value; if (md) { navigator.clipboard.writeText(md); toast("已复制 Markdown"); } });
$("downloadReportBtn").addEventListener("click", () => { const md = $("reportMarkdownEditor").value; if (md) downloadText(`工作日报_${state.reportDate}.md`, md); });

// ---------- Settings ----------
$("openSettingsBtn").addEventListener("click", async () => {
  const s = await api("/api/settings");
  $("setEnableEnhance").checked = s.enable_audio_enhancement !== false;
  $("setMatchThreshold").value = s.speaker_match_threshold;
  $("setClusterThreshold").value = s.cluster_distance_threshold;
  $("setLanguage").value = s.whisper_language || "";
  $("setLlmBaseUrl").value = s.llm_base_url || "";
  $("setLlmApiKey").value = s.llm_api_key_set ? "__UNCHANGED__" : "";
  $("setLlmModel").value = s.llm_model || "Qwen4-35B-A3B-FP8";
  $("settingsModal").classList.remove("hidden");
});

$("saveSettingsBtn").addEventListener("click", async () => {
  await api("/api/settings", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      enable_audio_enhancement: $("setEnableEnhance").checked,
      speaker_match_threshold: parseFloat($("setMatchThreshold").value),
      cluster_distance_threshold: parseFloat($("setClusterThreshold").value),
      whisper_language: $("setLanguage").value,
      llm_base_url: $("setLlmBaseUrl").value,
      llm_api_key: $("setLlmApiKey").value,
      llm_model: $("setLlmModel").value,
    }),
  });
  $("settingsModal").classList.add("hidden");
  toast("设置已保存");
});

document.querySelectorAll("[data-close-modal]").forEach((b) => b.addEventListener("click", () => $(b.dataset.closeModal).classList.add("hidden")));

checkHealth();
refreshEnrolledBadge();
