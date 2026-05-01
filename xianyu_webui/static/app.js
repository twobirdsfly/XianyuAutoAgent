let csrfToken = "";
let currentView = "chat";
let selectedChatId = "";
let selectedChatDetail = null;
let selectedMemory = null;
let keywordRules = [];
let selectedRuleId = "";
let productProfiles = [];
let productCatalog = [];
let selectedProductItemId = "";

const views = document.querySelectorAll(".view");
const navButtons = document.querySelectorAll(".nav-button");
const messages = {
  chat: document.querySelector("#chat-message"),
  rules: document.querySelector("#rules-message"),
  products: document.querySelector("#products-message"),
  config: document.querySelector("#config-message"),
  prompt: document.querySelector("#prompt-message"),
  memory: document.querySelector("#memory-message"),
};

function setMessage(target, text, tone = "") {
  if (!target) return;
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

function shortText(value, fallback = "-") {
  const text = String(value || "").trim();
  return text || fallback;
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

async function uploadImageFile(file) {
  if (!file) {
    throw new Error("请选择图片文件");
  }
  const formData = new FormData();
  formData.append("file", file);
  const response = await fetch("/api/uploads/images", {
    method: "POST",
    headers: {
      "x-csrf-token": csrfToken,
    },
    credentials: "same-origin",
    body: formData,
  });
  if (response.status === 401) {
    window.location.href = "/login";
    return null;
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || "上传失败");
  }
  return data;
}

function uploadNotice(data) {
  return data.public_url
    ? "图片已上传，可直接发送。"
    : "图片已上传。发给买家前需配置 WebUI 公网图片地址。";
}

function wireImageUpload(zoneSelector, fileSelector, onUploaded, onError, canUpload = () => true) {
  const zone = document.querySelector(zoneSelector);
  const input = document.querySelector(fileSelector);
  if (!zone || !input) return;

  const pickFile = () => {
    if (canUpload()) {
      input.click();
    }
  };
  const handleFile = async (file) => {
    try {
      if (!canUpload()) {
        return;
      }
      zone.classList.remove("dragging");
      const data = await uploadImageFile(file);
      await onUploaded(data);
    } catch (error) {
      onError(error);
    } finally {
      input.value = "";
    }
  };

  zone.addEventListener("click", pickFile);
  zone.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      pickFile();
    }
  });
  input.addEventListener("change", () => {
    if (input.files && input.files[0]) {
      handleFile(input.files[0]);
    }
  });
  ["dragenter", "dragover"].forEach((eventName) => {
    zone.addEventListener(eventName, (event) => {
      event.preventDefault();
      zone.classList.add("dragging");
    });
  });
  ["dragleave", "dragend", "drop"].forEach((eventName) => {
    zone.addEventListener(eventName, () => zone.classList.remove("dragging"));
  });
  zone.addEventListener("drop", (event) => {
    event.preventDefault();
    const file = event.dataTransfer?.files?.[0];
    if (file) {
      handleFile(file);
    }
  });
}

