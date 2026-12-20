"use strict";

importScripts(
  "shared/site-policy.js",
  "data/qa-config.js",
  "data/deployment-config.js",
  "shared/semantic-client.js",
  "shared/outbox.js",
);

if (chrome.sidePanel?.setPanelBehavior) {
  chrome.sidePanel
    .setPanelBehavior({ openPanelOnActionClick: true })
    .catch(() => {});
}

const INJECTION_FILES = [
  "shared/site-policy.js",
  "shared/message-text.js",
  "shared/context-memory.js",
  "data/qa-config.js",
  "data/deployment-config.js",
  "shared/qa-engine.js",
  "content/content.js",
];
const BPO_EXTENSION_ID = "gccdelhgkkiecjeanlgeboodcemliejh";
const QC_STANDARD_STORAGE_KEY = "qc:standard:runtime";
const QC_STANDARD_CACHE_MS = 15 * 1000;
let qcStandardMemory = null;
let qcStandardInFlight = null;

function siteStorageKey(origin) {
  return `site:${origin}`;
}

function sitePolicy() {
  return globalThis.QASitePolicy;
}

async function shouldInject(url) {
  if (!sitePolicy()?.isSupportedUrl(url)) {
    return false;
  }
  const key = siteStorageKey(new URL(url).origin);
  const stored = await chrome.storage.local.get(key);
  return stored[key]?.enabled !== false;
}

async function tabAlreadyInjected(tabId) {
  try {
    const [probe] = await chrome.scripting.executeScript({
      target: { tabId, allFrames: false },
      func: () => Boolean(globalThis.__QA_ASSISTANT_LOADED__),
    });
    return Boolean(probe?.result);
  } catch {
    return false;
  }
}

async function injectIntoTab(tabId) {
  try {
    if (await tabAlreadyInjected(tabId)) {
      return true;
    }
    await chrome.scripting.executeScript({
      target: { tabId, allFrames: false },
      files: INJECTION_FILES,
    });
    return true;
  } catch (error) {
    console.warn("QA assistant injection failed:", error);
    return false;
  }
}

async function injectConfiguredTab(tabId, url) {
  if (url && (await shouldInject(url))) {
    return injectIntoTab(tabId);
  }
  return false;
}

async function syncTabAvailability(tabId, url) {
  const supported = Boolean(sitePolicy()?.isSupportedUrl(url));
  try {
    if (supported) {
      await chrome.action.enable(tabId);
      if (chrome.sidePanel?.setOptions) {
        await chrome.sidePanel.setOptions({
          tabId,
          path: "sidepanel/sidepanel.html",
          enabled: true,
        });
      }
    } else {
      await chrome.action.disable(tabId);
      if (chrome.sidePanel?.setOptions) {
        await chrome.sidePanel.setOptions({ tabId, enabled: false });
      }
    }
  } catch {
    // The tab may have closed while its URL was changing.
  }
}

async function syncAllTabs() {
  const tabs = await chrome.tabs.query({});
  await Promise.all(
    tabs
      .filter((tab) => tab.id)
      .map((tab) => syncTabAvailability(tab.id, tab.url || "")),
  );
}

chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  const url = tab.url || changeInfo.url || "";
  syncTabAvailability(tabId, url);
  if (changeInfo.status === "complete" && tab.url) {
    injectConfiguredTab(tabId, tab.url);
  }
});

chrome.tabs.onActivated.addListener(({ tabId }) => {
  chrome.tabs
    .get(tabId)
    .then((tab) => syncTabAvailability(tabId, tab.url || ""))
    .catch(() => {});
});

chrome.runtime.onInstalled.addListener(async () => {
  if (chrome.sidePanel?.setPanelBehavior) {
    await chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true });
  }
  await syncAllTabs();
  const tabs = await chrome.tabs.query({});
  await Promise.all(
    tabs
      .filter((tab) => tab.id && sitePolicy()?.isSupportedUrl(tab.url))
      .map((tab) => injectConfiguredTab(tab.id, tab.url)),
  );
});

