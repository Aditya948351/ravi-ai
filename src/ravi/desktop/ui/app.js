const els = {
  workbench: document.querySelector(".workbench"),
  terminalPane: document.querySelector(".terminal-pane"),
  toggleSidebarBtn: document.getElementById("toggleSidebarBtn"),
  toggleTerminalBtn: document.getElementById("toggleTerminalBtn"),
  toggleAiBtn: document.getElementById("toggleAiBtn"),
  recentSelect: document.getElementById("recentSelect"),
  browseBtn: document.getElementById("browseBtn"),
  netStatus: document.getElementById("netStatus"),
  ollamaStatus: document.getElementById("ollamaStatus"),
  modelSelect: document.getElementById("modelSelect"),
  refreshBtn: document.getElementById("refreshBtn"),
  fileList: document.getElementById("fileList"),
  newFolderBtn: document.getElementById("newFolderBtn"),
  newFileBtn: document.getElementById("newFileBtn"),
  searchInput: document.getElementById("searchInput"),
  searchBtn: document.getElementById("searchBtn"),
  searchResults: document.getElementById("searchResults"),
  connectorsList: document.getElementById("connectorsList"),
  mcpServersList: document.getElementById("mcpServersList"),
  mcpForm: document.getElementById("mcpForm"),
  mcpName: document.getElementById("mcpName"),
  mcpTransport: document.getElementById("mcpTransport"),
  mcpTarget: document.getElementById("mcpTarget"),
  mcpArgs: document.getElementById("mcpArgs"),
  cloudForm: document.getElementById("cloudForm"),
  routingMode: document.getElementById("routingMode"),
  cloudProvider: document.getElementById("cloudProvider"),
  cloudBaseUrl: document.getElementById("cloudBaseUrl"),
  cloudModel: document.getElementById("cloudModel"),
  cloudApiKey: document.getElementById("cloudApiKey"),
  clearCloudKeyBtn: document.getElementById("clearCloudKeyBtn"),
  fullPcAccess: document.getElementById("fullPcAccess"),
  tabsList: document.getElementById("tabsList"),
  saveBtn: document.getElementById("saveBtn"),
  lineGutter: document.getElementById("lineGutter"),
  codeEditor: document.getElementById("codeEditor"),
  cmdInput: document.getElementById("cmdInput"),
  runCmdBtn: document.getElementById("runCmdBtn"),
  cmdOutput: document.getElementById("cmdOutput"),
  chatFeed: document.getElementById("chatFeed"),
  aiProgress: document.getElementById("aiProgress"),
  aiProgressText: document.getElementById("aiProgressText"),
  promptInput: document.getElementById("promptInput"),
  sendBtn: document.getElementById("sendBtn"),
  stopBtn: document.getElementById("stopBtn"),
  statusLeft: document.getElementById("statusLeft"),
  statusRight: document.getElementById("statusRight"),
};

const openTabs = new Map(); // path -> { content, dirty }
let activePath = null;
let isRunning = false;

function api() {
  return window.pywebview && window.pywebview.api;
}

function updateGutter() {
  const lines = els.codeEditor.value.split("\n").length;
  els.lineGutter.textContent = Array.from({ length: lines }, (_, i) => i + 1).join("\n");
  els.lineGutter.scrollTop = els.codeEditor.scrollTop;
}

function updateCursorStatus() {
  const pos = els.codeEditor.selectionStart || 0;
  const before = els.codeEditor.value.slice(0, pos).split("\n");
  els.statusRight.textContent = `Ln ${before.length}, Col ${before[before.length - 1].length + 1} · UTF-8`;
}

function renderTabs() {
  els.tabsList.innerHTML = "";
  for (const [path, tab] of openTabs.entries()) {
    const div = document.createElement("div");
    div.className = `tab ${path === activePath ? "active" : ""}`;
    const label = document.createElement("span");
    label.textContent = `${path.split("/").pop()}${tab.dirty ? " ●" : ""}`;
    label.title = path;
    label.onclick = () => switchTab(path);

    const close = document.createElement("button");
    close.className = "tab-close";
    close.textContent = "×";
    close.onclick = (e) => {
      e.stopPropagation();
      openTabs.delete(path);
      if (activePath === path) {
        const next = openTabs.keys().next().value || null;
        if (next) switchTab(next);
        else {
          activePath = null;
          els.codeEditor.value = "";
          els.saveBtn.disabled = true;
          updateGutter();
        }
      }
      renderTabs();
    };

    div.appendChild(label);
    div.appendChild(close);
    els.tabsList.appendChild(div);
  }
}