function switchView(name) {
  currentView = name;
  views.forEach((view) => view.classList.toggle("active", view.id === `view-${name}`));
  navButtons.forEach((button) => button.classList.toggle("active", button.dataset.view === name));
  if (name === "chat") {
    loadChatConversations().catch((error) => setMessage(messages.chat, error.message, "error"));
  }
  if (name === "rules") {
    loadRules().catch((error) => setMessage(messages.rules, error.message, "error"));
  }
  if (name === "products") {
    loadProductProfiles().catch((error) => setMessage(messages.products, error.message, "error"));
  }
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

function modeText(mode) {
  return mode === "manual" ? "人工接管" : "AI 自动";
}

function modeTone(mode) {
  return mode === "manual" ? "warning" : "success";
}

function renderStatus(data) {
  const running = data.agent.running;
  const state = document.querySelector("#agent-state");
  state.textContent = running ? "机器人运行中" : "机器人已停止";
  state.dataset.tone = running ? "success" : "muted";
}

async function loadStatus() {
  const data = await api("/api/status");
  renderStatus(data);
  return data;
}

async function controlAgent(action) {
  setMessage(messages.chat, "正在执行...");
  const data = await api(`/api/agent/${action}`, { method: "POST", body: "{}" });
  setMessage(messages.chat, data.message, "success");
  renderStatus(await api("/api/status"));
  await loadLogs().catch(() => {});
}

function renderConversationList(rows) {
  const target = document.querySelector("#conversation-list");
  document.querySelector("#chat-count").textContent = `${rows.length} 个会话`;
  if (!rows.length) {
    target.className = "conversation-list empty-state";
    target.textContent = "暂无会话";
    renderChatDetail(null);
    return;
  }
  target.className = "conversation-list";
  target.innerHTML = rows.map((row) => `
    <button class="conversation-item ${row.chat_id === selectedChatId ? "active" : ""}" type="button" data-chat-id="${escapeHtml(row.chat_id)}">
      <span class="conversation-main">
        <span class="conversation-title">${escapeHtml(row.chat_id)}</span>
        <span class="status-chip" data-tone="${modeTone(row.mode)}">${modeText(row.mode)}</span>
      </span>
      <span class="conversation-preview">${escapeHtml(row.latest_content || "暂无内容")}</span>
      <span class="conversation-meta">${escapeHtml(row.latest_message_at || "-")} · ${escapeHtml(row.latest_item_id || "-")}</span>
    </button>
  `).join("");
  target.querySelectorAll(".conversation-item").forEach((button) => {
    button.addEventListener("click", () => {
      selectedChatId = button.dataset.chatId;
      loadChatDetail(selectedChatId).catch((error) => setMessage(messages.chat, error.message, "error"));
    });
  });
}

async function loadChatConversations() {
  const data = await api("/api/chat/conversations?limit=80");
  const rows = data.conversations || [];
  if (!selectedChatId && rows.length) {
    selectedChatId = rows[0].chat_id;
  }
  if (selectedChatId && !rows.some((row) => row.chat_id === selectedChatId)) {
    selectedChatId = rows[0]?.chat_id || "";
  }
  renderConversationList(rows);
  if (selectedChatId) {
    await loadChatDetail(selectedChatId, false);
  }
}

async function loadChatDetail(chatId, updateList = true) {
  if (!chatId) {
    renderChatDetail(null);
    return;
  }
  const detail = await api(`/api/chat/conversations/${encodeURIComponent(chatId)}`);
  selectedChatDetail = detail;
  selectedChatId = chatId;
  renderChatDetail(detail);
  if (updateList) {
    const active = document.querySelector(`.conversation-item[data-chat-id="${CSS.escape(chatId)}"]`);
    document.querySelectorAll(".conversation-item").forEach((button) => button.classList.remove("active"));
    active?.classList.add("active");
  }
}

function renderChatDetail(detail) {
  const title = document.querySelector("#selected-chat-title");
  const meta = document.querySelector("#selected-chat-meta");
  const mode = document.querySelector("#selected-mode");
  const toggle = document.querySelector("#toggle-mode");
  const messageBox = document.querySelector("#chat-messages");
  const controls = [
    "#manual-message",
    "#send-manual-message",
    "#manual-image-url",
    "#manual-image-width",
    "#manual-image-height",
    "#send-manual-image",
  ];

  if (!detail) {
    selectedChatDetail = null;
    title.textContent = "选择会话";
    meta.textContent = "左侧选择后显示消息";
    mode.textContent = "未选择";
    mode.dataset.tone = "muted";
    toggle.disabled = true;
    messageBox.className = "chat-messages empty-state";
    messageBox.textContent = "请选择一个会话";
    controls.forEach((selector) => { document.querySelector(selector).disabled = true; });
    document.querySelector("#chat-upload-zone").classList.add("disabled");
    return;
  }

  const summary = detail.summary;
  const currentMode = summary.mode || "auto";
  title.textContent = summary.chat_id;
  meta.textContent = `${shortText(summary.buyer_user_id)} · ${shortText(summary.latest_item_id)} · ${shortText(summary.latest_message_at)}`;
  mode.textContent = modeText(currentMode);
  mode.dataset.tone = modeTone(currentMode);
  toggle.textContent = currentMode === "manual" ? "恢复 AI" : "人工接管";
  toggle.disabled = false;
  controls.forEach((selector) => { document.querySelector(selector).disabled = false; });
  document.querySelector("#chat-upload-zone").classList.remove("disabled");

  const messagesHtml = (detail.messages || []).map((message) => `
    <article class="chat-bubble" data-role="${escapeHtml(message.role)}">
      <span class="chat-bubble-meta">${escapeHtml(message.role)} · ${escapeHtml(message.timestamp || "-")}</span>
      ${escapeHtml(message.content)}
    </article>
  `).join("");
  const pendingHtml = (detail.commands || [])
    .filter((command) => command.status !== "sent")
    .reverse()
    .map((command) => `
      <div class="command-row">
        ${escapeHtml(command.command_type)} · ${escapeHtml(command.status)}
        ${command.error ? ` · ${escapeHtml(command.error)}` : ""}
      </div>
    `).join("");
  messageBox.className = "chat-messages";
  messageBox.innerHTML = messagesHtml || "<div class=\"empty-state\">暂无消息</div>";
  if (pendingHtml) {
    messageBox.insertAdjacentHTML("beforeend", pendingHtml);
  }
  messageBox.scrollTop = messageBox.scrollHeight;
}

async function toggleSelectedMode() {
  if (!selectedChatDetail) return;
  const current = selectedChatDetail.summary.mode || "auto";
  const nextMode = current === "manual" ? "auto" : "manual";
  await api(`/api/chat/conversations/${encodeURIComponent(selectedChatId)}/mode`, {
    method: "PUT",
    body: JSON.stringify({ mode: nextMode }),
  });
  setMessage(messages.chat, nextMode === "manual" ? "已切到人工接管。" : "已恢复 AI 自动。", "success");
  await loadChatConversations();
}

async function sendManualText(event) {
  event.preventDefault();
  if (!selectedChatId) return;
  const input = document.querySelector("#manual-message");
  const content = input.value.trim();
  if (!content) {
    setMessage(messages.chat, "请输入回复内容。", "warning");
    return;
  }
  await api(`/api/chat/conversations/${encodeURIComponent(selectedChatId)}/send`, {
    method: "POST",
    body: JSON.stringify({ command_type: "text", content }),
  });
  input.value = "";
  setMessage(messages.chat, "已加入发送队列，并切到人工接管。", "success");
  await loadChatDetail(selectedChatId);
}

async function sendManualImage(event) {
  event.preventDefault();
  if (!selectedChatId) return;
  const imageUrl = document.querySelector("#manual-image-url").value.trim();
  const imageWidth = Number(document.querySelector("#manual-image-width").value || 800);
  const imageHeight = Number(document.querySelector("#manual-image-height").value || 600);
  if (!imageUrl) {
    setMessage(messages.chat, "请输入图片 URL。", "warning");
    return;
  }
  await api(`/api/chat/conversations/${encodeURIComponent(selectedChatId)}/send`, {
    method: "POST",
    body: JSON.stringify({
      command_type: "image",
      image_url: imageUrl,
      image_width: imageWidth,
      image_height: imageHeight,
    }),
  });
  document.querySelector("#manual-image-url").value = "";
  setMessage(messages.chat, "图片已加入发送队列。", "success");
  await loadChatDetail(selectedChatId);
}

function fieldControl(field) {
  const id = `config-${field.key}`;
  const value = escapeHtml(field.value || "");
  const min = field.min ? ` min="${escapeHtml(field.min)}"` : "";
  if (field.type === "textarea") {
    return `<textarea id="${id}" data-key="${escapeHtml(field.key)}" rows="4" placeholder="${field.has_value ? "已配置，留空保留" : ""}">${value}</textarea>`;
  }
  if (field.type === "select") {
    const options = (field.options || []).map((option) => {
      const selected = option === field.value ? "selected" : "";
      return `<option value="${escapeHtml(option)}" ${selected}>${escapeHtml(option)}</option>`;
    });
    return `<select id="${id}" data-key="${escapeHtml(field.key)}">${options.join("")}</select>`;
  }
  const type = field.type === "password" ? "password" : field.type === "number" ? "number" : "text";
  const placeholder = field.secret && field.has_value ? "已配置，留空保留" : "";
  return `<input id="${id}" data-key="${escapeHtml(field.key)}" type="${type}" value="${value}" placeholder="${placeholder}"${min}>`;
}

function configFieldHtml(field) {
  return `
    <label class="config-field">
      <span>${escapeHtml(field.label)}${field.required ? " *" : ""}</span>
      ${fieldControl(field)}
      <small>${escapeHtml(field.description)}</small>
    </label>
  `;
}

function configSectionHtml(section) {
  return `
    <section class="config-section" aria-labelledby="config-section-${escapeHtml(section.key)}">
      <div class="config-section-heading">
        <h3 id="config-section-${escapeHtml(section.key)}">${escapeHtml(section.title)}</h3>
        <p class="muted compact-note">${escapeHtml(section.description || "")}</p>
      </div>
      <div class="config-section-grid">
        ${(section.fields || []).map(configFieldHtml).join("")}
      </div>
    </section>
  `;
}

async function loadConfig() {
  const data = await api("/api/config");
  const form = document.querySelector("#config-form");
  const sections = data.sections?.length
    ? data.sections
    : [{ key: "runtime", title: "运行配置", description: "", fields: data.fields || [] }];
  form.innerHTML = sections.map(configSectionHtml).join("");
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

function defaultRule() {
  return {
    id: crypto.randomUUID(),
    name: "新规则",
    enabled: true,
    priority: 100,
    item_id: "",
    keywords: [],
    match_type: "contains",
    action: "fixed_reply",
    intent: "default",
    reply_text: "",
    guidance: "",
    image_url: "",
    image_width: 800,
    image_height: 600,
    stop_after_match: true,
  };
}

function renderRuleList() {
  const target = document.querySelector("#rule-list");
  if (!keywordRules.length) {
    target.className = "rule-list empty-state";
    target.textContent = "暂无规则";
    document.querySelector("#delete-rule").disabled = true;
    return;
  }
  target.className = "rule-list";
  target.innerHTML = keywordRules.map((rule) => `
    <button class="rule-card ${rule.id === selectedRuleId ? "active" : ""}" type="button" data-rule-id="${escapeHtml(rule.id)}">
      <strong>${escapeHtml(rule.name)}</strong>
      <small>${rule.enabled ? "启用" : "停用"} · ${escapeHtml(rule.action)} · 优先级 ${escapeHtml(rule.priority)}</small>
      <small>${escapeHtml((rule.keywords || []).join(" / ") || "未配置关键词")}</small>
    </button>
  `).join("");
  target.querySelectorAll(".rule-card").forEach((button) => {
    button.addEventListener("click", () => {
      syncRuleFromEditor();
      selectedRuleId = button.dataset.ruleId;
      renderRuleEditor();
      renderRuleList();
    });
  });
}

function currentRule() {
  return keywordRules.find((rule) => rule.id === selectedRuleId) || null;
}

function renderRuleEditor() {
  const rule = currentRule();
  const disabled = !rule;
  const fields = [
    "#rule-name",
    "#rule-enabled",
    "#rule-priority",
    "#rule-item-id",
    "#rule-keywords",
    "#rule-match-type",
    "#rule-action",
    "#rule-intent",
    "#rule-reply-text",
    "#rule-guidance",
    "#rule-image-url",
    "#rule-image-width",
    "#rule-image-height",
  ];
  fields.forEach((selector) => { document.querySelector(selector).disabled = disabled; });
  document.querySelector("#delete-rule").disabled = disabled;
  if (!rule) {
    fields.forEach((selector) => { document.querySelector(selector).value = ""; });
    return;
  }
  document.querySelector("#rule-name").value = rule.name || "";
  document.querySelector("#rule-enabled").value = String(Boolean(rule.enabled));
  document.querySelector("#rule-priority").value = rule.priority || 100;
  document.querySelector("#rule-item-id").value = rule.item_id || "";
  document.querySelector("#rule-keywords").value = (rule.keywords || []).join("\n");
  document.querySelector("#rule-match-type").value = rule.match_type || "contains";
  document.querySelector("#rule-action").value = rule.action || "fixed_reply";
  document.querySelector("#rule-intent").value = rule.intent || "default";
  document.querySelector("#rule-reply-text").value = rule.reply_text || "";
  document.querySelector("#rule-guidance").value = rule.guidance || "";
  document.querySelector("#rule-image-url").value = rule.image_url || "";
  document.querySelector("#rule-image-width").value = rule.image_width || 800;
  document.querySelector("#rule-image-height").value = rule.image_height || 600;
}

function syncRuleFromEditor() {
  const rule = currentRule();
  if (!rule) return;
  rule.name = document.querySelector("#rule-name").value.trim() || "未命名规则";
  rule.enabled = document.querySelector("#rule-enabled").value === "true";
  rule.priority = Number(document.querySelector("#rule-priority").value || 100);
  rule.item_id = document.querySelector("#rule-item-id").value.trim();
  rule.keywords = document.querySelector("#rule-keywords").value.split(/\n|,|，/).map((item) => item.trim()).filter(Boolean);
  rule.match_type = document.querySelector("#rule-match-type").value;
  rule.action = document.querySelector("#rule-action").value;
  rule.intent = document.querySelector("#rule-intent").value;
  rule.reply_text = document.querySelector("#rule-reply-text").value.trim();
  rule.guidance = document.querySelector("#rule-guidance").value.trim();
  rule.image_url = document.querySelector("#rule-image-url").value.trim();
  rule.image_width = Number(document.querySelector("#rule-image-width").value || 800);
  rule.image_height = Number(document.querySelector("#rule-image-height").value || 600);
}

async function loadRules() {
  const data = await api("/api/keyword-rules");
  keywordRules = data.rules || [];
  if (!selectedRuleId && keywordRules.length) {
    selectedRuleId = keywordRules[0].id;
  }
  if (selectedRuleId && !keywordRules.some((rule) => rule.id === selectedRuleId)) {
    selectedRuleId = keywordRules[0]?.id || "";
  }
  renderRuleList();
  renderRuleEditor();
}

async function saveRules() {
  syncRuleFromEditor();
  const data = await api("/api/keyword-rules", {
    method: "PUT",
    body: JSON.stringify({ rules: keywordRules }),
  });
  keywordRules = data.rules || [];
  setMessage(messages.rules, "规则已保存，机器人会自动读取。", "success");
  renderRuleList();
  renderRuleEditor();
}

function addRule() {
  syncRuleFromEditor();
  const rule = defaultRule();
  keywordRules.push(rule);
  selectedRuleId = rule.id;
  renderRuleList();
  renderRuleEditor();
}

function deleteRule() {
  if (!selectedRuleId) return;
  keywordRules = keywordRules.filter((rule) => rule.id !== selectedRuleId);
  selectedRuleId = keywordRules[0]?.id || "";
  renderRuleList();
  renderRuleEditor();
  setMessage(messages.rules, "已删除，保存后生效。", "warning");
}

function emptyProductProfile() {
  const localId = `local-${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return {
    _local_id: localId,
    _draft: true,
    item_id: "",
    title: "新商品",
    enabled: true,
    allow_bargain: false,
    allow_free_shipping: false,
    selling_points: "",
    condition_notes: "",
    price_guidance: "",
    tech_guidance: "",
    fulfillment_guidance: "",
    aftersale_guidance: "",
    risk_notes: "",
    faq: "",
    extra_prompt: "",
  };
}

function productKey(profile) {
  return profile?.item_id || profile?._local_id || "";
}

function currentProductProfile() {
  return productProfiles.find((profile) => productKey(profile) === selectedProductItemId) || null;
}

function productCatalogRecord(itemId) {
  return productCatalog.find((product) => product.item_id === itemId) || null;
}

function productListRows() {
  const seen = new Set();
  const rows = productCatalog.map((product) => {
    const profile = productProfiles.find((item) => item.item_id === product.item_id) || null;
    seen.add(product.item_id);
    return {
      key: product.item_id,
      item_id: product.item_id,
      title: profile?.title || product.title || product.item_id,
      has_profile: Boolean(product.has_profile || (profile && !profile._draft)),
      profile_enabled: profile ? Boolean(profile.enabled) : Boolean(product.profile_enabled),
      updated_at: profile?.updated_at || product.profile_updated_at || product.last_updated || "",
      source: product.source || "unknown",
      conversation_count: product.conversation_count || 0,
      message_count: product.message_count || 0,
      latest_message_at: product.latest_message_at || "",
      is_draft: Boolean(profile?._draft),
    };
  });

  productProfiles.forEach((profile) => {
    const key = productKey(profile);
    if (!key || seen.has(profile.item_id)) {
      return;
    }
    seen.add(key);
    rows.push({
      key,
      item_id: profile.item_id || "",
      title: profile.title || profile.item_id || "新商品",
      has_profile: !profile._draft,
      profile_enabled: Boolean(profile.enabled),
      updated_at: profile.updated_at || "",
      source: profile._draft ? "draft" : "profile",
      conversation_count: 0,
      message_count: 0,
      latest_message_at: "",
      is_draft: Boolean(profile._draft),
    });
  });
  return rows;
}

function productStatusText(row) {
  if (row.is_draft) return "草稿";
  if (row.has_profile) return row.profile_enabled ? "话术启用" : "话术停用";
  return "待配置";
}

function renderKnownProductOptions() {
  const datalist = document.querySelector("#known-product-options");
  if (!datalist) return;
  datalist.innerHTML = productCatalog.map((product) => `
    <option value="${escapeHtml(product.item_id)}">${escapeHtml(product.title || product.item_id)}</option>
  `).join("");
}

function renderProductList() {
  const target = document.querySelector("#product-list");
  const rows = productListRows();
  if (!rows.length) {
    target.className = "product-list empty-state";
    target.textContent = "暂无商品。机器人收到买家消息后会自动同步商品，也可以手动新增。";
    document.querySelector("#delete-product-profile").disabled = true;
    return;
  }
  target.className = "product-list";
  target.innerHTML = rows.map((row) => `
    <button class="product-card ${row.key === selectedProductItemId ? "active" : ""}" type="button" data-product-key="${escapeHtml(row.key)}">
      <strong>${escapeHtml(row.title || "未命名商品")}</strong>
      <small>${productStatusText(row)} · ${escapeHtml(row.item_id || "未设置商品ID")}</small>
      <small>${row.conversation_count ? `${row.conversation_count} 个会话 · ` : ""}${escapeHtml(row.latest_message_at || row.updated_at || row.source || "未保存")}</small>
    </button>
  `).join("");
  target.querySelectorAll(".product-card").forEach((button) => {
    button.addEventListener("click", () => selectProductProfile(button.dataset.productKey)
      .catch((error) => setMessage(messages.products, error.message, "error")));
  });
}

async function ensureProductDraft(productItemId, silent = false) {
  if (!productItemId || currentProductProfile()) {
    return;
  }
  const product = productCatalogRecord(productItemId);
  if (!product) {
    return;
  }
  const data = await api(`/api/product-profiles/draft?item_id=${encodeURIComponent(product.item_id)}&title=${encodeURIComponent(product.title || "")}`);
  const draft = data.profile || emptyProductProfile();
  draft._draft = true;
  draft._from_catalog = true;
  productProfiles.push(draft);
  selectedProductItemId = productKey(draft);
  if (!silent) {
    setMessage(messages.products, "已按默认模板生成该商品草稿，保存后生效。", "success");
  }
}

async function selectProductProfile(productItemId) {
  syncProductProfileFromEditor();
  selectedProductItemId = productItemId;
  await ensureProductDraft(productItemId);
  renderProductEditor();
  renderProductList();
}

function renderProductEditor() {
  const profile = currentProductProfile();
  const disabled = !profile;
  const fields = [
    "#product-item-id",
    "#product-title",
    "#product-enabled",
    "#product-allow-bargain",
    "#product-allow-free-shipping",
    "#product-selling-points",
    "#product-condition-notes",
    "#product-price-guidance",
    "#product-tech-guidance",
    "#product-fulfillment-guidance",
    "#product-aftersale-guidance",
    "#product-risk-notes",
    "#product-faq",
    "#product-extra-prompt",
  ];
  fields.forEach((selector) => { document.querySelector(selector).disabled = disabled; });
  document.querySelector("#draft-product-profile").disabled = disabled;
  document.querySelector("#save-product-profile").disabled = disabled;
  document.querySelector("#delete-product-profile").disabled = disabled || (!profile.item_id && !profile._draft);
  if (!profile) {
    fields.forEach((selector) => { document.querySelector(selector).value = ""; });
    return;
  }
  document.querySelector("#product-item-id").value = profile.item_id || "";
  document.querySelector("#product-title").value = profile.title || "";
  document.querySelector("#product-enabled").value = String(Boolean(profile.enabled));
  document.querySelector("#product-allow-bargain").value = String(Boolean(profile.allow_bargain));
  document.querySelector("#product-allow-free-shipping").value = String(Boolean(profile.allow_free_shipping));
  document.querySelector("#product-selling-points").value = profile.selling_points || "";
  document.querySelector("#product-condition-notes").value = profile.condition_notes || "";
  document.querySelector("#product-price-guidance").value = profile.price_guidance || "";
  document.querySelector("#product-tech-guidance").value = profile.tech_guidance || "";
  document.querySelector("#product-fulfillment-guidance").value = profile.fulfillment_guidance || "";
  document.querySelector("#product-aftersale-guidance").value = profile.aftersale_guidance || "";
  document.querySelector("#product-risk-notes").value = profile.risk_notes || "";
  document.querySelector("#product-faq").value = profile.faq || "";
  document.querySelector("#product-extra-prompt").value = profile.extra_prompt || "";
}

function syncProductProfileFromEditor() {
  const profile = currentProductProfile();
  if (!profile) return;
  const previousKey = productKey(profile);
  profile.item_id = document.querySelector("#product-item-id").value.trim();
  profile.title = document.querySelector("#product-title").value.trim() || profile.item_id || "未命名商品";
  profile.enabled = document.querySelector("#product-enabled").value === "true";
  profile.allow_bargain = document.querySelector("#product-allow-bargain").value === "true";
  profile.allow_free_shipping = document.querySelector("#product-allow-free-shipping").value === "true";
  profile.selling_points = document.querySelector("#product-selling-points").value.trim();
  profile.condition_notes = document.querySelector("#product-condition-notes").value.trim();
  profile.price_guidance = document.querySelector("#product-price-guidance").value.trim();
  profile.tech_guidance = document.querySelector("#product-tech-guidance").value.trim();
  profile.fulfillment_guidance = document.querySelector("#product-fulfillment-guidance").value.trim();
  profile.aftersale_guidance = document.querySelector("#product-aftersale-guidance").value.trim();
  profile.risk_notes = document.querySelector("#product-risk-notes").value.trim();
  profile.faq = document.querySelector("#product-faq").value.trim();
  profile.extra_prompt = document.querySelector("#product-extra-prompt").value.trim();
  if (previousKey === selectedProductItemId && productKey(profile) !== selectedProductItemId) {
    selectedProductItemId = productKey(profile);
  }
}

async function loadProductProfiles() {
  const [profileData, catalogData] = await Promise.all([
    api("/api/product-profiles"),
    api("/api/products/catalog?limit=200"),
  ]);
  productProfiles = (profileData.profiles || []).map((profile) => ({ ...profile, _saved: true }));
  productCatalog = catalogData.products || [];
  renderKnownProductOptions();

  const rows = productListRows();
  if (!selectedProductItemId && rows.length) {
    selectedProductItemId = rows[0].key;
  }
  if (selectedProductItemId && !rows.some((row) => row.key === selectedProductItemId)) {
    selectedProductItemId = rows[0]?.key || "";
  }
  if (selectedProductItemId) {
    await ensureProductDraft(selectedProductItemId, true);
  }
  renderProductList();
  renderProductEditor();
}

async function addProductProfile() {
  syncProductProfileFromEditor();
  const profile = emptyProductProfile();
  productProfiles.push(profile);
  selectedProductItemId = productKey(profile);
  renderProductList();
  renderProductEditor();
}

async function draftProductProfile() {
  const profile = currentProductProfile();
  if (!profile) return;
  const itemId = document.querySelector("#product-item-id").value.trim();
  const title = document.querySelector("#product-title").value.trim();
  const data = await api(`/api/product-profiles/draft?item_id=${encodeURIComponent(itemId)}&title=${encodeURIComponent(title)}`);
  const draft = data.profile || emptyProductProfile();
  const localId = profile._local_id;
  Object.assign(profile, draft);
  profile._local_id = localId || profile._local_id;
  profile._draft = true;
  selectedProductItemId = productKey(profile);
  renderProductList();
  renderProductEditor();
  setMessage(messages.products, "已按默认模板生成草稿，保存后生效。", "success");
}

async function saveProductProfile() {
  syncProductProfileFromEditor();
  const profile = currentProductProfile();
  if (!profile || !profile.item_id) {
    setMessage(messages.products, "请先填写商品 ID。", "warning");
    return;
  }
  const data = await api("/api/product-profiles", {
    method: "PUT",
    body: JSON.stringify({ profile }),
  });
  selectedProductItemId = data.profile.item_id;
  setMessage(messages.products, "商品话术已保存，机器人会自动按商品 ID 读取。", "success");
  await loadProductProfiles();
}

async function deleteProductProfile() {
  const profile = currentProductProfile();
  if (!profile) return;
  if (profile._draft || !profile._saved) {
    productProfiles = productProfiles.filter((item) => item !== profile);
    selectedProductItemId = "";
    renderProductList();
    renderProductEditor();
    setMessage(messages.products, "已丢弃未保存草稿。", "warning");
    return;
  }
  if (!profile.item_id) return;
  await api(`/api/product-profiles/${encodeURIComponent(profile.item_id)}`, {
    method: "DELETE",
    body: "{}",
  });
  selectedProductItemId = "";
  setMessage(messages.products, "商品话术已删除。", "success");
  await loadProductProfiles();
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
    target.textContent = "暂无会话记忆。";
    return;
  }
  target.className = "memory-results";
  const selectedChat = selectedMemory?.summary?.chat_id || "";
  target.innerHTML = rows.map((row) => `
    <button class="memory-result ${row.chat_id === selectedChat ? "active" : ""}" type="button" data-chat-id="${escapeHtml(row.chat_id)}">
      <strong>${escapeHtml(row.chat_id)}</strong>
      <span>${row.message_count} 条消息 · ${row.bargain_count || 0} 次议价 · ${escapeHtml(row.latest_message_at || "-")}</span>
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
    setMessage(messages.memory, "请先从列表选择会话，或输入 chat_id。", "warning");
    return;
  }
  document.querySelector("#memory-chat-id").value = cleanChatId;
  const detail = await api(`/api/memory/conversations/${encodeURIComponent(cleanChatId)}`);
  renderMemorySummary(detail);
  document.querySelectorAll(".memory-result").forEach((button) => {
    button.classList.toggle("active", button.dataset.chatId === cleanChatId);
  });
  setMessage(messages.memory, "已加载会话记忆。", "success");
}

async function searchMemory() {
  const query = document.querySelector("#memory-search-input").value.trim();
  const data = await api(`/api/memory/conversations?query=${encodeURIComponent(query)}&limit=80`);
  renderMemoryResults(data.conversations || []);
  setMessage(
    messages.memory,
    query ? `找到 ${data.conversations.length} 个会话。` : `已加载 ${data.conversations.length} 个最近会话。`,
    data.conversations.length ? "success" : "warning"
  );
}

async function loadMemoryAudit() {
  const data = await api("/api/memory/audit?limit=20");
  renderMemoryAudit(data.events || []);
}

async function loadMemoryConversations() {
  const data = await api("/api/memory/conversations?limit=80");
  renderMemoryResults(data.conversations || []);
  return data.conversations || [];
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
  document.querySelector("#memory-chat-id").value = "";
  await Promise.all([loadMemoryAudit(), loadMemoryConversations().catch(() => {})]);
  setMessage(messages.memory, `已清除 ${result.deleted_messages} 条消息和 ${result.deleted_bargain_counts} 条议价记录。`, "success");
}

async function loadMemoryView() {
  await Promise.all([loadMemoryAudit(), loadMemoryConversations()]);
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
    await Promise.all([loadStatus(), loadConfig(), loadPrompts(), loadRules(), loadProductProfiles(), loadChatConversations()]);
    setInterval(() => {
      loadStatus().catch(() => {});
      if (currentView === "chat") {
        loadChatConversations().catch(() => {});
      }
    }, 5000);
  } catch (error) {
    setMessage(messages.chat, error.message, "error");
  }
}