chrome.runtime.onStartup.addListener(async () => {
  if (chrome.sidePanel?.setPanelBehavior) {
    await chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true });
  }
  await syncAllTabs();
  const tabs = await chrome.tabs.query({});
  await Promise.all(
    tabs
      .filter((tab) => tab.id && sitePolicy()?.isSupportedUrl(tab.url))
      .map((tab) => injectConfiguredTab(tab.id, tab.url)),
  );
});

function bpoEndpoint() {
  return (
    globalThis.QA_DEPLOYMENT_CONFIG?.bpo?.endpoint ||
    "http://127.0.0.1:8767"
  ).replace(/\/$/, "");
}

async function callBpo(path, payload, timeoutMs = 20000) {
  const endpoint = bpoEndpoint();
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(`${endpoint}${path}`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "x-bpo-extension": BPO_EXTENSION_ID,
      },
      body: JSON.stringify(payload || {}),
      signal: controller.signal,
    });
    const data = await response.json();
    if (!response.ok) {
      throw Object.assign(new Error(data?.error || `源系统中台 HTTP ${response.status}`), {status:response.status});
    }
    return data;
  } finally {
    clearTimeout(timeoutId);
  }
}

async function fetchQcStandard() {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), 5000);
  try {
    const response = await fetch(`${bpoEndpoint()}/api/extension/qc-standard`, {
      method: "GET",
      cache: "no-store",
      headers: { "x-bpo-extension": BPO_EXTENSION_ID },
      signal: controller.signal,
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok || data?.ok === false) {
      throw new Error(data?.error || `质检标准接口 HTTP ${response.status}`);
    }
    if (!data?.standard || typeof data.standard.sheets !== "object") {
      throw new Error("质检标准接口返回格式不正确");
    }
    return {
      ok: true,
      standard: data.standard,
      revision: String(data.revision || ""),
      updated_at: String(data.updated_at || data.standard.updated_at || ""),
      fetchedAt: Date.now(),
    };
  } finally {
    clearTimeout(timeoutId);
  }
}

async function getQcStandard(force = false) {
  const now = Date.now();
  if (!qcStandardMemory) {
    const stored = await chrome.storage.local.get(QC_STANDARD_STORAGE_KEY);
    const cached = stored[QC_STANDARD_STORAGE_KEY];
    if (cached?.standard && typeof cached.standard.sheets === "object") {
      qcStandardMemory = cached;
    }
  }
  if (
    !force &&
    qcStandardMemory?.standard &&
    now - Number(qcStandardMemory.fetchedAt || 0) < QC_STANDARD_CACHE_MS
  ) {
    return qcStandardMemory;
  }
  if (qcStandardInFlight) {
    return qcStandardInFlight;
  }
  qcStandardInFlight = fetchQcStandard()
    .then(async (fresh) => {
      qcStandardMemory = fresh;
      await chrome.storage.local.set({
        [QC_STANDARD_STORAGE_KEY]: fresh,
      });
      return fresh;
    })
    .catch((error) => {
      const message = String(error?.message || error);
      if (qcStandardMemory?.standard) {
        return {
          ...qcStandardMemory,
          ok: true,
          stale: true,
          error: message,
        };
      }
      return {
        ok: false,
        standard: null,
        revision: "",
        error: message,
      };
    })
    .finally(() => {
      qcStandardInFlight = null;
    });
  return qcStandardInFlight;
}

function arrayBufferToBase64(buffer) {
  const bytes = new Uint8Array(buffer);
  const chunks = [];
  const chunkSize = 0x8000;
  for (let offset = 0; offset < bytes.length; offset += chunkSize) {
    chunks.push(
      String.fromCharCode(...bytes.subarray(offset, offset + chunkSize)),
    );
  }
  return btoa(chunks.join(""));
}

