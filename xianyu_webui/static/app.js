let csrfToken = "";
const views = document.querySelectorAll(".view");
const navButtons = document.querySelectorAll(".nav-button");
const messages = {
  overview: document.querySelector("#overview-message"),
  config: document.querySelector("#config-message"),
  prompt: document.querySelector("#prompt-message"),
  memory: document.querySelector("#memory-message"),
};
let selectedMemory = null;

function setMessage(target, text, tone = "") {
  target.textContent = text;
  target.dataset.tone = tone;
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    "\"": "&quot;",
    "'": "&#39;",
  }[char]));
}

function formatList(values) {
  return values && values.length ? values.join(", ") : "-";
}

async function api(path, options = {}) {
  const method = options.method || "GET";
  const headers = new Headers(options.headers || {});
  if (method !== "GET") {
    headers.set("Content-Type", "application/json");
    headers.set("x-csrf-token", csrfToken);
  }
  const response = await fetch(path, {
    ...options,
    method,
    headers,
    credentials: "same-origin",
  });
  if (response.status === 401) {
    window.location.href = "/login";
    return null;
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || "请求失败");
  }
  return data;
}

function switchView(name) {
  views.forEach((view) => view.classList.toggle("active", view.id === `view-${name}`));
  navButtons.forEach((button) => button.classList.toggle("active", button.dataset.view === name));
  if (name === "logs") {
    loadLogs();
  }
  if (name === "memory") {
    loadMemoryView();
  }
}

navButtons.forEach((button) => {
  button.addEventListener("click", () => switchView(button.dataset.view));
});

function renderStatus(data) {
  const running = data.agent.running;
  const configOk = data.config.ok;
  const state = document.querySelector("#agent-state");
  state.textContent = running ? "运行中" : "已停止";
  state.dataset.tone = running ? "success" : "muted";
  document.querySelector("#agent-pid").textContent = data.agent.pid || "-";
  const configState = document.querySelector("#config-state");
  configState.textContent = configOk ? "已完成" : `缺少 ${data.config.missing.join(", ")}`;
  configState.dataset.tone = configOk ? "success" : "warning";
}

async function loadStatus() {
  const data = await api("/api/status");
  renderStatus(data);
}

function fieldControl(field) {
  const id = `config-${field.key}`;
  if (field.type === "textarea") {
    return `<textarea id="${id}" data-key="${field.key}" rows="4" placeholder="${field.has_value ? "已配置，留空保留" : ""}">${field.value || ""}</textarea>`;
  }
  if (field.type === "select") {
    const options = (field.options || []).map((option) => {
      const selected = option === field.value ? "selected" : "";
      return `<option value="${option}" ${selected}>${option}</option>`;
    });
    return `<select id="${id}" data-key="${field.key}">${options.join("")}</select>`;
  }
  const type = field.type === "password" ? "password" : field.type === "number" ? "number" : "text";
  const placeholder = field.secret && field.has_value ? "已配置，留空保留" : "";
  return `<input id="${id}" data-key="${field.key}" type="${type}" value="${field.value || ""}" placeholder="${placeholder}">`;
}

async function loadConfig() {
  const data = await api("/api/config");
  const form = document.querySelector("#config-form");
  form.innerHTML = data.fields.map((field) => `
    <label class="config-field">
      <span>${field.label}${field.required ? " *" : ""}</span>
      ${fieldControl(field)}
      <small>${field.description}</small>
    </label>
  `).join("");
}

async function saveConfig() {
  const values = {};
  document.querySelectorAll("#config-form [data-key]").forEach((input) => {
    values[input.dataset.key] = input.value;
  });
  setMessage(messages.config, "正在保存...");
  const data = await api("/api/config", {
    method: "PUT",
    body: JSON.stringify({ values }),
  });
  setMessage(messages.config, data.after.ok ? "配置已保存。" : `已保存，但仍缺少：${data.after.missing.join(", ")}`, data.after.ok ? "success" : "warning");
  await loadConfig();
  await loadStatus();
}

async function loadPrompts() {
  const data = await api("/api/prompts");
  const select = document.querySelector("#prompt-select");
  select.innerHTML = data.prompts.map((prompt) => {
    const suffix = prompt.customized ? "自定义" : "默认";
    return `<option value="${prompt.name}">${prompt.name} · ${suffix}</option>`;
  }).join("");
  if (data.prompts.length) {
    document.querySelector("#prompt-editor").value = data.prompts[0].content;
  }
}

async function loadPrompt(name) {
  const data = await api(`/api/prompts/${encodeURIComponent(name)}`);
  document.querySelector("#prompt-editor").value = data.content;
}

