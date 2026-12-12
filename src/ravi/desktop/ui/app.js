const els = {
  ollamaStatus: document.getElementById("ollamaStatus"),
  ollamaHint: document.getElementById("ollamaHint"),
  modelSelect: document.getElementById("modelSelect"),
  workspacePath: document.getElementById("workspacePath"),
  fileList: document.getElementById("fileList"),
  chatFeed: document.getElementById("chatFeed"),
  promptInput: document.getElementById("promptInput"),
  sendBtn: document.getElementById("sendBtn"),
  refreshBtn: document.getElementById("refreshBtn"),
  browseBtn: document.getElementById("browseBtn"),
  previewTitle: document.getElementById("previewTitle"),
  filePreview: document.getElementById("filePreview"),
  cmdInput: document.getElementById("cmdInput"),
  runCmdBtn: document.getElementById("runCmdBtn"),
  cmdOutput: document.getElementById("cmdOutput"),
};

function api() {
  return window.pywebview && window.pywebview.api;
}

function appendMessage(role, text) {
  const div = document.createElement("div");
  div.className = `msg ${role}`;
  div.textContent = text;
  els.chatFeed.appendChild(div);
  els.chatFeed.scrollTop = els.chatFeed.scrollHeight;
  return div;
}

async function refreshState() {
  if (!api()) return;
  const state = await api().get_state();

  els.workspacePath.textContent = state.workspace;
  els.fileList.innerHTML = "";
  for (const rel of state.files) {
    const li = document.createElement("li");
    li.textContent = rel;
    li.onclick = () => previewFile(rel);
    els.fileList.appendChild(li);
  }

  if (state.ollama.running) {
    els.ollamaStatus.textContent = "Ollama Online";
    els.ollamaStatus.className = "status-pill online";
    els.ollamaHint.textContent = state.ollama.models.length
      ? `${state.ollama.models.length} local model(s) ready.`
      : "No models pulled yet. Run: ollama pull qwen2.5-coder:7b";
  } else {
    els.ollamaStatus.textContent = "Ollama Offline";
    els.ollamaStatus.className = "status-pill offline";
    els.ollamaHint.textContent = "Start Ollama, then run: ollama pull qwen2.5-coder:7b";
  }

  const options = new Set([
    "qwen2.5-coder:7b",
    "qwen2.5-coder:3b",
    state.selected_model,
    ...state.ollama.models,
  ]);
  els.modelSelect.innerHTML = "";
  for (const m of options) {
    if (!m) continue;
    const opt = document.createElement("option");
    opt.value = m;
    opt.textContent = m;
    opt.selected = m === state.selected_model;
    els.modelSelect.appendChild(opt);
  }
}

async function previewFile(relPath) {
  const res = await api().read_file(relPath);
  els.previewTitle.textContent = relPath;
  els.filePreview.textContent = res.content;
}

async function sendPrompt() {
  const prompt = els.promptInput.value.trim();
  if (!prompt || !api()) return;

  els.promptInput.value = "";
  els.sendBtn.disabled = true;
  appendMessage("user", prompt);
  const pendingMsg = appendMessage("event", `Running ${els.modelSelect.value}...`);

  try {
    const res = await api().run_prompt(prompt, els.modelSelect.value);
    pendingMsg.remove();
    for (const ev of res.events || []) {
      appendMessage("event", `[${ev.kind}] ${ev.message}`);
    }
    appendMessage("assistant", res.reply);
    await refreshState();
  } catch (err) {
    pendingMsg.remove();
    appendMessage("assistant", `Error: ${err}`);
  } finally {
    els.sendBtn.disabled = false;
  }
}

async function runShell() {
  const cmd = els.cmdInput.value.trim();
  if (!cmd || !api()) return;
  els.cmdOutput.textContent = `Running: ${cmd}...`;
  const res = await api().run_command(cmd);
  els.cmdOutput.textContent =
    `exit_code=${res.returncode}\n` +
    (res.stdout ? `${res.stdout}\n` : "") +
    (res.stderr ? `stderr:\n${res.stderr}` : "");
}

els.sendBtn.addEventListener("click", sendPrompt);
els.promptInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
    sendPrompt();
  }
});
els.refreshBtn.addEventListener("click", refreshState);
els.runCmdBtn.addEventListener("click", runShell);
els.modelSelect.addEventListener("change", async () => {
  if (api()) await api().set_model(els.modelSelect.value);
});
els.browseBtn.addEventListener("click", async () => {
  if (!api()) return;
  await api().choose_workspace();
  await refreshState();
});

for (const chip of document.querySelectorAll(".chip")) {
  chip.addEventListener("click", () => {
    els.promptInput.value = chip.dataset.prompt || "";
    sendPrompt();
  });
}

window.addEventListener("pywebviewready", refreshState);