function switchTab(path) {
  activePath = path;
  const tab = openTabs.get(path);
  els.codeEditor.value = tab ? tab.content : "";
  els.saveBtn.disabled = !(tab && tab.dirty);
  els.statusLeft.textContent = path;
  updateGutter();
  renderTabs();
}

async function openFile(relPath) {
  if (!api()) return;
  if (!openTabs.has(relPath)) {
    const res = await api().read_raw_file(relPath);
    if (!res.ok) return;
    openTabs.set(relPath, { content: res.content, dirty: false });
  }
  switchTab(relPath);
}

async function saveActiveFile() {
  if (!api() || !activePath) return;
  const content = els.codeEditor.value;
  const res = await api().save_file(activePath, content);
  if (res.ok) {
    openTabs.set(activePath, { content, dirty: false });
    els.saveBtn.disabled = true;
    els.statusLeft.textContent = `Saved ${activePath}`;
    renderTabs();
    await refreshState();
  }
}

function renderConnectors(connectors, mcpServers) {
  els.connectorsList.innerHTML = "";
  for (const c of connectors || []) {
    const card = document.createElement("div");
    card.className = "mcp-card";
    const badgeClass = c.authenticated ? "auth-badge ok" : "auth-badge off";
    const badgeText = c.authenticated ? "Connected" : "Not Connected";
    const btnText = c.authenticated ? "Disconnect" : "Authorize";

    card.innerHTML = `
      <div class="mcp-card-top">
        <span class="mcp-name">${c.name}</span>
        <span class="${badgeClass}">${badgeText}</span>
      </div>
      <div class="mcp-desc">${c.description}</div>
      <div class="mcp-meta">${c.account || (c.cli_available ? "CLI ready — click Authorize" : "Browser token / CLI setup")}</div>
      <div class="mcp-actions">
        <button class="tb-btn auth-btn">${btnText}</button>
      </div>
      <div class="token-box" style="display:none;">
        <input type="password" class="token-input" placeholder="Paste token here..." />
        <button class="primary-btn save-token-btn">Save</button>
      </div>
      <div class="mcp-msg"></div>
    `;

    const authBtn = card.querySelector(".auth-btn");
    const tokenBox = card.querySelector(".token-box");
    const tokenInput = card.querySelector(".token-input");
    const saveTokenBtn = card.querySelector(".save-token-btn");
    const msgEl = card.querySelector(".mcp-msg");

    authBtn.onclick = async () => {
      if (c.authenticated) {
        await api().disconnect_connector(c.name);
        await refreshState();
        return;
      }
      const res = await api().authorize_connector(c.name);
      msgEl.textContent = res.message || "";
      if (res.mode === "connected") {
        await refreshState();
      } else if (res.mode === "token_prompt") {
        tokenBox.style.display = "flex";
      }
    };

    saveTokenBtn.onclick = async () => {
      const val = tokenInput.value.trim();
      if (!val) return;
      const res = await api().save_connector_token(c.name, val);
      if (res.ok) {
        await refreshState();
      } else {
        msgEl.textContent = res.error || "Failed to save token.";
      }
    };

    els.connectorsList.appendChild(card);
  }

  els.mcpServersList.innerHTML = "";
  if (!mcpServers || mcpServers.length === 0) {
    els.mcpServersList.innerHTML = `<div class="mcp-desc">No custom MCP servers added yet.</div>`;
    return;
  }
  for (const srv of mcpServers) {
    const card = document.createElement("div");
    card.className = "mcp-card";
    card.innerHTML = `
      <div class="mcp-card-top">
        <span class="mcp-name">${srv.name} (${srv.transport})</span>
        <div>
          <button class="tb-btn toggle-btn">${srv.enabled ? "On" : "Off"}</button>
          <button class="tb-btn del-btn">×</button>
        </div>
      </div>
      <div class="mcp-meta">${srv.target} ${(srv.args || []).join(" ")}</div>
    `;
    card.querySelector(".toggle-btn").onclick = async () => {
      await api().toggle_mcp_server(srv.name, !srv.enabled);
      await refreshState();
    };
    card.querySelector(".del-btn").onclick = async () => {
      await api().remove_mcp_server(srv.name);
      await refreshState();
    };
    els.mcpServersList.appendChild(card);
  }
}

