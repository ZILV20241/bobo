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

const ISSUE_GUIDANCE = [
  [/intent-mismatch|未正确定位/, "先直接回应顾客当前问题，再说明核实结果或下一步。"],
  [/duplicate-guidance|重复无效建议/, "先确认顾客已经试过什么，再给出新的核查或处理动作。"],
  [/empathy-missing|无安抚|缺少有效安抚/, "先表达理解或歉意，再说明正在核实、记录或处理。"],
  [/overpromise|过度承诺/, "不要承诺结果或具体时限，可改为“已记录并反馈，会继续核实，有结果会同步”。"],
  [/wording|表述不清/, "按提示精简句子，确保一句话只表达一个意思。"],
  [/term-mismatch|产品术语错误|重复话术/, "按顾客当前问题和项目调整说法，避免套用不匹配的称呼或模板。"],
  [/extreme|极限词/, "改成客观表述，例如“以游戏内实际显示为准”。"],
  [/guard-project-mismatch|其他游戏/, "先核对当前项目、截图和会话，确认没有串单后再继续。"],
  [/risk|风险场景|投诉报备/, "先明确合规立场，并按流程记录、反馈或报备。"],
  [/attitude|服务推诿|单字敷衍|单表情敷衍/, "说明正在查询或处理的动作，避免只回复“不知道/不清楚”。"],
  [/typo|错别字|术语错误/, "点击替换按钮修正，或手动改成正确写法后重新检查。"],
];

function issueGuidance(issue) {
  if (!issue) return "";
  const key = `${issue.id || ""} ${issue.name || ""}`;
  const matched = ISSUE_GUIDANCE.find(([pattern]) => pattern.test(key));
  if (matched) return matched[1];
  if (issue.replacement) return `可改为：${issue.replacement}`;
  return "按上方说明修改草稿后重新检查。";
}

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

function showRules(data) {
  const label = data.ruleStatus === "live" ? "中台规则" :
    data.ruleStatus === "stale-cache" ? "缓存规则 · 同步异常" : "内置规则";
  document.getElementById("ruleState").textContent = [label, data.ruleRevision].filter(Boolean).join(" · ");
}

// This clock is local to the current tab. It is not a formal SLA determination.
let observedWait = null;
function drawWait(wait = observedWait) {
  observedWait = wait;
  const banner = document.getElementById("waitReminder");
  if (!wait?.since || !state.tab?.id || !Number.isFinite(wait.since) || wait.since > Date.now()) {
    banner.hidden = true;
    return;
  }
  const seconds = Math.floor((Date.now() - wait.since) / 1000);
  const target = wait.first ? 60 : 180;
  const tone = seconds >= 600 ? "critical" : seconds >= target ? "late" :
    seconds >= target - 15 ? "soon" : "watch";
  banner.hidden = false;
  banner.dataset.tone = tone;
  document.getElementById("waitLabel").textContent =
    (wait.first ? "首次回复" : "本轮跟进") + " · 客户已等待 " +
    Math.floor(seconds / 60) + " 分 " + String(seconds % 60).padStart(2, "0") + " 秒";
  const tip = document.getElementById("waitAction");
  const message = {
    watch: "建议 " + target + " 秒内回应，计时仅供提醒。",
    soon: "临近提醒时间，请先回应客户诉求。",
    late: "请及时告知处理进度和下一次反馈时间。",
    critical: "等待已达 10 分钟，请优先跟进，必要时联系主管。",
  }[tone];
  if (tip.textContent !== message) tip.textContent = message;
}
setInterval(() => drawWait(), 1000);