document.querySelector("#refresh-chat").addEventListener("click", () => loadChatConversations().catch((error) => setMessage(messages.chat, error.message, "error")));
document.querySelector("#toggle-mode").addEventListener("click", () => toggleSelectedMode().catch((error) => setMessage(messages.chat, error.message, "error")));
document.querySelector("#manual-send-form").addEventListener("submit", (event) => sendManualText(event).catch((error) => setMessage(messages.chat, error.message, "error")));
document.querySelector("#image-send-form").addEventListener("submit", (event) => sendManualImage(event).catch((error) => setMessage(messages.chat, error.message, "error")));
document.querySelector("#add-rule").addEventListener("click", addRule);
document.querySelector("#delete-rule").addEventListener("click", deleteRule);
document.querySelector("#save-rules").addEventListener("click", () => saveRules().catch((error) => setMessage(messages.rules, error.message, "error")));
document.querySelectorAll(".rule-editor input, .rule-editor textarea, .rule-editor select").forEach((input) => {
  input.addEventListener("input", () => {
    syncRuleFromEditor();
    renderRuleList();
  });
});
document.querySelector("#add-product-profile").addEventListener("click", () => addProductProfile().catch((error) => setMessage(messages.products, error.message, "error")));
document.querySelector("#draft-product-profile").addEventListener("click", () => draftProductProfile().catch((error) => setMessage(messages.products, error.message, "error")));
document.querySelector("#save-product-profile").addEventListener("click", () => saveProductProfile().catch((error) => setMessage(messages.products, error.message, "error")));
document.querySelector("#delete-product-profile").addEventListener("click", () => deleteProductProfile().catch((error) => setMessage(messages.products, error.message, "error")));
document.querySelectorAll(".product-editor input, .product-editor textarea, .product-editor select").forEach((input) => {
  input.addEventListener("input", () => {
    syncProductProfileFromEditor();
    renderProductList();
  });
});
document.querySelector("#save-config").addEventListener("click", () => saveConfig().catch((error) => setMessage(messages.config, error.message, "error")));
document.querySelector("#prompt-select").addEventListener("change", (event) => loadPrompt(event.target.value).catch((error) => setMessage(messages.prompt, error.message, "error")));
document.querySelector("#save-prompt").addEventListener("click", () => savePrompt().catch((error) => setMessage(messages.prompt, error.message, "error")));
document.querySelector("#start-agent").addEventListener("click", () => controlAgent("start").catch((error) => setMessage(messages.chat, error.message, "error")));
document.querySelector("#stop-agent").addEventListener("click", () => controlAgent("stop").catch((error) => setMessage(messages.chat, error.message, "error")));
document.querySelector("#restart-agent").addEventListener("click", () => controlAgent("restart").catch((error) => setMessage(messages.chat, error.message, "error")));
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