function isNativeOcrImage(buffer) {
  const bytes = new Uint8Array(buffer, 0, Math.min(12, buffer.byteLength));
  const png =
    bytes.length >= 8 &&
    bytes[0] === 0x89 &&
    bytes[1] === 0x50 &&
    bytes[2] === 0x4e &&
    bytes[3] === 0x47;
  const jpeg =
    bytes.length >= 3 &&
    bytes[0] === 0xff &&
    bytes[1] === 0xd8 &&
    bytes[2] === 0xff;
  const gif =
    bytes.length >= 6 &&
    bytes[0] === 0x47 &&
    bytes[1] === 0x49 &&
    bytes[2] === 0x46;
  const bmp = bytes.length >= 2 && bytes[0] === 0x42 && bytes[1] === 0x4d;
  return png || jpeg || gif || bmp;
}

async function normalizeImageForOcr(buffer, contentType) {
  const maxOcrBytes = 8 * 1024 * 1024;
  if (isNativeOcrImage(buffer) && buffer.byteLength <= maxOcrBytes) {
    return buffer;
  }
  if (
    typeof createImageBitmap !== "function" ||
    typeof OffscreenCanvas !== "function"
  ) {
    throw new Error("顾客图片为 WebP 等格式，当前浏览器无法转换");
  }
  let bitmap;
  try {
    bitmap = await createImageBitmap(
      new Blob([buffer], {
        type: contentType.startsWith("image/") ? contentType : "image/webp",
      }),
    );
  } catch {
    throw new Error("顾客图片无法解码，可能不是有效图片");
  }
  try {
    for (const maxSide of [2048, 1600, 1280, 1024, 768]) {
      const scale = Math.min(
        1,
        maxSide / Math.max(bitmap.width, bitmap.height),
      );
      const width = Math.max(1, Math.round(bitmap.width * scale));
      const height = Math.max(1, Math.round(bitmap.height * scale));
      const canvas = new OffscreenCanvas(width, height);
      const context = canvas.getContext("2d");
      if (!context) {
        throw new Error("顾客图片转换失败");
      }
      context.fillStyle = "#ffffff";
      context.fillRect(0, 0, width, height);
      context.drawImage(bitmap, 0, 0, width, height);
      const pngBlob = await canvas.convertToBlob({ type: "image/png" });
      if (pngBlob.size <= maxOcrBytes) {
        return await pngBlob.arrayBuffer();
      }
      const jpegBlob = await canvas.convertToBlob({
        type: "image/jpeg",
        quality: 0.9,
      });
      if (jpegBlob.size <= maxOcrBytes) {
        return await jpegBlob.arrayBuffer();
      }
    }
    throw new Error("顾客图片压缩后仍超过 8 MiB");
  } finally {
    bitmap.close?.();
  }
}