async function savePrompt() {
  const name = document.querySelector("#prompt-select").value;
  const content = document.querySelector("#prompt-editor").value;
  setMessage(messages.prompt, "正在保存...");
  await api(`/api/prompts/${encodeURIComponent(name)}`, {
    method: "PUT",
    body: JSON.stringify({ content }),
  });
  setMessage(messages.prompt, "提示词已保存，重启机器人后生效。", "success");
  await loadPrompts();
  document.querySelector("#prompt-select").value = name;
}

async function controlAgent(action) {
  setMessage(messages.overview, "正在执行...");
  const data = await api(`/api/agent/${action}`, { method: "POST", body: "{}" });
  setMessage(messages.overview, data.message, "success");
  renderStatus(await api("/api/status"));
  await loadLogs();
}

function renderMemorySummary(detail) {
  const target = document.querySelector("#memory-summary");
  const clearButton = document.querySelector("#clear-memory");
  if (!detail) {
    selectedMemory = null;
    clearButton.disabled = true;
    target.className = "memory-summary empty-state";
    target.textContent = "尚未选择会话。";
    document.querySelector("#memory-messages").className = "memory-message-list empty-state";
    document.querySelector("#memory-messages").textContent = "查询会话后显示最近消息。";
    return;
  }

  selectedMemory = detail;
  clearButton.disabled = false;
  const summary = detail.summary;
  target.className = "memory-summary";
  target.innerHTML = `
    <div class="memory-stat"><span>chat_id</span><strong>${escapeHtml(summary.chat_id)}</strong></div>
    <div class="memory-stat"><span>消息数</span><strong>${summary.message_count}</strong></div>
    <div class="memory-stat"><span>议价次数</span><strong>${summary.bargain_count}</strong></div>
    <div class="memory-stat"><span>商品</span><strong>${escapeHtml(formatList(summary.item_ids))}</strong></div>
    <div class="memory-stat"><span>用户</span><strong>${escapeHtml(formatList(summary.user_ids))}</strong></div>
    <div class="memory-stat"><span>最近消息</span><strong>${escapeHtml(summary.latest_message_at || "-")}</strong></div>
  `;

  const messageList = document.querySelector("#memory-messages");
  if (!detail.messages.length) {
    messageList.className = "memory-message-list empty-state";
    messageList.textContent = "该会话没有消息记录，仅存在议价次数。";
    return;
  }
  messageList.className = "memory-message-list";
  messageList.innerHTML = detail.messages.map((message) => `
    <article class="memory-message-row" data-role="${escapeHtml(message.role)}">
      <div class="memory-message-meta">
        <span>${escapeHtml(message.role)}</span>
        <span>${escapeHtml(message.timestamp || "-")}</span>
        <span>${escapeHtml(message.user_id || "-")}</span>
      </div>
      <p>${escapeHtml(message.content)}</p>
    </article>
  `).join("");
}

function renderMemoryResults(rows) {
  const target = document.querySelector("#memory-results");
  if (!rows.length) {
    target.className = "memory-results empty-state";
    target.textContent = "没有匹配的会话。";
    return;
  }
  target.className = "memory-results";
  target.innerHTML = rows.map((row) => `
    <button class="memory-result" type="button" data-chat-id="${escapeHtml(row.chat_id)}">
      <strong>${escapeHtml(row.chat_id)}</strong>
      <span>${row.message_count} 条消息 · ${escapeHtml(row.latest_message_at || "-")}</span>
      <small>${escapeHtml(formatList(row.item_ids))}</small>
    </button>
  `).join("");
  target.querySelectorAll(".memory-result").forEach((button) => {
    button.addEventListener("click", () => {
      document.querySelector("#memory-chat-id").value = button.dataset.chatId;
      loadMemoryDetail(button.dataset.chatId).catch((error) => setMessage(messages.memory, error.message, "error"));
    });
  });
}

function renderMemoryAudit(events) {
  const target = document.querySelector("#memory-audit");
  if (!events.length) {
    target.className = "memory-audit-list empty-state";
    target.textContent = "暂无审计记录。";
    return;
  }
  target.className = "memory-audit-list";
  target.innerHTML = events.map((event) => `
    <article class="memory-audit-row">
      <strong>${escapeHtml(event.chat_id)}</strong>
      <span>${escapeHtml(event.created_at || "-")} · ${escapeHtml(event.operator || "-")}</span>
      <small>删除 ${event.message_count} 条消息，议价次数 ${event.bargain_count}</small>
    </article>
  `).join("");
}