wireImageUpload(
  "#chat-upload-zone",
  "#chat-image-file",
  async (data) => {
    document.querySelector("#manual-image-url").value = data.url;
    document.querySelector("#manual-image-width").value = data.width || 800;
    document.querySelector("#manual-image-height").value = data.height || 600;
    setMessage(messages.chat, uploadNotice(data), data.public_url ? "success" : "warning");
  },
  (error) => setMessage(messages.chat, error.message, "error"),
  () => {
    if (selectedChatId) {
      return true;
    }
    setMessage(messages.chat, "请先选择会话。", "warning");
    return false;
  }
);

wireImageUpload(
  "#rule-upload-zone",
  "#rule-image-file",
  async (data) => {
    document.querySelector("#rule-image-url").value = data.url;
    document.querySelector("#rule-image-width").value = data.width || 800;
    document.querySelector("#rule-image-height").value = data.height || 600;
    syncRuleFromEditor();
    renderRuleList();
    setMessage(messages.rules, uploadNotice(data), data.public_url ? "success" : "warning");
  },
  (error) => setMessage(messages.rules, error.message, "error"),
  () => {
    if (currentRule()) {
      return true;
    }
    setMessage(messages.rules, "请先新增或选择一条规则。", "warning");
    return false;
  }
);

init();