async function imageUrlToBase64(imageUrl) {
  const source = String(imageUrl || "").trim();
  if (!source) {
    throw new Error("图片地址为空");
  }
  if (source.startsWith("data:image/")) {
    const header = source.slice(0, source.indexOf(","));
    const mime = header.slice(5).split(";")[0].toLowerCase();
    if (!header.includes(";base64")) {
      throw new Error("图片 Data URL 不是 Base64 格式");
    }
    const encoded = source.slice(source.indexOf(",") + 1);
    let raw;
    try {
      raw = Uint8Array.from(atob(encoded), (char) => char.charCodeAt(0));
    } catch {
      throw new Error("图片 Data URL 解码失败");
    }
    if (
      ["image/png", "image/jpeg", "image/gif", "image/bmp"].includes(mime) &&
      raw.byteLength <= 8 * 1024 * 1024
    ) {
      return source;
    }
    const normalized = await normalizeImageForOcr(raw.buffer, mime);
    return arrayBufferToBase64(normalized);
  }
  let parsed;
  try {
    parsed = new URL(source);
  } catch {
    throw new Error("图片地址无效");
  }
  if (!["http:", "https:"].includes(parsed.protocol)) {
    throw new Error("仅支持网页图片地址");
  }
  let response = null;
  let fetchError = null;
  for (const options of [
    { credentials: "include", cache: "force-cache" },
    { credentials: "omit", cache: "reload" },
  ]) {
    try {
      const candidate = await fetch(parsed.href, options);
      if (candidate.ok) {
        response = candidate;
        break;
      }
      response = candidate;
      if (![401, 403].includes(candidate.status)) {
        break;
      }
    } catch (error) {
      fetchError = error;
    }
  }
  if (!response) {
    throw new Error(
      `读取顾客图片失败，可能受图片域名权限限制：${String(fetchError?.message || fetchError || "网络错误").slice(0, 120)}`,
    );
  }
  if (!response.ok) {
    throw new Error(`读取顾客图片失败 HTTP ${response.status}`);
  }
  const contentType = String(response.headers.get("content-type") || "")
    .split(";")[0]
    .trim()
    .toLowerCase();
  if (
    contentType &&
    !contentType.startsWith("image/") &&
    !["application/octet-stream", "binary/octet-stream"].includes(contentType)
  ) {
    throw new Error("顾客消息中的附件不是图片");
  }
  const buffer = await response.arrayBuffer();
  if (!buffer.byteLength) {
    throw new Error("顾客图片为空");
  }
  if (buffer.byteLength > 24 * 1024 * 1024) {
    throw new Error("顾客图片超过 24 MiB");
  }
  const normalized = await normalizeImageForOcr(buffer, contentType);
  if (!normalized.byteLength || normalized.byteLength > 8 * 1024 * 1024) {
    throw new Error("顾客图片转换后仍超过 8 MiB");
  }
  return arrayBufferToBase64(normalized);
}

function mapGuardLevel(severity) {
  if (severity === "hard_block") {
    return { level: "A", action: "block" };
  }
  if (severity === "block") {
    return { level: "B", action: "confirm" };
  }
  if (severity === "warn") {
    return { level: "C", action: "suggest" };
  }
  return { level: "C", action: "suggest" };
}

const MONITOR_DEDUPE_MS = 10 * 60 * 1000;
const recentMonitorEvents = new Map();

