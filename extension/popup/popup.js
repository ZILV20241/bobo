"use strict";

const INJECTION_FILES = [
  "shared/site-policy.js",
  "data/qa-config.js",
  "data/deployment-config.js",
  "shared/qa-engine.js",
  "content/content.js",
];

const sitePolicy = globalThis.QASitePolicy;

const ui = {
  siteLabel: document.getElementById("siteLabel"),
  platform: document.getElementById("platform"),
  game: document.getElementById("game"),
  displayMode: document.getElementById("displayMode"),
  contextConversation: document.getElementById("contextConversation"),
  contextCustomer: document.getElementById("contextCustomer"),
  contextAgent: document.getElementById("contextAgent"),
  contextProject: document.getElementById("contextProject"),
  contextBadge: document.getElementById("contextBadge"),
  modelEnabled: document.getElementById("modelEnabled"),
  modelPreset: document.getElementById("modelPreset"),
  modelEndpoint: document.getElementById("modelEndpoint"),
  modelName: document.getElementById("modelName"),
  modelApiKey: document.getElementById("modelApiKey"),
  modelTimeout: document.getElementById("modelTimeout"),
  modelBadge: document.getElementById("modelBadge"),
  modelPrivacy: document.getElementById("modelPrivacy"),
  saveModel: document.getElementById("saveModel"),
  testModel: document.getElementById("testModel"),
  enable: document.getElementById("enable"),
  disable: document.getElementById("disable"),
  status: document.getElementById("status"),
};

let activeTab = null;
let activeOrigin = null;
let siteKey = null;
const semantic = globalThis.QASemantic;
const MODEL_PRESETS = {
  managed: {
    endpoint: "",
    model: "",
    timeoutMs: 8000,
  },
  local: {
    endpoint: "http://127.0.0.1:11434/v1/chat/completions",
    model: "chat",
    timeoutMs: 3500,
  },
};

function setStatus(text, kind = "") {
  ui.status.textContent = text;
  ui.status.dataset.kind = kind;
}

function readModelForm() {
  return semantic.normalizeModelConfig({
    enabled: ui.modelEnabled.checked,
    endpoint: ui.modelEndpoint.value,
    model: ui.modelName.value.trim(),
    apiKey: ui.modelApiKey.value.trim(),
    timeoutMs: Number(ui.modelTimeout.value || 3500),
  });
}

function readSelectors() {
  return {
    conversation: ui.contextConversation.value.trim(),
    customerMessage: ui.contextCustomer.value.trim(),
    agentMessage: ui.contextAgent.value.trim(),
    projectField: ui.contextProject.value.trim(),
  };
}

function setContextBadge(selectors) {
  const configured = Boolean(
    selectors?.customerMessage || selectors?.agentMessage,
  );
  ui.contextBadge.textContent = configured ? "手动配置" : "自动读取";
  ui.contextBadge.dataset.enabled = "true";
}

function setModelBadge(config) {
  ui.modelBadge.textContent = config.enabled ? "已启用" : "未启用";
  ui.modelBadge.dataset.enabled = String(Boolean(config.enabled));
}

function updateModelPrivacy() {
  let local = false;
  try {
    const hostname = new URL(ui.modelEndpoint.value).hostname;
    local = ["127.0.0.1", "localhost", "::1"].includes(hostname);
  } catch {
    local = false;
  }
  ui.modelPrivacy.dataset.risk = local ? "local" : "external";
  ui.modelPrivacy.textContent = local
    ? "本地接口不会把会话发送到外部网络。模型超时或失败时自动回退到规则。"
    : "当前为外部或局域网接口，只会发送脱敏后的最近消息和客服草稿。请先完成数据合规审批。";
}

function applyModelPreset(preset) {
  const value = MODEL_PRESETS[preset];
  if (!value) {
    updateModelPrivacy();
    return;
  }
  ui.modelEndpoint.value = value.endpoint;
  ui.modelName.value = value.model;
  ui.modelTimeout.value = value.timeoutMs;
  updateModelPrivacy();
}