function buildTree(paths, folders = []) {
  const root = { dirs: {}, files: [] };
  for (const folder of folders) {
    const parts = folder.split("/");
    let node = root;
    for (const d of parts) {
      if (!node.dirs[d]) node.dirs[d] = { dirs: {}, files: [] };
      node = node.dirs[d];
    }
  }
  for (const rel of paths) {
    const parts = rel.split("/");
    let node = root;
    for (let i = 0; i < parts.length - 1; i++) {
      const d = parts[i];
      if (!node.dirs[d]) node.dirs[d] = { dirs: {}, files: [] };
      node = node.dirs[d];
    }
    node.files.push({ name: parts[parts.length - 1], path: rel });
  }
  return root;
}

function renderTreeNode(node, container) {
  for (const dirName of Object.keys(node.dirs).sort()) {
    const wrapper = document.createElement("div");
    const header = document.createElement("div");
    header.className = "tree-folder";
    header.textContent = `▾ ${dirName}`;
    const children = document.createElement("div");
    children.className = "tree-children";
    let collapsed = false;
    header.onclick = () => {
      collapsed = !collapsed;
      header.textContent = `${collapsed ? "▸" : "▾"} ${dirName}`;
      children.style.display = collapsed ? "none" : "block";
    };
    renderTreeNode(node.dirs[dirName], children);
    wrapper.appendChild(header);
    wrapper.appendChild(children);
    container.appendChild(wrapper);
  }
  for (const f of node.files) {
    const li = document.createElement("li");
    li.textContent = f.name;
    li.title = f.path;
    if (f.path === activePath) li.classList.add("active");
    li.onclick = () => openFile(f.path);
    container.appendChild(li);
  }
}

function applyLiveStatus(live) {
  if (!live) return;
  if (live.internet_online) {
    els.netStatus.textContent = "Net: Online";
    els.netStatus.className = "status-pill online";
  } else {
    els.netStatus.textContent = "Net: Offline";
    els.netStatus.className = "status-pill offline";
  }

  if (live.ollama && live.ollama.running) {
    els.ollamaStatus.textContent = "Local AI: Online";
    els.ollamaStatus.className = "status-pill online";
  } else {
    els.ollamaStatus.textContent = "Local AI: Offline";
    els.ollamaStatus.className = "status-pill offline";
  }
}

async function pollLiveStatus() {
  if (!api()) return;
  const live = await api().get_live_status();
  applyLiveStatus(live);
}

async function refreshState() {
  if (!api()) return;
  const state = await api().get_state();

  const recents = new Set([state.workspace, ...(state.recent_workspaces || [])]);
  els.recentSelect.innerHTML = "";
  for (const ws of recents) {
    if (!ws) continue;
    const opt = document.createElement("option");
    opt.value = ws;
    opt.textContent = ws;
    opt.selected = ws === state.workspace;
    els.recentSelect.appendChild(opt);
  }

  els.fileList.innerHTML = "";
  renderTreeNode(buildTree(state.files, state.folders || []), els.fileList);

  if (activePath && openTabs.has(activePath) && !openTabs.get(activePath).dirty) {
    const res = await api().read_raw_file(activePath);
    if (res.ok) {
      openTabs.set(activePath, { content: res.content, dirty: false });
      els.codeEditor.value = res.content;
      updateGutter();
    }
  }

  applyLiveStatus({ internet_online: state.internet_online, ollama: state.ollama });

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

  renderConnectors(state.connectors, state.mcp_servers);

  els.routingMode.value = state.routing_mode || "local";
  els.cloudProvider.value = state.cloud_provider || "remote_gpu";
  els.cloudBaseUrl.value = state.cloud_base_url || "http://127.0.0.1:11434/v1";
  els.cloudModel.value = state.cloud_model || "qwen2.5-coder:7b";
  els.cloudApiKey.placeholder = state.cloud_key_saved
    ? "API Key saved (leave blank to keep)"
    : "API Key (optional for Remote GPU)";
  els.fullPcAccess.checked = Boolean(state.full_pc_access);
}

