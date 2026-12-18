"use strict";

const INJECTION_FILES = [
  "shared/site-policy.js",
  "shared/message-text.js",
  "shared/context-memory.js",
  "data/qa-config.js",
  "data/deployment-config.js",
  "shared/qa-engine.js",
  "content/content.js",
];

const ui = {
  siteLabel: document.getElementById("siteLabel"),
  runState: document.getElementById("runState"),
  platform: document.getElementById("platform"),
  game: document.getElementById("game"),
  enableSite: document.getElementById("enableSite"),
  recheck: document.getElementById("recheck"),
  contextState: document.getElementById("contextState"),
  resultTitle: document.getElementById("resultTitle"),
  resultSummary: document.getElementById("resultSummary"),
  frontlineCard: document.getElementById("frontlineCard"),
  frontlineBrief: document.getElementById("frontlineBrief"),
  countA: document.getElementById("countA"),
  countB: document.getElementById("countB"),
  countC: document.getElementById("countC"),
  contextCard: document.getElementById("contextCard"),
  customerMessages: document.getElementById("customerMessages"),
  imageOcr: document.getElementById("imageOcr"),
  issueCount: document.getElementById("issueCount"),
  issues: document.getElementById("issues"),
  footerStatus: document.getElementById("footerStatus"),
};

const sitePolicy = globalThis.QASitePolicy;

const state = {
  tab: null,
  origin: "",
  siteKey: "",
  latestResult: null,
  contextMessageCount: 0,
  customerMessages: [],
  customerImages: [],
  modelStatus: "disabled",
  contextSignature: "",
  conversationKey: "",
  agentIdentity: {},
  pageProfile: {},
};

function inferPlatform(url) {
  const platform = sitePolicy?.getPlatformForUrl(url);
  if (platform) return platform;
  try {
    const hostname = new URL(url).hostname;
    if (/qiyu|qiyukf/i.test(hostname)) return "qiyu";
    if (/udesk|ud\./i.test(hostname)) return "ud";
  } catch {
    // Default below.
  }
  return "ud";
}

function setActiveTabState(text, active = false) {
  ui.runState.textContent = text;
  ui.runState.classList.toggle("active", active);
}

function clearNode(node) {
  node.replaceChildren();
}

function resetViewForTabSwitch() {
  state.latestResult = null;
  state.contextMessageCount = 0;
  state.customerMessages = [];
  state.customerImages = [];
  state.contextSignature = "";
  state.conversationKey = "";
  state.agentIdentity = {};
  state.pageProfile = {};
  clearNode(ui.customerMessages);
  clearNode(ui.imageOcr);
  ui.imageOcr.hidden = true;
  ui.contextCard.hidden = true;
  ui.frontlineCard.hidden = true;
  clearNode(ui.frontlineBrief);
  renderResult(null);
}

function renderCustomerContext(messages, images, contextSignature = "") {
  const previousSignature = state.contextSignature;
  state.contextSignature =
    contextSignature ||
    JSON.stringify({
      messages: Array.isArray(messages) ? messages.slice(-6) : [],
      images: Array.isArray(images) ? images.slice(-3) : [],
    });
  const contextChanged = Boolean(
    previousSignature && previousSignature !== state.contextSignature,
  );
  state.customerMessages = Array.isArray(messages) ? messages.slice(-6) : [];
  state.customerImages = Array.isArray(images) ? images.slice(-3) : [];
  ui.customerMessages.replaceChildren();
  for (const message of state.customerMessages) {
    const row = document.createElement("div");
    row.className = "customer-message";
    const role = document.createElement("span");
    role.className = "customer-role";
    role.textContent = "顾客";
    const text = document.createElement("span");
    text.className = "customer-text";
    text.textContent =
      message.text ||
      `发送了 ${message.images?.length || 0} 张图片`;
    row.append(role, text);
    ui.customerMessages.appendChild(row);
  }
  const imageLines = state.customerImages.map((image) => {
    if (image.status === "pending") {
      return "图片：识别中...";
    }
    if (image.status !== "ready") {
      const reason = String(image.error || "").trim().slice(0, 80);
      return `图片：识别失败${reason ? `（${reason}）` : ""}，请客服确认图片内容`;
    }
    return [
      image.text ? `识别文字：${image.text.slice(0, 500)}` : "识别文字：无",
      image.playerIds?.length ? `UID/账号：${image.playerIds.join("、")}` : "",
      image.orderNumbers?.length
        ? `订单号：${image.orderNumbers.join("、")}`
        : "",
      image.amounts?.length ? `金额：${image.amounts.join("、")}` : "",
      image.detectedProjects?.length
        ? `项目线索：${image.detectedProjects.join("、")}`
        : "",
    ]
      .filter(Boolean)
      .join("\n");
  });
  ui.imageOcr.hidden = imageLines.length === 0;
  ui.imageOcr.textContent = imageLines.join("\n\n");
  ui.contextCard.hidden =
    !state.customerMessages.length && !state.customerImages.length;
  if (contextChanged) {
    state.latestResult = null;
    renderResult(null);
  }
  return contextChanged;
}