function inferPreset(config) {
  if (!config.endpoint) {
    return "managed";
  }
  try {
    const hostname = new URL(config.endpoint).hostname;
    if (["127.0.0.1", "localhost", "::1"].includes(hostname)) {
      return "local";
    }
  } catch {
    // Keep custom selection.
  }
  return "custom";
}

async function requestEndpointPermission(config) {
  let origin;
  try {
    origin = new URL(config.endpoint).origin;
  } catch {
    throw new Error("模型接口地址格式不正确");
  }
  const granted = await chrome.permissions.request({ origins: [`${origin}/*`] });
  if (!granted) {
    throw new Error("未获得模型接口访问权限");
  }
}

async function loadModelSettings() {
  if (globalThis.QA_DEPLOYMENT_CONFIG?.hideModelSettings) {
    document.getElementById("modelSettings").hidden = true;
  }
  const stored = await chrome.storage.local.get("model:global");
  const config = semantic.normalizeModelConfig(
    globalThis.QA_DEPLOYMENT_CONFIG?.model ||
      stored["model:global"] ||
      {},
  );
  ui.modelEnabled.checked = config.enabled;
  ui.modelPreset.value = inferPreset(config);
  ui.modelEndpoint.value = config.endpoint;
  ui.modelName.value = config.model;
  ui.modelApiKey.value = config.apiKey;
  ui.modelTimeout.value = config.timeoutMs;
  updateModelPrivacy();
  setModelBadge(config);
}

async function saveModelSettings() {
  const config = readModelForm();
  if (config.enabled) {
    await requestEndpointPermission(config);
  }
  await chrome.storage.local.set({ "model:global": config });
  setModelBadge(config);
  setStatus("本地模型配置已保存。", "success");
}

async function testModelSettings() {
  const config = { ...readModelForm(), enabled: true };
  await requestEndpointPermission(config);
  setStatus("正在测试模型，请稍候…");
  const result = await chrome.runtime.sendMessage({
    type: "QA_MODEL_TEST",
    config,
  });
  if (!result?.ok) {
    throw new Error(result?.error || "模型测试失败");
  }
  setStatus(
    `模型可用，耗时 ${result.latencyMs}ms，识别到 ${result.issues.length} 个语义风险。`,
    "success",
  );
}

function inferPlatform(url) {
  const platform = sitePolicy?.getPlatformForUrl(url);
  if (platform) {
    return platform;
  }
  try {
    const hostname = new URL(url).hostname;
    if (/qiyu|qiyukf/i.test(hostname)) {
      return "qiyu";
    }
    if (/udesk|ud\./i.test(hostname)) {
      return "ud";
    }
  } catch {
    // Leave the user-selected default.
  }
  return "ud";
}

async function loadSettings() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  activeTab = tab;
  try {
    activeOrigin = new URL(tab.url).origin;
    siteKey = `site:${activeOrigin}`;
  } catch {
    activeOrigin = null;
    siteKey = null;
  }

  ui.siteLabel.textContent = activeOrigin || "当前页面无法识别";
  if (
    !activeOrigin ||
    activeOrigin === "null" ||
    !sitePolicy?.isSupportedUrl(tab.url || "")
  ) {
    ui.enable.disabled = true;
    ui.disable.disabled = true;
    setStatus("插件仅在 UD 和七鱼工作台显示。", "error");
    return;
  }
  ui.enable.disabled = false;
  ui.disable.disabled = false;

  ui.platform.value = inferPlatform(tab.url);
  const stored = siteKey ? await chrome.storage.local.get(siteKey) : {};
  const settings = siteKey ? stored[siteKey] : null;
  if (settings) {
    ui.platform.value = settings.platform || ui.platform.value;
    ui.game.value = settings.game || "auto";
    ui.displayMode.value = settings.displayMode || "compact";
    const selectors =
      Number(settings.selectorRevision || 0) < 5
        ? sitePolicy.getDefaultSelectors(ui.platform.value)
        : settings.selectors || {};
    ui.contextConversation.value = selectors.conversation || "";
    ui.contextCustomer.value = selectors.customerMessage || "";
    ui.contextAgent.value = selectors.agentMessage || "";
    ui.contextProject.value = selectors.projectField || "";
    setContextBadge(selectors);
    setStatus(settings.enabled ? "当前站点已启用" : "当前站点未启用", settings.enabled ? "success" : "");
  } else {
    const selectors = sitePolicy.getDefaultSelectors(ui.platform.value);
    ui.contextConversation.value = selectors.conversation;
    ui.contextCustomer.value = selectors.customerMessage;
    ui.contextAgent.value = selectors.agentMessage;
    ui.contextProject.value = selectors.projectField;
    setContextBadge(selectors);
    setStatus("当前工作台已自动适配。");
  }
}