function appendMessage(role, text) {
  const div = document.createElement("div");
  div.className = `msg ${role}`;
  div.textContent = text;
  els.chatFeed.appendChild(div);
  els.chatFeed.scrollTop = els.chatFeed.scrollHeight;
  return div;
}

async function sendPrompt() {
  if (isRunning) return;
  const prompt = els.promptInput.value.trim();
  if (!prompt || !api()) return;

  isRunning = true;
  els.promptInput.value = "";
  els.sendBtn.classList.add("hidden");
  els.stopBtn.classList.remove("hidden");
  appendMessage("user", prompt);

  const startedAt = Date.now();
  const modelName = els.modelSelect.value;
  els.aiProgress.classList.remove("hidden");
  els.aiProgressText.textContent = `Running ${modelName} (0.0s)...`;
  const timerId = setInterval(() => {
    const secs = ((Date.now() - startedAt) / 1000).toFixed(1);
    els.aiProgressText.textContent = `Running ${modelName} (${secs}s)...`;
  }, 200);

  try {
    const res = await api().run_prompt(prompt, modelName);
    for (const ev of res.events || []) {
      appendMessage("event", `[${ev.kind}] ${ev.message}`);
    }
    appendMessage("assistant", res.reply);
    await refreshState();
  } catch (err) {
    appendMessage("assistant", `Error: ${err}`);
  } finally {
    clearInterval(timerId);
    isRunning = false;
    els.aiProgress.classList.add("hidden");
    els.stopBtn.classList.add("hidden");
    els.sendBtn.classList.remove("hidden");
  }
}

els.stopBtn.addEventListener("click", async () => {
  if (!api() || !isRunning) return;
  els.aiProgressText.textContent = "Stopping after current step...";
  await api().stop_prompt();
});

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

// Activity bar switching (clicking active tab collapses/expands sidebar)
for (const btn of document.querySelectorAll(".act-btn")) {
  btn.addEventListener("click", () => {
    const wasActive = btn.classList.contains("active");
    const isHidden = els.workbench.classList.contains("hide-sidebar");
    if (wasActive && !isHidden) {
      els.workbench.classList.add("hide-sidebar");
      els.toggleSidebarBtn.classList.remove("active-toggle");
      return;
    }
    els.workbench.classList.remove("hide-sidebar");
    els.toggleSidebarBtn.classList.add("active-toggle");
    document.querySelectorAll(".act-btn").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".side-view").forEach((v) => v.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`view-${btn.dataset.view}`).classList.add("active");
  });
}

els.toggleSidebarBtn.addEventListener("click", () => {
  const hidden = els.workbench.classList.toggle("hide-sidebar");
  els.toggleSidebarBtn.classList.toggle("active-toggle", !hidden);
});
els.toggleTerminalBtn.addEventListener("click", () => {
  const hidden = els.terminalPane.classList.toggle("hidden");
  els.toggleTerminalBtn.classList.toggle("active-toggle", !hidden);
});
els.toggleAiBtn.addEventListener("click", () => {
  const hidden = els.workbench.classList.toggle("hide-ai");
  els.toggleAiBtn.classList.toggle("active-toggle", !hidden);
});

els.codeEditor.addEventListener("input", () => {
  if (activePath && openTabs.has(activePath)) {
    openTabs.set(activePath, { content: els.codeEditor.value, dirty: true });
    els.saveBtn.disabled = false;
    renderTabs();
  }
  updateGutter();
  updateCursorStatus();
});
els.codeEditor.addEventListener("scroll", () => {
  els.lineGutter.scrollTop = els.codeEditor.scrollTop;
});
els.codeEditor.addEventListener("click", updateCursorStatus);
els.codeEditor.addEventListener("keyup", updateCursorStatus);
els.codeEditor.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
    e.preventDefault();
    saveActiveFile();
  } else if (e.key === "Tab") {
    e.preventDefault();
    const start = els.codeEditor.selectionStart;
    const end = els.codeEditor.selectionEnd;
    els.codeEditor.value =
      els.codeEditor.value.slice(0, start) + "  " + els.codeEditor.value.slice(end);
    els.codeEditor.selectionStart = els.codeEditor.selectionEnd = start + 2;
  }
});