function renderResult(result) {
  state.latestResult = result || null;
  const counts = result?.counts || { A: 0, B: 0, C: 0 };
  ui.countA.textContent = counts.A;
  ui.countB.textContent = counts.B;
  ui.countC.textContent = counts.C;

  if (!result?.text) {
    ui.resultTitle.textContent = state.customerMessages.length
      ? "等待客服输入草稿"
      : "等待顾客消息";
    ui.resultSummary.textContent = state.customerMessages.length
      ? "当前仅做质检监控；顾客消息只作为判定证据，草稿提醒不计入已发送问题。"
      : "请打开 UD 或七鱼的顾客对话。";
  } else if (state.modelStatus === "checking") {
    ui.resultTitle.textContent = "正在检查草稿";
    ui.resultSummary.textContent = "规则检查已完成，正在检查草稿和顾客证据。";
  } else if (result.action === "block") {
    ui.resultTitle.textContent = "发现红线风险";
    ui.resultSummary.textContent = "建议修改后再发送。";
  } else if (result.action === "confirm") {
    ui.resultTitle.textContent = "需要人工确认";
    ui.resultSummary.textContent = "请核对风险项后发送。";
  } else if (result.action === "suggest") {
    ui.resultTitle.textContent = "建议修改";
    ui.resultSummary.textContent = "可以发送，但建议先处理下列问题。";
  } else {
    ui.resultTitle.textContent = "当前回复可发送";
    ui.resultSummary.textContent = "未命中明确质检风险。";
  }

  clearNode(ui.issues);
  const issues = result?.issues || [];
  ui.issueCount.textContent = `${issues.length} 项`;
  if (!issues.length) {
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = "当前没有需要提醒的内容。";
    ui.issues.appendChild(empty);
    return;
  }
  for (const issue of issues) {
    const card = document.createElement("article");
    card.className = "issue";
    card.dataset.level = issue.level;
    const title = document.createElement("strong");
    title.textContent = `${issue.level}类 · ${issue.name}`;
    const message = document.createElement("p");
    message.textContent = issue.message;
    card.append(title, message);
    if (issue.evidence) {
      const evidence = document.createElement("small");
      evidence.textContent = `命中：${issue.evidence}`;
      card.appendChild(evidence);
    }
    ui.issues.appendChild(card);
  }
}

async function getActiveTab() {
  const [tab] = await chrome.tabs.query({
    active: true,
    currentWindow: true,
  });
  return tab;
}

async function loadFrontlineBrief() {
  const projectMap = { chaoneng: "egg_duck", yilu: "speed_rush" };
  const project = projectMap[ui.game.value] || "all";
  try {
    const response = await chrome.runtime.sendMessage({
      type: "QA_FRONTLINE_BRIEF",
      input: { project },
    });
    const issues = Array.isArray(response?.top_issues)
      ? response.top_issues
      : [];
    ui.frontlineBrief.replaceChildren();
    if (!response?.ok || !issues.length) {
      ui.frontlineCard.hidden = true;
      return;
    }
    const scope = document.createElement("div");
    scope.textContent = `${response.date || "今日"} · ${
      response.scope || "真实买家反馈"
    }`;
    ui.frontlineBrief.appendChild(scope);
    issues.slice(0, 3).forEach((issue, index) => {
      const card = document.createElement("div");
      card.className = "frontline-item";
      const title = document.createElement("strong");
      title.textContent = `${index + 1}. ${
        issue.project_name || issue.project
      }｜${issue.title}（${issue.sessions || 0}）`;
      const signal = document.createElement("div");
      signal.textContent = `买家信号：${issue.signal || "集中咨询"}`;
      const action = document.createElement("small");
      action.textContent = issue.approved_answer
        ? `已确认口径：${issue.approved_answer.answer}`
        : "处理提示：知识库暂无已确认口径时不要自行承诺。";
      card.append(title, signal, action);
      ui.frontlineBrief.appendChild(card);
    });
    ui.frontlineCard.hidden = false;
  } catch {
    ui.frontlineCard.hidden = true;
  }
}