async function enableSite() {
  if (!activeTab?.id || !activeOrigin) {
    setStatus("无法识别当前页面。", "error");
    return;
  }

  const defaultSelectors = sitePolicy.getDefaultSelectors(ui.platform.value);
  const configuredSelectors = readSelectors();
  const settings = {
    enabled: true,
    platform: ui.platform.value,
    game: ui.game.value,
    displayMode: ui.displayMode.value,
    selectorRevision: 5,
    selectors: {
      ...defaultSelectors,
      ...Object.fromEntries(
        Object.entries(configuredSelectors).filter(([, value]) => value),
      ),
    },
    updatedAt: new Date().toISOString(),
  };
  await chrome.storage.local.set({ [siteKey]: settings });
  setContextBadge(settings.selectors);

  try {
    await chrome.tabs.sendMessage(activeTab.id, { type: "QA_CONFIG_UPDATE" });
  } catch {
    await chrome.scripting.executeScript({
      target: { tabId: activeTab.id, allFrames: false },
      files: INJECTION_FILES,
    });
  }
  setStatus("已启用。请刷新页面后再次确认显示。", "success");
}

async function disableSite() {
  if (!activeTab?.id || !siteKey) {
    return;
  }
  const stored = await chrome.storage.local.get(siteKey);
  const settings = {
    ...(stored[siteKey] || {}),
    enabled: false,
    platform: ui.platform.value,
    game: ui.game.value,
    displayMode: ui.displayMode.value,
    selectorRevision: 5,
    selectors: readSelectors(),
    updatedAt: new Date().toISOString(),
  };
  await chrome.storage.local.set({ [siteKey]: settings });
  try {
    await chrome.tabs.sendMessage(activeTab.id, { type: "QA_DISABLE" });
  } catch {
    // The content script may not be injected in this tab.
  }
  setStatus("当前站点已停用。", "success");
}

ui.enable.addEventListener("click", () => {
  enableSite().catch((error) => setStatus(error.message || "启用失败", "error"));
});

ui.disable.addEventListener("click", () => {
  disableSite().catch((error) => setStatus(error.message || "停用失败", "error"));
});

ui.modelEnabled.addEventListener("change", () => {
  setModelBadge(readModelForm());
});

ui.modelPreset.addEventListener("change", () => {
  applyModelPreset(ui.modelPreset.value);
  setModelBadge(readModelForm());
});

ui.modelEndpoint.addEventListener("input", () => {
  ui.modelPreset.value = "custom";
  updateModelPrivacy();
});

document.querySelectorAll("[data-pick-role]").forEach((button) => {
  button.addEventListener("click", async () => {
    try {
      if (!activeTab?.id) {
        throw new Error("无法识别当前页面");
      }
      await chrome.tabs.sendMessage(activeTab.id, {
        type: "QA_START_PICKER",
        role: button.dataset.pickRole,
      });
      window.close();
    } catch (error) {
      setStatus(
        error.message || "无法启动页面点选，请先启用当前站点并刷新页面",
        "error",
      );
    }
  });
});

ui.saveModel.addEventListener("click", () => {
  saveModelSettings().catch((error) =>
    setStatus(error.message || "模型配置保存失败", "error"),
  );
});

ui.testModel.addEventListener("click", () => {
  testModelSettings().catch((error) =>
    setStatus(error.message || "模型测试失败", "error"),
  );
});

Promise.all([loadSettings(), loadModelSettings()]).catch((error) => {
  setStatus(error.message || "读取当前页面失败", "error");
});