els.saveBtn.addEventListener("click", saveActiveFile);
els.newFolderBtn.addEventListener("click", async () => {
  const rel = window.prompt("New folder path (e.g. src/components):");
  if (!rel || !api()) return;
  await api().create_folder(rel.trim());
  await refreshState();
});
els.newFileBtn.addEventListener("click", async () => {
  const rel = window.prompt("New file path (e.g. index.html or src/app.py):");
  if (!rel || !api()) return;
  await api().save_file(rel.trim(), "");
  await refreshState();
  await openFile(rel.trim());
});

els.recentSelect.addEventListener("change", async () => {
  if (!api()) return;
  const res = await api().switch_workspace(els.recentSelect.value);
  if (res.ok) {
    openTabs.clear();
    activePath = null;
    els.codeEditor.value = "";
    renderTabs();
    updateGutter();
    await refreshState();
  }
});

els.searchBtn.addEventListener("click", async () => {
  if (!api()) return;
  const res = await api().search_files(els.searchInput.value);
  els.searchResults.innerHTML = "";
  for (const m of res.matches || []) {
    const li = document.createElement("li");
    li.textContent = `${m.path}:${m.line} — ${m.text}`;
    li.onclick = () => openFile(m.path);
    els.searchResults.appendChild(li);
  }
});

els.mcpForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!api()) return;
  await api().add_mcp_server(
    els.mcpName.value,
    els.mcpTransport.value,
    els.mcpTarget.value,
    els.mcpArgs.value
  );
  els.mcpForm.reset();
  await refreshState();
});

els.cloudProvider.addEventListener("change", () => {
  const presets = {
    remote_gpu: ["http://127.0.0.1:11434/v1", "qwen2.5-coder:7b"],
    groq: ["https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"],
    openrouter: ["https://openrouter.ai/api/v1", "qwen/qwen-2.5-coder-32b-instruct:free"],
  };
  const hit = presets[els.cloudProvider.value];
  if (hit) {
    els.cloudBaseUrl.value = hit[0];
    els.cloudModel.value = hit[1];
  }
});

els.cloudForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!api()) return;
  await api().save_cloud_settings(
    els.routingMode.value,
    els.cloudProvider.value,
    els.cloudBaseUrl.value,
    els.cloudModel.value,
    els.cloudApiKey.value
  );
  els.cloudApiKey.value = "";
  await refreshState();
});

els.clearCloudKeyBtn.addEventListener("click", async () => {
  if (!api()) return;
  await api().clear_cloud_key();
  await refreshState();
});

els.fullPcAccess.addEventListener("change", async () => {
  if (!api()) return;
  await api().set_full_pc_access(els.fullPcAccess.checked);
});

els.sendBtn.addEventListener("click", sendPrompt);
els.promptInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) sendPrompt();
});
els.refreshBtn.addEventListener("click", refreshState);
els.runCmdBtn.addEventListener("click", runShell);
els.modelSelect.addEventListener("change", async () => {
  if (api()) await api().set_model(els.modelSelect.value);
});
els.browseBtn.addEventListener("click", async () => {
  if (!api()) return;
  await api().choose_workspace();
  openTabs.clear();
  activePath = null;
  els.codeEditor.value = "";
  renderTabs();
  updateGutter();
  await refreshState();
});

for (const chip of document.querySelectorAll(".chip")) {
  chip.addEventListener("click", () => {
    els.promptInput.value = chip.dataset.prompt || "";
    sendPrompt();
  });
}

window.addEventListener("online", pollLiveStatus);
window.addEventListener("offline", pollLiveStatus);
window.addEventListener("pywebviewready", () => {
  refreshState();
  setInterval(pollLiveStatus, 5000);
});