async function loadMemoryDetail(chatId) {
  const cleanChatId = (chatId || "").trim();
  if (!cleanChatId) {
    setMessage(messages.memory, "请输入 chat_id。", "warning");
    return;
  }
  const detail = await api(`/api/memory/conversations/${encodeURIComponent(cleanChatId)}`);
  renderMemorySummary(detail);
  setMessage(messages.memory, "已加载会话记忆。", "success");
}

async function searchMemory() {
  const query = document.querySelector("#memory-search-input").value.trim();
  if (!query) {
    renderMemoryResults([]);
    setMessage(messages.memory, "请输入搜索关键词。", "warning");
    return;
  }
  const data = await api(`/api/memory/conversations?query=${encodeURIComponent(query)}&limit=20`);
  renderMemoryResults(data.conversations || []);
  setMessage(messages.memory, `找到 ${data.conversations.length} 个会话。`, data.conversations.length ? "success" : "warning");
}

async function loadMemoryAudit() {
  const data = await api("/api/memory/audit?limit=20");
  renderMemoryAudit(data.events || []);
}

async function clearSelectedMemory() {
  if (!selectedMemory) {
    setMessage(messages.memory, "请先查询并选择会话。", "warning");
    return;
  }
  const summary = selectedMemory.summary;
  const confirmed = window.confirm(
    `将物理删除会话 ${summary.chat_id} 的 ${summary.message_count} 条消息和议价次数 ${summary.bargain_count}。\n\n此操作不可恢复，确认继续？`
  );
  if (!confirmed) {
    return;
  }
  const result = await api(`/api/memory/conversations/${encodeURIComponent(summary.chat_id)}`, {
    method: "DELETE",
    body: "{}",
  });
  renderMemorySummary(null);
  await Promise.all([loadMemoryAudit(), searchMemory().catch(() => {})]);
  setMessage(messages.memory, `已清除 ${result.deleted_messages} 条消息和 ${result.deleted_bargain_counts} 条议价记录。`, "success");
}

async function loadMemoryView() {
  await loadMemoryAudit();
}

async function loadLogs() {
  const data = await api("/api/logs?lines=200");
  document.querySelector("#log-output").textContent = data.content || "暂无日志。";
}

async function logout() {
  await api("/api/logout", { method: "POST", body: "{}" });
  window.location.href = "/login";
}

async function init() {
  try {
    const session = await api("/api/session");
    csrfToken = session.csrf_token;
    document.querySelector("#session-user").textContent = session.username;
    await Promise.all([loadStatus(), loadConfig(), loadPrompts(), loadLogs()]);
  } catch (error) {
    setMessage(messages.overview, error.message, "error");
  }
}

document.querySelector("#refresh-status").addEventListener("click", loadStatus);
document.querySelector("#save-config").addEventListener("click", () => saveConfig().catch((error) => setMessage(messages.config, error.message, "error")));
document.querySelector("#prompt-select").addEventListener("change", (event) => loadPrompt(event.target.value).catch((error) => setMessage(messages.prompt, error.message, "error")));
document.querySelector("#save-prompt").addEventListener("click", () => savePrompt().catch((error) => setMessage(messages.prompt, error.message, "error")));
document.querySelector("#start-agent").addEventListener("click", () => controlAgent("start").catch((error) => setMessage(messages.overview, error.message, "error")));
document.querySelector("#stop-agent").addEventListener("click", () => controlAgent("stop").catch((error) => setMessage(messages.overview, error.message, "error")));
document.querySelector("#restart-agent").addEventListener("click", () => controlAgent("restart").catch((error) => setMessage(messages.overview, error.message, "error")));
document.querySelector("#refresh-memory").addEventListener("click", () => loadMemoryView().catch((error) => setMessage(messages.memory, error.message, "error")));
document.querySelector("#lookup-memory").addEventListener("click", () => loadMemoryDetail(document.querySelector("#memory-chat-id").value).catch((error) => setMessage(messages.memory, error.message, "error")));
document.querySelector("#clear-memory").addEventListener("click", () => clearSelectedMemory().catch((error) => setMessage(messages.memory, error.message, "error")));
document.querySelector("#search-memory").addEventListener("click", () => searchMemory().catch((error) => setMessage(messages.memory, error.message, "error")));
document.querySelector("#memory-chat-id").addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    loadMemoryDetail(event.target.value).catch((error) => setMessage(messages.memory, error.message, "error"));
  }
});
document.querySelector("#memory-search-input").addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    searchMemory().catch((error) => setMessage(messages.memory, error.message, "error"));
  }
});
document.querySelector("#refresh-logs").addEventListener("click", () => loadLogs().catch((error) => {
  document.querySelector("#log-output").textContent = error.message;
}));
document.querySelector("#logout-button").addEventListener("click", () => logout().catch(() => window.location.href = "/login"));

init();