function resetViewForTabSwitch() {
  drawWait(null);
  document.getElementById("ruleState").textContent = "";
  state.latestResult = null;
  state.modelStatus = "disabled";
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

  const check = document.getElementById("checkState");
  check.dataset.status = state.modelStatus;
  check.textContent = !result?.text ? "等待检查" : ({
    checking: "规则已检查 · AI 检查中", ready: "规则与 AI 检查完成",
    error: "部分检查未完成 · 请人工核对", disabled: "仅本地规则",
  }[state.modelStatus] || "检查状态未知");
  const refs = document.getElementById("references");
  refs.hidden = !result?.references?.length;
  refs.textContent = refs.hidden ? "" : "检索到的知识条目 · " + result.references.join(" / ");
  if (!result?.text) {
    ui.resultTitle.textContent = state.customerMessages.length
      ? "等待客服输入草稿"
      : "等待顾客消息";
    ui.resultSummary.textContent = state.customerMessages.length
      ? "当前仅做质检监控；顾客消息只作为判定证据，草稿提醒不计入已发送问题。"
      : "请打开 UD 或七鱼的顾客对话。";
  } else if (result.action === "block") {
    ui.resultTitle.textContent = "发现红线风险";
    ui.resultSummary.textContent = "建议修改后再发送。";
  } else if (result.action === "confirm") {
    ui.resultTitle.textContent = "需要人工确认";
    ui.resultSummary.textContent = "请核对风险项后发送。";
  } else if (result.action === "suggest") {
    ui.resultTitle.textContent = "建议修改";
    ui.resultSummary.textContent = "请核对下列问题，修改后重新检查。";
  } else if (state.modelStatus === "checking") {
    ui.resultTitle.textContent = "正在检查草稿";
    ui.resultSummary.textContent = "等待语义检查结果。";
  } else if (state.modelStatus !== "ready") {
    ui.resultTitle.textContent = "需要人工核对";
    ui.resultSummary.textContent = "检查不完整，请核对会话或重新检查。";
  } else {
    ui.resultTitle.textContent = "未发现明确风险";
    ui.resultSummary.textContent = "未命中明确质检风险。";
  }

  clearNode(ui.issues);
  const issues = result?.issues || [];
  ui.issueCount.textContent = `${issues.length} 项`;
  if (!issues.length) {
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = "暂无已命中的风险项。";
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
    const guidanceText = issueGuidance(issue);
    if (guidanceText && guidanceText !== issue.message) {
      const guidance = document.createElement("p");
      guidance.className = "issue-guidance";
      guidance.textContent = "怎么改：" + guidanceText;
      card.appendChild(guidance);
    }
    if (issue.evidence) {
      const evidence = document.createElement("small");
      evidence.textContent = `命中：${issue.evidence}`;
      card.appendChild(evidence);
    }
    if (issue.standard_rule_id) {
      const detail = document.createElement("details");
      const summary = document.createElement("summary");
      summary.textContent = "规则依据 · " + issue.standard_rule_id;
      const info = document.createElement("p");
      info.textContent = [issue.standard_rule_name, issue.standard_rule_exemption && "豁免：" + issue.standard_rule_exemption]
        .filter(Boolean).join(" · ") || "请在中台质检标准中核对该条目。";
      detail.append(summary,info);
      card.appendChild(detail);
    }
    if (issue.replacement && issue.evidence && result.text.split(issue.evidence).length === 2) {
      const fix = document.createElement("button");
      fix.className = "button secondary";
      fix.textContent = "替换为「" + issue.replacement + "」";
      const tabId = state.tab?.id;
      const change = {type:"QA_FIX_TYPO", issueId:issue.id, source:issue.evidence,
        text:result.text, key:state.conversationKey, signature:state.contextSignature};
      fix.onclick = async () => {
        fix.disabled = true;
        const active = await getActiveTab();
        const response = active?.id === tabId && await chrome.tabs.sendMessage(tabId, change).catch(() => null);
        if (!response?.ok) {
          fix.textContent = "草稿或会话已变，请重新检查";
        }
      };
      card.appendChild(fix);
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
  const version = syncVersion;
  const projectMap = { chaoneng: "egg_duck", yilu: "speed_rush" };
  const project = projectMap[ui.game.value] || "all";
  try {
    const response = await chrome.runtime.sendMessage({
      type: "QA_FRONTLINE_BRIEF",
      input: { project },
    });
    if (version !== syncVersion) return;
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

let syncVersion = 0;
async function syncActiveTab() {
  const version = ++syncVersion;
  const nextTab = await getActiveTab();
  if (version !== syncVersion) return;
  if (state.tab?.id !== nextTab?.id || state.tab?.url !== nextTab?.url) {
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
  if (version !== syncVersion) return;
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
    if (version !== syncVersion) return;
    if (current?.ok) {
      drawWait(current.wait || null);
      showRules(current);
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
    if (version !== syncVersion) return;
    resetViewForTabSwitch();
    setActiveTabState("待启用");
    ui.footerStatus.textContent = "请展开设置并启用当前页面";
    return;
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
    selectorRevision: 7,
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
    if (response?.ok) await syncActiveTab();
    setTimeout(syncActiveTab, 900);
  } catch {
    ui.footerStatus.textContent = "请先启用当前页面";
  }
});

chrome.runtime.onMessage.addListener((message, sender) => {
  if (message?.type !== "QA_PAGE_STATE" || !state.tab?.id ||
      sender.tab?.id !== state.tab.id || !sender.tab.active ||
      !sitePolicy?.isSupportedUrl(sender.tab.url || "")) return;
  const payload = message.payload || {};
  const contextChanged = renderCustomerContext(
    payload.customerMessages,
    payload.customerImages,
    payload.contextSignature,
  );
  state.conversationKey = payload.conversationKey || state.conversationKey;
  state.agentIdentity = payload.agentIdentity || state.agentIdentity;
  state.pageProfile = payload.pageProfile || state.pageProfile;
  drawWait(payload.wait || null);
  showRules(payload);
  state.modelStatus = payload.modelStatus || "disabled";
  renderResult(contextChanged ? null : payload.result);
  state.contextMessageCount =
    payload.customerMessages?.length ?? payload.contextMessageCount ?? 0;
  ui.contextState.textContent = state.contextMessageCount
    ? `已读取 ${state.contextMessageCount} 条顾客消息`
    : "自动读取顾客聊天区域";

  setActiveTabState("已连接", true);
});

chrome.tabs.onActivated.addListener(({tabId, windowId}) => {
  if (state.tab && state.tab.windowId === windowId && tabId !== state.tab.id) {
    state.tab = null;
    resetViewForTabSwitch();
  }
  syncActiveTab().catch(() => {});
});

chrome.tabs.onUpdated.addListener((_tabId, changeInfo) => {
  if (_tabId === state.tab?.id && changeInfo.status === "complete") {
    syncActiveTab().catch(() => {});
  }
});

syncActiveTab().catch((error) => {
  ui.footerStatus.textContent = error.message || "连接页面失败";
});

let checkingSync=false;
async function showSyncStatus(retry=false) {
 if(checkingSync)return;
 checkingSync=true;
 const button=document.getElementById("retrySync"),state=document.getElementById("syncState");
 button.disabled=true;
 try {
   const r=await chrome.runtime.sendMessage({type:"QA_REPORT_STATUS",retry});
   if(r?.count==null)throw new Error();
   state.dataset.online=String(!!r.online);
   state.textContent=(r.online?"中台已连接":"中台离线或版本不匹配")+
    (r.count?" · 待补传质检 "+r.qa+" 条、接待指标 "+r.samples+" 条。仅本次浏览器会话保留 30 分钟。":" · 无待补传记录")+
    (r.loss?" · 本次会话存在未成功上报的指标，请核对。":"");
 }catch{state.textContent="状态未知，请检查插件与本地服务";state.dataset.online="false"}
 finally{button.disabled=false;checkingSync=false}
}
document.getElementById("retrySync").onclick=()=>showSyncStatus(true);
showSyncStatus();
setInterval(()=>showSyncStatus(),30000);