async function syncActiveTab() {
  const nextTab = await getActiveTab();
  if (state.tab?.id && nextTab?.id && state.tab.id !== nextTab.id) {
    resetViewForTabSwitch();
  }
  state.tab = nextTab;
  try {
    state.origin = new URL(state.tab.url).origin;
    state.siteKey = `site:${state.origin}`;
  } catch {
    state.origin = "";
    state.siteKey = "";
  }
  ui.siteLabel.textContent = state.origin || "当前页面不支持";
  ui.platform.value = inferPlatform(state.tab?.url || "");
  if (!state.siteKey || !sitePolicy?.isSupportedUrl(state.tab?.url || "")) {
    ui.enableSite.disabled = true;
    ui.recheck.disabled = true;
    setActiveTabState("未连接");
    ui.contextState.textContent = "插件仅在 UD 和七鱼工作台显示。";
    ui.footerStatus.textContent = "当前页面不在支持范围";
    return;
  }
  ui.enableSite.disabled = false;
  ui.recheck.disabled = false;
  const stored = await chrome.storage.local.get(state.siteKey);
  const settings = stored[state.siteKey];
  if (settings) {
    ui.platform.value = settings.platform || ui.platform.value;
    ui.game.value = settings.game || "auto";
    setActiveTabState(
      settings.enabled ? "已连接" : "已停用",
      Boolean(settings.enabled),
    );
  } else {
    setActiveTabState("已连接", true);
  }
  try {
    const current = await chrome.tabs.sendMessage(state.tab.id, {
      type: "QA_GET_STATE",
    });
    if (current?.ok) {
      state.modelStatus = current.modelStatus || "disabled";
      const contextChanged = renderCustomerContext(
        current.customerMessages,
        current.customerImages,
        current.contextSignature,
      );
      state.conversationKey = current.conversationKey || state.conversationKey;
      state.agentIdentity = current.agentIdentity || state.agentIdentity;
      state.pageProfile = current.pageProfile || state.pageProfile;
      renderResult(contextChanged ? null : current.result);
      state.contextMessageCount =
        current.customerMessages?.length ??
        current.contextMessageCount ??
        0;
    }
  } catch {
    setActiveTabState("待启用");
  }
  ui.contextState.textContent = state.contextMessageCount
    ? `已读取 ${state.contextMessageCount} 条顾客消息`
    : "自动读取顾客聊天区域";
  ui.footerStatus.textContent =
    settings?.enabled === false ? "页面监控已停用" : "页面监控已启用";
  loadFrontlineBrief().catch(() => {});
}

async function enableCurrentSite() {
  if (
    !state.origin ||
    !state.tab?.id ||
    !sitePolicy?.isSupportedUrl(state.tab?.url || "")
  ) {
    throw new Error("无法识别当前页面");
  }
  const settings = {
    enabled: true,
    platform: ui.platform.value,
    game: ui.game.value,
    displayMode: "sidepanel",
    selectorRevision: 5,
    selectors: sitePolicy.getDefaultSelectors(ui.platform.value),
    updatedAt: new Date().toISOString(),
  };
  await chrome.storage.local.set({ [state.siteKey]: settings });
  try {
    await chrome.tabs.sendMessage(state.tab.id, { type: "QA_CONFIG_UPDATE" });
  } catch {
    await chrome.scripting.executeScript({
      target: { tabId: state.tab.id, allFrames: false },
      files: INJECTION_FILES,
    });
  }
  setActiveTabState("已连接", true);
  ui.footerStatus.textContent = "页面监控已启用";
  setTimeout(syncActiveTab, 500);
}

ui.enableSite.addEventListener("click", () => {
  enableCurrentSite().catch((error) => {
    ui.footerStatus.textContent = error.message || "启用失败";
  });
});

ui.game.addEventListener("change", () => {
  loadFrontlineBrief().catch(() => {});
});

ui.recheck.addEventListener("click", async () => {
  try {
    const response = await chrome.tabs.sendMessage(state.tab.id, {
      type: "QA_ANALYZE_NOW",
    });
    if (response?.result) renderResult(response.result);
    setTimeout(syncActiveTab, 900);
  } catch {
    ui.footerStatus.textContent = "请先启用当前页面";
  }
});

chrome.runtime.onMessage.addListener((message) => {
  if (message?.type !== "QA_PAGE_STATE") return;
  const payload = message.payload || {};
  const contextChanged = renderCustomerContext(
    payload.customerMessages,
    payload.customerImages,
    payload.contextSignature,
  );
  state.conversationKey = payload.conversationKey || state.conversationKey;
  state.agentIdentity = payload.agentIdentity || state.agentIdentity;
  state.pageProfile = payload.pageProfile || state.pageProfile;
  renderResult(contextChanged ? null : payload.result);
  state.contextMessageCount =
    payload.customerMessages?.length ?? payload.contextMessageCount ?? 0;
  state.modelStatus = payload.modelStatus || "disabled";
  ui.contextState.textContent = state.contextMessageCount
    ? `已读取 ${state.contextMessageCount} 条顾客消息`
    : "自动读取顾客聊天区域";
  renderResult(state.latestResult);
  setActiveTabState("已连接", true);
});

chrome.tabs.onActivated.addListener(() => {
  syncActiveTab().catch(() => {});
});

chrome.tabs.onUpdated.addListener((_tabId, changeInfo) => {
  if (changeInfo.status === "complete") {
    syncActiveTab().catch(() => {});
  }
});

syncActiveTab().catch((error) => {
  ui.footerStatus.textContent = error.message || "连接页面失败";
});