function monitorEventId(payload) {
  const issueSignature = (Array.isArray(payload.issues) ? payload.issues : [])
    .map((issue) => [
      String(issue?.id || ""),
      String(issue?.level || ""),
      String(issue?.evidence || ""),
    ])
    .sort((left, right) => left.join("|").localeCompare(right.join("|")));
  const source = JSON.stringify({
    agent: payload.agent,
    agent_id: payload.agent_id,
    platform: payload.platform,
    project: payload.project,
    conversation_key: payload.conversation_key,
    page_path: payload.page_path,
    message_state: payload.message_state || "sent",
    sent_occurrence: Number(payload.sent_occurrence || 1),
    sent_text: String(payload.draft || "").trim().replace(/\s+/g, " "),
    issues: issueSignature,
  });
  let hash = 2166136261;
  for (let index = 0; index < source.length; index += 1) {
    hash ^= source.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return `qa-${(hash >>> 0).toString(16)}`;
}

const reports = createReportOutbox(chrome.storage.session, callBpo, bpoEndpoint());
// Separate queues keep high-volume timing samples from displacing QA evidence.
const metrics = createReportOutbox(chrome.storage.session, callBpo, bpoEndpoint(), Date.now, "qaPendingMetrics");
async function syncStatus(retry) {
  if (retry) await Promise.all([reports.retry(), metrics.retry()]);
  const [qa, samples] = await Promise.all([reports.count(), metrics.count()]);
  let online = false;
  try {
    const response = await fetch(bpoEndpoint()+"/api/extension/ping",{
      cache:"no-store",headers:{"x-bpo-extension":BPO_EXTENSION_ID},signal:AbortSignal.timeout(3500)
    });
    online = response.ok && (await response.json()).metrics_retry === true;
  } catch {}
  const loss=(await chrome.storage.session.get("qaLoss")).qaLoss;
  return {count:qa+samples,qa,samples,online,loss};
}
const retryName = "qa-retry";
chrome.alarms.onAlarm.addListener(alarm => {
  if (alarm.name === retryName) Promise.allSettled([reports.retry(),metrics.retry()]);
});
chrome.alarms.get(retryName).then(alarm => {
  if (!alarm) chrome.alarms.create(retryName, {periodInMinutes: 1});
});

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message?.type === "QA_REPORT_STATUS") {
    syncStatus(message.retry===true).then(sendResponse).catch(() => sendResponse({count:null}));
    return true;
  }
  if (message?.type === "QA_QC_STANDARD_GET") {
    getQcStandard(Boolean(message.force))
      .then(sendResponse)
      .catch((error) =>
        sendResponse({
          ok: false,
          standard: null,
          revision: "",
          error: String(error?.message || error),
        }),
      );
    return true;
  }

  if (message?.type === "QA_VISION_OCR") {
    imageUrlToBase64(message.input?.image_url)
      .then((imageBase64) =>
        callBpo(
          "/api/vision/ocr",
          {
            image_base64: imageBase64,
            session_id: message.input?.session_id || "",
          },
          35000,
        ),
      )
      .then((ocr) => sendResponse({ ok: true, ocr }))
      .catch((error) =>
        sendResponse({
          ok: false,
          error: String(error?.message || error),
        }),
      );
    return true;
  }

  if (message?.type === "QA_MODEL_TEST") {
    globalThis.QASemantic.callModel(
      message.config,
      {
        platform: "七鱼",
        game: "一路狂飙",
        contextMessages: [
          {
            role: "customer",
            text: "iPhone更新后一直闪退，我已经重装过了。",
          },
        ],
        draft: "请您卸载后重新安装一下。",
      },
    )
      .then(sendResponse)
      .catch((error) =>
        sendResponse({ ok: false, issues: [], error: String(error?.message || error) }),
      );
    return true;
  }

  if (message?.type === "QA_SEMANTIC_ANALYZE") {
    chrome.storage.local
      .get("model:global")
      .then((stored) => {
        const config =
          globalThis.QA_DEPLOYMENT_CONFIG?.model ||
          stored["model:global"] ||
          null;
        return globalThis.QASemantic.callModel(config, message.input);
      })
      .then(sendResponse)
      .catch((error) =>
        sendResponse({ ok: false, issues: [], error: String(error?.message || error) }),
      );
    return true;
  }

  if (message?.type === "QA_BPO_ANALYZE") {
    const input = message.input || {};
    const history = Array.isArray(input.contextMessages)
      ? input.contextMessages
      : [];
    const customerText = history
      .filter((item) => item.role === "customer")
      .map((item) => item.text)
      .join("\n");
    const previousAgentMessages = history
      .filter((item) => item.role === "agent")
      .map((item) => item.text);
    const screenshotText = String(input.screenshotText || "");
    const customerImages = Array.isArray(input.customerImages)
      ? input.customerImages.slice(0, 3)
      : [];
    (async () => {
      // The server is a QC-only evaluator: it receives draft evidence and
      // returns issues only. No intent, facts, next actions or reply is built.
      const copilotResult = await callBpo(
        "/api/copilot/analyze",
        {
          project: input.project || null,
          conversation_key: input.conversation_key || "",
          customer_text: customerText,
          draft: input.draft || "",
          history,
          screenshot_text: screenshotText,
          customer_images: customerImages,
          profile: input.profile || {},
        },
        60000,
      );
      let guard = null;
      if (String(input.draft || "").trim()) {
        try {
          guard = await callBpo("/api/guard/check", {
            // Copilot analysis runs while the agent is still drafting. Only a
            // real sent-message check may persist a guard event for QA.
            persist: false,
            project: copilotResult?.project || input.project || "",
            session_id: "",
            agent: "",
            channel: input.platform || "udesk",
            current_player_id: input.currentPlayerId || "",
            backend_player_id: input.backendPlayerId || "",
            customer_text: customerText,
            screenshot_text: screenshotText,
            draft: input.draft || "",
            stage: "send",
            summary: "",
            category: "",
            previous_agent_messages: previousAgentMessages,
          });
        } catch {
          guard = null;
        }
      }

      const guardIssues = (guard?.issues || []).map((issue, index) => {
        const mapped = mapGuardLevel(issue.severity);
        return {
          id: `bpo:${issue.rule_id || index}`,
          name: issue.title || issue.code || "源系统质检",
          category: "源系统守卫",
          level: mapped.level,
          action: mapped.action,
          evidence: issue.evidence || "",
          message: issue.action || issue.evidence || "",
          confidence: 0.95,
          source: "bpo",
        };
      });
      const copilotIssues = copilotResult?.ok
        ? (copilotResult.issues || []).map((issue, index) => ({
            ...issue,
            id: issue.id || `bpo:copilot:${issue.rule || index}`,
          }))
        : [];
      return {
        ok: true,
        degraded: !copilotResult?.ok || (Boolean(input.draft?.trim()) && !guard),
        references: (copilotResult?.citations || []).slice(0, 2).map(hit => String(hit.q || "").slice(0, 120)).filter(Boolean),
        mode: "qc_only",
        suggestion: "",
        analysis: null,
        issues: [...guardIssues, ...copilotIssues],
        guard,
        project: copilotResult?.project || input.project || "",
        project_name: copilotResult?.project_name || "",
      };
    })()
      .then(sendResponse)
      .catch((error) =>
        sendResponse({
          ok: false,
          issues: [],
          error: String(error?.message || error),
        }),
      );
    return true;
  }

  if (message?.type === "QA_MONITOR_EVENT" || message?.type === "QA_DRAFT_QC_EVENT") {
    const draft = message.type === "QA_DRAFT_QC_EVENT";
    const payload = {...message.payload, observed_at:new Date().toISOString(), message_state: draft ? "draft" : "sent"};
    if (!payload.issues?.length) {
      sendResponse({ ok: true, recorded: false, reason: "no_issues" });
      return false;
    }
    const eventId = monitorEventId(payload);
    const now = Date.now();
    for (const [key, timestamp] of recentMonitorEvents) {
      if (now - timestamp > MONITOR_DEDUPE_MS) {
        recentMonitorEvents.delete(key);
      }
    }
    if (recentMonitorEvents.has(eventId)) {
      sendResponse({ ok: true, recorded: false, reason: "duplicate" });
      return false;
    }
    recentMonitorEvents.set(eventId, now);
    reports.submit(draft ? "/api/monitor/draft-events" : "/api/monitor/events",
      {...payload, client_event_id: eventId})
      .then(result => {
        if (result?.error && !result.queued) recentMonitorEvents.delete(eventId);
        sendResponse(result);
      })
      .catch(error => {
        recentMonitorEvents.delete(eventId);
        sendResponse({ok:false, error:error.message});
      });
    return true;
  }

  if (message?.type === "QA_AGENT_METRIC") {
    const payload = {
      ...(message.payload || {}),
      id: `agent-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`,
    };
    const url="/api/agent-metrics/events";
    const retryable=["reception","response"].includes(payload.type);
    const send = retryable
      ? metrics.submit(url, {...payload, client_event_id:payload.id})
      : callBpo(url,payload,5000);
    const finish = result => {
      if (retryable && !result?.ok && !result?.queued)
        chrome.storage.session.set({qaLoss:Date.now()}).catch(()=>{});
      sendResponse(result);
    };
    send.then(finish).catch(error => finish({ok:false,recorded:false,error:error.message}));
    return true;
  }

  if (message?.type === "QA_FRONTLINE_BRIEF") {
    callBpo("/api/frontline/brief", message.input || {}, 8000)
      .then(sendResponse)
      .catch((error) =>
        sendResponse({ ok: false, error: String(error?.message || error) }),
      );
    return true;
  }

  return false;
});
