const els = {
  netBadge: document.getElementById("netBadge"),
  aiBadge: document.getElementById("aiBadge"),
  modelSelect: document.getElementById("modelSelect"),
  voiceToggle: document.getElementById("voiceToggle"),
  cpuVal: document.getElementById("cpuVal"),
  cpuBar: document.getElementById("cpuBar"),
  ramVal: document.getElementById("ramVal"),
  ramBar: document.getElementById("ramBar"),
  gpuName: document.getElementById("gpuName"),
  gpuVram: document.getElementById("gpuVram"),
  gpuTemp: document.getElementById("gpuTemp"),
  gpuBar: document.getElementById("gpuBar"),
  batVal: document.getElementById("batVal"),
  reactorCore: document.getElementById("reactorCore"),
  reactorStatus: document.getElementById("reactorStatus"),
  chatFeed: document.getElementById("chatFeed"),
  progressWrap: document.getElementById("progressWrap"),
  progressText: document.getElementById("progressText"),
  promptInput: document.getElementById("promptInput"),
  sendBtn: document.getElementById("sendBtn"),
  stopBtn: document.getElementById("stopBtn"),
  ragStats: document.getElementById("ragStats"),
  indexBtn: document.getElementById("indexBtn"),
  indexMsg: document.getElementById("indexMsg"),
  teachForm: document.getElementById("teachForm"),
  teachQ: document.getElementById("teachQ"),
  teachA: document.getElementById("teachA"),
  qaList: document.getElementById("qaList"),
};

let isRunning = false;

function api() {
  return window.pywebview && window.pywebview.api;
}

function appendMsg(role, text) {
  const div = document.createElement("div");
  div.className = `msg ${role}`;
  div.textContent = text;
  els.chatFeed.appendChild(div);
  els.chatFeed.scrollTop = els.chatFeed.scrollHeight;
}

async function refreshTelemetry() {
  if (!api()) return;
  const data = await api().get_telemetry();
  const s = data.system;

  els.netBadge.textContent = s.net_online ? "NET: ONLINE" : "NET: OFFLINE";
  els.netBadge.className = `pill ${s.net_online ? "on" : "off"}`;

  els.aiBadge.textContent = data.ollama.running ? "LOCAL AI: ONLINE" : "LOCAL AI: OFFLINE";
  els.aiBadge.className = `pill ${data.ollama.running ? "on" : "off"}`;

  els.cpuVal.textContent = `${s.cpu_percent}%`;
  els.cpuBar.style.width = `${s.cpu_percent}%`;

  els.ramVal.textContent = `${s.ram_used_gb} / ${s.ram_total_gb} GB`;
  els.ramBar.style.width = `${s.ram_percent}%`;

  els.gpuName.textContent = s.gpu_name;
  els.gpuVram.textContent = `${s.gpu_vram_used_mb} / ${s.gpu_vram_total_mb} MB`;
  els.gpuTemp.textContent = `${s.gpu_temp_c}°C`;
  const vramPct = s.gpu_vram_total_mb ? Math.round((s.gpu_vram_used_mb / s.gpu_vram_total_mb) * 100) : 0;
  els.gpuBar.style.width = `${vramPct}%`;

  els.batVal.textContent = s.battery_percent !== null
    ? `${s.battery_percent}% ${s.battery_plugged ? "(AC)" : "(Bat)"}`
    : "Desktop";

  const models = new Set(["qwen2.5-coder:3b", "qwen2.5-coder:7b", data.selected_model, ...data.ollama.models]);
  if (els.modelSelect.options.length !== models.size) {
    els.modelSelect.innerHTML = "";
    for (const m of models) {
      if (!m) continue;
      const opt = document.createElement("option");
      opt.value = m;
      opt.textContent = m;
      opt.selected = m === data.selected_model;
      els.modelSelect.appendChild(opt);
    }
  }

  els.ragStats.textContent = `${data.rag.qa_count} Q&A · ${data.rag.chunk_count} doc chunks`;
  els.qaList.innerHTML = "";
  for (const [q, a] of data.recent_qa || []) {
    const li = document.createElement("li");
    li.textContent = `${q} → ${a}`;
    els.qaList.appendChild(li);
  }
}

async function sendPrompt() {
  if (isRunning || !api()) return;
  const prompt = els.promptInput.value.trim();
  if (!prompt) return;

  isRunning = true;
  els.promptInput.value = "";
  els.sendBtn.classList.add("hidden");
  els.stopBtn.classList.remove("hidden");
  els.reactorCore.classList.add("active");
  els.reactorStatus.textContent = "THINKING · RTX 4050";
  appendMsg("user", prompt);

  const started = Date.now();
  els.progressWrap.classList.remove("hidden");
  const timer = setInterval(() => {
    els.progressText.textContent = `Running ${els.modelSelect.value} (${((Date.now() - started) / 1000).toFixed(1)}s)...`;
  }, 200);

  try {
    const res = await api().ask(prompt, els.modelSelect.value);
    for (const ev of res.events || []) {
      appendMsg("event", `[${ev.kind}] ${ev.message}`);
    }
    appendMsg("assistant", res.reply);
    await refreshTelemetry();
  } catch (err) {
    appendMsg("assistant", `Error: ${err}`);
  } finally {
    clearInterval(timer);
    isRunning = false;
    els.progressWrap.classList.add("hidden");
    els.stopBtn.classList.add("hidden");
    els.sendBtn.classList.remove("hidden");
    els.reactorCore.classList.remove("active");
    els.reactorStatus.textContent = "STANDBY · READY";
  }
}

els.sendBtn.addEventListener("click", sendPrompt);
els.promptInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter") sendPrompt();
});
els.stopBtn.addEventListener("click", async () => {
  if (api() && isRunning) {
    els.progressText.textContent = "Stopping...";
    await api().stop_prompt();
  }
});
els.modelSelect.addEventListener("change", async () => {
  if (api()) await api().set_model(els.modelSelect.value);
});
els.voiceToggle.addEventListener("change", async () => {
  if (api()) await api().set_voice(els.voiceToggle.checked);
});

for (const btn of document.querySelectorAll(".act-btn")) {
  btn.addEventListener("click", async () => {
    if (!api()) return;
    const res = await api().quick_action(btn.dataset.act, btn.dataset.arg);
    appendMsg("event", `[action] ${res.message}`);
  });
}

els.indexBtn.addEventListener("click", async () => {
  if (!api()) return;
  els.indexMsg.textContent = "Indexing folder...";
  const res = await api().index_folder_dialog();
  if (res.ok) {
    els.indexMsg.textContent = `Indexed ${res.files} file(s), ${res.chunks} chunks.`;
    await refreshTelemetry();
  } else if (!res.cancelled) {
    els.indexMsg.textContent = res.error || "Failed to index.";
  } else {
    els.indexMsg.textContent = "";
  }
});

els.teachForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!api()) return;
  const res = await api().teach(els.teachQ.value, els.teachA.value);
  if (res.ok) {
    els.teachForm.reset();
    await refreshTelemetry();
  }
});

window.addEventListener("pywebviewready", () => {
  refreshTelemetry();
  setInterval(refreshTelemetry, 3000);
});
