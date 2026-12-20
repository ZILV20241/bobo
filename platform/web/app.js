const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));

const S = {
  sessions: [], stats: {}, projects: {}, llm: {},
  selected: null, detail: null, suggest: null,
  filter: "all", project: "", drafts: [], checked: new Set(), timer: null,
  kbProject: "", kb: { entries: [], sources: [], stats: {} }, kbTimer: null,
  guard: null, insights: null, qaProject: "", qaCase: null, qaCaseBusy: false,
  qualityReview: null, reviewOffset: 0, reviewRequest: 0, monitorRequest: 0, myQa: null,
  monitor: null, monitorTimer: null, monitorMode: "sent",
  reception: null, receptionProject: "all", receptionHour: "", receptionInitialized: false,
  receptionSync: null, receptionSyncTimer: null,
  voc: null, vocGrain: "day", vocProject: "all", vocAudience: "client",
  vocLoading: false,
  user: null, accounts: [], forcedPasswordChange: false,
};

async function api(path, body) {
  const opt = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  const r = await fetch(path, opt);
  if (r.status === 401) {
    location.replace(`/login?next=${encodeURIComponent(location.pathname + location.hash)}`);
    throw new Error("登录已过期");
  }
  if (!r.ok) {
    let message = `${r.status} ${path}`;
    try {
      const data = await r.json();
      message = data.error || message;
    } catch { /* Keep the HTTP status. */ }
    throw new Error(message);
  }
  return r.json();
}

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => (
  { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const CH = { qiyu: "七鱼", ud: "UD", udesk: "UDesk", tmall: "天猫", wechat: "微信", douyin: "抖音",
  jd: "京东", ingame: "游戏内", qq_group: "QQ群", xiaohongshu: "小红书", email: "邮件", phone: "电话" };
const INTENT_CN = {
  minor_refund: "未成年退款", ban_appeal: "封号申诉", recharge: "充值到账", ad_reward: "广告奖励",
  stamina: "体力", gacha: "抽卡概率", save_lost: "存档异常", wx_login: "微信登录",
  complaint: "投诉", refund: "退款", return: "退货", exchange: "换货", logistics: "物流",
  invoice: "发票", size: "尺码", price_protection: "价保", address_change: "改地址",
  coupon: "优惠券", item_lost: "道具异常", account_recover: "账号找回", event_reward: "活动奖励",
  game_bug: "游戏异常", cheat_report: "外挂举报", greeting: "问候", thanks: "致谢", other: "其他",
};
const INDUSTRY_CN = { game: "游戏", ecommerce: "电商", retail: "零售", education: "教育" };
const GUARD_CN = {
  ID_MISMATCH: "玩家 ID 不一致",
  PRIVACY_OTHER_PLAYER: "查询其他玩家信息",
  PROJECT_MISMATCH: "项目不一致",
  RESULT_PROMISE: "承诺处理结果",
  PRIVATE_TRANSACTION: "私下交易或代充",
  VAGUE_TIME: "时效表达模糊",
  NO_EMPATHY: "缺少情绪安抚",
  SERVICE_SUMMARY_MISSING: "服务小记缺失",
  CATEGORY_MISMATCH: "咨询分类不符",
  FOLLOWUP_PENDING: "回访待办未创建",
  WRONG_FORM: "对接表版本错误",
  REPEATED_TEMPLATE: "重复模板话术",
  SATISFACTION_GATE: "满意度邀评风险",
};
const SHIFT_CN = { morning: "早班", afternoon: "午班", evening: "晚班", night: "夜班" };
const MONITOR_PLATFORM_CN = { udesk: "UD", qiyu: "七鱼" };
const ACTION_FIELD_CN = {
  uid: "玩家 ID", order_id: "订单号", last_recharge: "最近充值", status: "当前状态",
  appeal_no: "申诉单号", ticket_no: "工单号", report_no: "举报单号",
  invoice_no: "发票单号", eta_hours: "预计时效（小时）", next: "下一步",
  note: "处理说明", tracking_no: "物流单号", carrier: "承运方",
};
const chName = (c) => CH[c] || c;
const intentName = (k) => INTENT_CN[k] || k;
const projectName = (id) => S.projects[id]?.name || "未识别项目";
const industryName = (id) => INDUSTRY_CN[id] || "其他行业";
const guardName = (code) => GUARD_CN[code] || "其他校验";
const shiftName = (id) => SHIFT_CN[id] || id;
const KB_STATUS = { confirmed: "已确认", pending: "待确认", draft: "草稿", archived: "已归档" };
const KB_VISIBILITY = { public: "允许对外", internal: "内部可见" };
const QA_STATUS = {
  ai_triage: "AI 初筛", human_review: "待质检复核", qa_confirmed: "质检确认",
  appeal: "员工申诉中", closed: "已关闭",
};
const QUALITY_STATUS = {
  pending: "待质检复核", confirmed: "质检确认", dismissed: "误报/不成立",
  appealed: "申诉处理中", appeal_rejected: "申诉驳回（维持）",
  appeal_accepted: "申诉通过（撤销）",
};
const localizeReason = (s) => {
  let text = String(s || "");
  Object.entries({ ...INTENT_CN, ...GUARD_CN }).forEach(([key, value]) => {
    text = text.split(key).join(value);
  });
  Object.entries(S.projects || {}).forEach(([key, value]) => {
    text = text.split(key).join(value.name || key);
  });
  return text;
};

const can = (permission) => Boolean(S.user?.permissions?.includes(permission));
const canAny = (...permissions) => permissions.some((permission) => can(permission));

function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(t._h);
  t._h = setTimeout(() => t.classList.remove("show"), 2200);
}

/* ---------------- 顶部与列表 ---------------- */
function renderStats(st) {
  const node = $("#stats");
  if (!node) return;
  node.innerHTML = `
    <div class="stat">待接 <b>${st.open}</b></div>
    <div class="stat">进行中 <b>${st.active}</b></div>
    <div class="stat ${st.overdue ? "danger" : ""}">超时 <b>${st.overdue}</b></div>
    <div class="stat">已结束 <b>${st.closed}</b></div>`;
}

function fillProjectFilter(projects) {
  const sel = $("#filter-project");
  if (sel.options.length > 1) return;
  Object.entries(projects).forEach(([id, p]) => {
    const o = document.createElement("option");
    o.value = id;
    o.textContent = p.name;
    sel.appendChild(o);
  });
  sel.onchange = () => { S.project = sel.value; renderList(); };
}

function renderLLM(llm) {
  const link = $(".download-plugin");
  if (link) {
    link.title = llm.enabled
      ? "副驾驶智能质检已连接"
      : "模板模式：智能质检未启用";
  }
}

function slaText(s) {
  if (s.state === "done") return s.ok ? "已响应" : "已超时";
  if (s.remaining <= 0) return `超时 ${Math.abs(s.remaining)}s`;
  return `剩 ${s.remaining}s`;
}

function renderList() {
  let list = S.sessions;
  if (S.project) list = list.filter((x) => x.project === S.project);
  if (S.filter === "open") list = list.filter((x) => x.status === "open");
  if (S.filter === "over") list = list.filter((x) => x.sla.state === "over" && x.status !== "closed");
  $("#list-count").textContent = `${list.length} 条`;
  if (!list.length) {
    $("#sessions").innerHTML = `<div class="empty">暂无会话数据<br>
      <span style="font-size:11px">导入：python tools/import_sessions.py</span></div>`;
    return;
  }
  $("#sessions").innerHTML = list.map((x) => `
    <div class="sess ${x.id === S.selected ? "active" : ""}" data-id="${x.id}"
         data-sla="${x.sla.state}" data-status="${x.status}">
      <div class="sess-top">
        <span class="sess-name">${esc(x.customer_name)}</span>
        <span class="tag ${x.industry}">${x.industry === "game" ? "游戏" : "电商"}</span>
        ${x.unread ? `<span class="unread">${x.unread}</span>` : ""}
        <span class="sla ${x.sla.state}">${slaText(x.sla)}</span>
      </div>
      <div class="sess-last">${esc(x.last)}</div>
      <div class="sess-meta">
        <span class="muted" style="font-size:11px">${esc(x.project_name)} · ${esc(chName(x.channel))}</span>
      </div>
    </div>`).join("");
  $$(".sess").forEach((el) => el.onclick = () => selectSession(el.dataset.id));
}

/* ---------------- 会话与对话 ---------------- */
async function selectSession(id) {
  S.selected = id;
  S.suggest = null;
  S.guard = null;
  $("#guard-box").hidden = true;
  $("#close-panel").hidden = true;
  $("#copilot").innerHTML = `<div class="empty">正在生成建议…</div>`;
  S.detail = await api(`/api/session/${encodeURIComponent(id)}`);
  renderList();
  renderChat();
  await suggest();
}

function renderChat() {
  const d = S.detail;
  if (!d) return;
  $("#chat-head").innerHTML = `
    <div>
      <div class="chat-title">${esc(d.customer_name)}
        <span class="tag ${S.sessions.find(x => x.id === d.id)?.industry || "ecommerce"}">
        ${esc(d.project_name)}</span></div>
      <div class="chat-sub">${esc(chName(d.channel))} · ${esc(d.status === "open" ? "待接" : d.status === "active" ? "进行中" : "已结束")}
        · ${esc(d.customer)} · 玩家ID ${esc(d.player_id || "-")}
        ${d.evidence_context?.screenshot_text ? ` · 截图证据 ${esc((d.evidence_context.screenshot_projects || []).map(projectName).join("、") || "未识别项目")}` : ""}</div>
    </div>`;
  const box = $("#messages");
  box.innerHTML = d.messages.map((m) => `
    <div class="msg ${m.role}">${esc(m.text)}
      <span class="meta">${m.role === "agent" ? "坐席" : "客户"} · ${m.ts ?? 0}s</span>
    </div>`).join("");
  box.scrollTop = box.scrollHeight;
}

async function suggest() {
  if (!S.selected || !S.detail) return;
  $("#copilot-src").textContent = "生成中…";
  try {
    const r = await api("/api/suggest", { id: S.selected });
    S.suggest = r;
    renderCopilot(r);
  } catch (e) {
    $("#copilot").innerHTML = `<div class="err">建议生成失败：${esc(e.message)}</div>`;
    $("#copilot-src").textContent = "";
  }
}

function renderCopilot(r) {
  const sla = r.sla || {};
  const pct = sla.state === "done" ? 100 : Math.max(0, Math.min(100, (sla.remaining / 30) * 100));
  const cls = sla.state === "over" ? "over" : sla.state === "warn" ? "warn" : "";
  const decisionMap = {
    auto: "可按标准口径参考",
    suggest: "建议人工确认",
    escalate: "需内部升级协同",
  };
  const srcMap = { llm: "LLM 生成", template: "模板生成", fallback: "LLM 失败回退模板" };
  $("#copilot-src").textContent = `${srcMap[r.source] || r.source} · ${slaText(sla)}`;

  const cites = (r.citations || []).map((c) => `
    <div class="cite">
      <div class="q"><span class="badge ${c.scope}">${c.scope.toUpperCase()}</span> ${esc(c.q)}</div>
      <div class="a">匹配度 ${(c.conf * 100).toFixed(0)}% · ${esc(c.id)}</div>
    </div>`).join("") || `<div class="muted" style="font-size:12px">未命中知识库</div>`;
  const sourceCites = (r.source_citations || []).map((c) => `
    <div class="cite">
      <div class="q">${esc(c.title || c.id)}
        <span class="badge ${c.status === "confirmed" ? "auto" : "suggest"}">${esc(KB_STATUS[c.status] || "草稿")}</span>
      </div>
      <div class="a">${esc((c.path || []).join(" / "))} · 匹配度 ${Math.round((c.conf || 0) * 100)}%</div>
      <div class="a">${esc(c.excerpt || "")}</div>
    </div>`).join("");

  const action = r.action ? `
    <div class="card"><h4>业务动作</h4>
      ${r.action.ok === false
        ? `<div class="kv"><span class="k">状态</span><span>待补充${r.action.need === "order_id" ? "订单号" : "角色 ID"}</span></div>
           <div class="muted" style="font-size:12px;margin-top:4px">已生成追问话术，补全参数后可自动闭环</div>`
        : Object.entries(r.action).filter(([k]) => k !== "action")
          .map(([k, v]) => `<div class="kv"><span class="k">${esc(ACTION_FIELD_CN[k] || "业务结果")}</span><span>${esc(v)}</span></div>`).join("")}
    </div>` : "";

  const profile = S.detail?.profile || [];
  $("#copilot").innerHTML = `
    <div class="card reply">
      <h4>推荐回复
        <span class="badge ${r.decision}">${decisionMap[r.decision] || r.decision}</span>
        ${r.low_grounding ? '<span class="badge escalate">引用不足</span>' : ""}
      </h4>
      <div class="reply-text">${esc(r.reply) || "（无建议，请人工处理）"}</div>
      <div class="reply-actions">
        <button class="primary" id="cp-send">采纳并发送</button>
        <button class="ghost" id="cp-edit">填入输入框</button>
      </div>
    </div>
    ${r.reason ? `<div class="warn">升级协同原因：${esc(localizeReason(r.reason))}</div>` : ""}
    ${(r.knowledge_warnings || []).length
      ? `<div class="warn">${esc(r.knowledge_warnings.join("；"))}，请核对后再发送。</div>` : ""}
    ${r.llm_error ? `<div class="err">LLM 调用失败：${esc(r.llm_error)}</div>` : ""}
    ${action}
    <div class="card"><h4>识别结果</h4>
      <div class="kv"><span class="k">意图</span><span>${esc(intentName(r.intent))} · ${Math.round(r.intent_conf * 100)}%</span></div>
      <div class="kv"><span class="k">情绪强度</span><span>${Math.round(r.emotion * 100)}%</span></div>
      <div class="kv"><span class="k">置信度</span><span>${Math.round(r.confidence * 100)}%</span></div>
      <div class="kv"><span class="k">首次响应时限</span><span>${slaText(sla)}</span></div>
      <div class="sla-bar ${cls}"><i style="width:${pct}%"></i></div>
    </div>
    <div class="card"><h4>标准知识引用</h4>${cites}</div>
    ${sourceCites ? `<div class="card"><h4>内部资料匹配（需人工核对）</h4>${sourceCites}</div>` : ""}
    <div class="card"><h4>客户 360</h4>
      <div class="kv"><span class="k">等级</span><span>${esc(profile[0] || "-")}</span></div>
      <div class="kv"><span class="k">历史订单</span><span>${esc(profile[1] || "-")}</span></div>
      <div class="kv"><span class="k">备注</span><span>${esc(profile[2] || "-")}</span></div>
    </div>`;

  $("#cp-send").onclick = () => sendMessage("agent", r.reply);
  $("#cp-edit").onclick = () => { $("#input").value = r.reply; $("#input").focus(); };
  checkDraft(r.reply, "send");
}

/* ---------------- 知识库 ---------------- */
function initKbProjects() {
  const sel = $("#kb-project");
  const current = S.kbProject || sel.value;
  sel.innerHTML = Object.entries(S.projects)
    .map(([id, p]) => `<option value="${id}">${esc(p.name)}</option>`).join("");
  if (current && S.projects[current]) {
    sel.value = current;
    S.kbProject = current;
  } else {
    S.kbProject = sel.value;
  }
}

async function loadKb() {
  if (!S.kbProject) initKbProjects();
  if (!S.kbProject) return;
  const params = new URLSearchParams({ project: S.kbProject, kind: $("#kb-kind").value });
  const q = $("#kb-search").value.trim();
  const scope = $("#kb-scope").value;
  const status = $("#kb-status").value;
  if (q) params.set("q", q);
  if (scope) params.set("scope", scope);
  if (status) params.set("status", status);
  try {
    const r = await api(`/api/kb?${params.toString()}`);
    S.kb = r;
    renderKb();
  } catch (e) {
    $("#kb-entries").innerHTML = `<tr><td colspan="6" class="err">知识库加载失败：${esc(e.message)}</td></tr>`;
  }
}

function renderKb() {
  const stats = S.kb.stats || {};
  const status = stats.status || {};
  $("#kb-summary").innerHTML = `
    <span><b>${stats.entries || 0}</b> 条知识</span>
    <span><b>${status.confirmed || 0}</b> 已确认</span>
    <span><b>${status.pending || 0}</b> 待确认</span>
    <span><b>${status.draft || 0}</b> 草稿</span>
    <span><b>${stats.sources || 0}</b> 个来源片段</span>`;

  const entries = S.kb.entries || [];
  $("#kb-entries").innerHTML = entries.length ? entries.map((e) => `
    <tr data-id="${esc(e.id)}">
      <td><span class="badge ${esc(e.scope.split(":")[0])}">${esc(e.scope.toUpperCase())}</span></td>
      <td>
        <select class="kb-mini kb-status-set" data-id="${esc(e.id)}">
          ${Object.entries(KB_STATUS).map(([k, v]) =>
            `<option value="${k}" ${e.status === k ? "selected" : ""}>${v}</option>`).join("")}
        </select>
      </td>
      <td>
        <select class="kb-mini kb-visibility-set" data-id="${esc(e.id)}">
          ${Object.entries(KB_VISIBILITY).map(([k, v]) =>
            `<option value="${k}" ${e.visibility === k ? "selected" : ""}>${v}</option>`).join("")}
        </select>
      </td>
      <td><b>${esc(e.q)}</b><div class="kb-meta">${esc(intentName(e.intent))} · ${esc(e.id)}</div></td>
      <td class="ans">${esc(e.a)}</td>
      <td>${esc(e.source?.name || "未标注")}
        <div class="kb-meta">${esc(e.source?.locator || e.source_id || "")}</div></td>
    </tr>`).join("") : `<tr><td colspan="6" class="empty">没有匹配的知识条目</td></tr>`;

  $("#btn-kb-new").hidden = !can("knowledge.write");
  $$(".kb-mini").forEach(el => el.disabled = !can("knowledge.write"));
  $$(".kb-status-set").forEach((el) => el.onchange = () => updateKbEntry(el.dataset.id, "status", el.value));
  $$(".kb-visibility-set").forEach((el) => el.onchange = () => updateKbEntry(el.dataset.id, "visibility", el.value));

  const sources = S.kb.sources || [];
  $("#kb-source-count").textContent = `${sources.length} 个`;
  $("#kb-sources").innerHTML = sources.length ? sources.slice(0, 160).map((s) => `
    <details class="kb-source">
      <summary>
        <span>${esc(s.title || s.id)}</span>
        <span class="kb-source-path">${esc((s.path || []).join(" / "))}</span>
      </summary>
      <div class="kb-source-meta">${esc(s.source?.name || "")} · ${esc(KB_STATUS[s.status] || "草稿")} · ${esc(s.id)}</div>
      <pre>${esc(s.text || "")}</pre>
    </details>`).join("") +
    (sources.length > 160 ? `<div class="empty">仅显示前 160 个来源片段，请用搜索缩小范围</div>` : "")
    : `<div class="empty">没有匹配的来源片段</div>`;
}

async function updateKbEntry(id, key, value) {
  try {
    await api("/api/kb/update", { project: S.kbProject, id, patch: { [key]: value } });
    toast(key === "status" ? `状态已更新为${KB_STATUS[value]}` : `可见性已更新为${KB_VISIBILITY[value]}`);
    await loadKb();
  } catch (e) {
    toast("更新失败：" + e.message);
  }
}

async function saveKbEntry(ev) {
  ev.preventDefault();
  const q = $("#kb-form-q").value.trim();
  const a = $("#kb-form-a").value.trim();
  if (!q || !a) return toast("问题和答案不能为空");
  const keywords = $("#kb-form-keywords").value
    .split(/[,，;；\s]+/).map((s) => s.trim()).filter(Boolean);
  const entry = {
    scope: $("#kb-form-scope").value,
    status: $("#kb-form-status").value,
    visibility: $("#kb-form-visibility").value,
    intent: $("#kb-form-intent").value.trim() || "other",
    source: { type: "manual", name: $("#kb-form-source").value.trim() || "手工录入" },
    q, a, keywords,
  };
  try {
    const r = await api("/api/kb/entry", { project: S.kbProject, entry });
    toast(r.created ? "知识已写入" : "知识已更新");
    $("#kb-form").reset();
    $("#kb-form").hidden = true;
    await loadKb();
  } catch (e) {
    toast("保存失败：" + e.message);
  }
}

/* ---------------- 发送前守卫 ---------------- */
function sessionGuardContext(draft = "") {
  const d = S.detail || {};
  return {
    project: d.project,
    session_id: d.id,
    agent: d.agent || "",
    channel: d.channel || "",
    current_player_id: d.player_id || "",
    customer_text: (d.messages || []).filter((m) => m.role === "customer").map((m) => m.text).join("\n"),
    previous_agent_messages: (d.messages || []).filter((m) => m.role === "agent").map((m) => m.text),
    screenshot_text: d.evidence_context?.screenshot_text || "",
    screenshot_projects: d.evidence_context?.screenshot_projects || [],
    draft,
    stage: "send",
  };
}

async function checkDraft(draft, stage = "send", extra = {}) {
  if (!S.detail) return null;
  try {
    const result = await api("/api/guard/check", { ...sessionGuardContext(draft), stage, ...extra });
    renderGuard(result);
    return result;
  } catch (e) {
    const box = $("#guard-box");
    box.hidden = false;
    box.className = "guard-box has-error";
    box.textContent = "发送前检查失败：" + e.message;
    return null;
  }
}

function renderGuard(result) {
  S.guard = result;
  const box = $("#guard-box");
  const issues = result?.issues || [];
  if (!issues.length) {
    box.hidden = false;
    box.className = "guard-box guard-ok";
    box.innerHTML = `<b>发送前检查通过</b><span>未命中当前公司质检标准中的风险项</span>`;
    return;
  }
  box.hidden = false;
  box.className = `guard-box ${result.blocked ? "has-block" : "has-warn"}`;
  box.innerHTML = `<div class="guard-title">${result.blocked ? "禁止继续" : "请核对"} · ${issues.length} 项</div>` +
    issues.map((i) => `
      <div class="guard-issue ${esc(i.severity)}">
        <b>${esc(i.title)}</b>
        <span>${esc(localizeReason(i.evidence))}</span>
        <em>${esc(i.action)}</em>
        ${i.code === "FOLLOWUP_PENDING" ? `<button class="ghost guard-followup-create">创建回访待办</button>` : ""}
      </div>`).join("");
  $$(".guard-followup-create").forEach((el) => el.onclick = createFollowupPrompt);
}

async function createFollowupPrompt() {
  if (!S.detail) return;
  const customerText = (S.detail.messages || []).filter((m) => m.role === "customer").map((m) => m.text).at(-1) || "";
  const content = window.prompt("回访内容", customerText);
  if (!content) return;
  const due_at = window.prompt("到期时间，留空按回复中的时限自动计算", "");
  try {
    await api("/api/followup/create", {
      project: S.detail.project,
      session_id: S.detail.id,
      player_id: S.detail.player_id,
      customer: S.detail.customer_name,
      agent: S.detail.agent,
      channel: S.detail.channel,
      content,
      due_at,
    });
    toast("回访待办已创建");
  } catch (e) {
    toast("创建失败：" + e.message);
  }
}

/* ---------------- 实时错字与错误点 ---------------- */
function monitorPlatformName(value) {
  return MONITOR_PLATFORM_CN[value] || value || "未标注平台";
}

function monitorTime(value) {
  if (!value) return "-";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function initMonitorAgents(data) {
  const select = $("#monitor-agent");
  const current = select.value;
  select.innerHTML = `<option value="">全部坐席</option>` +
    (data.all_agents || []).map((name) => (
      `<option value="${esc(name)}">${esc(name)}</option>`
    )).join("");
  select.value = (data.all_agents || []).includes(current) ? current : "";
}

function monitorModeConfig() {
  if (S.monitorMode === "draft") {
    return {
      mode: "draft",
      title: "草稿质检问题（发送前提醒）",
      sub: "客服输入草稿时插件实时提醒的错别字、术语与风险点。",
      note: "这里记录的是发送前拦截/提醒，不代表消息已发出；与「已发送质检」严格分开统计。",
      hint: "草稿质检：客服输入草稿时实时提醒，不计入已发出问题。",
      trendSub: "按日查看草稿提醒数量，快速发现集中异常。",
      empty: "当前筛选范围还没有草稿质检提醒。",
      kpiFirst: "草稿提醒问题点",
    };
  }
  return {
    mode: "sent",
    title: "已发送消息质检问题",
    sub: "实时记录客服已发送消息中的错别字、术语错写和其他风险点。",
    note: "这里只记录客服已发送消息触发的质检问题，用于教练与复盘。完整客户会话不会写入监控记录。",
    hint: "A/B/C 全部先进入质检复核；质检员确认后，每一条正式结果都会发送到内部飞书群，未确认的 AI 线索不刷群。",
    trendSub: "按日查看已发送问题数量，快速发现集中异常。",
    empty: "当前筛选范围还没有已发送质检问题。",
    kpiFirst: "已发送问题点",
  };
}

async function loadMonitor() {
  const request = ++S.monitorRequest;
  const profile = monitorModeConfig();
  const params = new URLSearchParams({
    days: $("#monitor-days").value,
    state: profile.mode,
    project: $("#monitor-project").value,
  });
  const agent = $("#monitor-agent").value;
  const platform = $("#monitor-platform").value;
  const level = $("#monitor-level").value;
  if (agent) params.set("agent", agent);
  if (platform) params.set("platform", platform);
  if (level) params.set("level", level);
  try {
    const tasks = [api(`/api/monitor/summary?${params.toString()}`)];
    if (profile.mode === "sent") {
      tasks.push(api("/api/agent-metrics/summary?days=1").catch(() => null));
    }
    const [data, metrics] = await Promise.all(tasks);
    if (request !== S.monitorRequest) return;
    projectOptions($("#monitor-project"), data.projects || []);
    S.monitor = data;
    S.agentMetrics = metrics || null;
    api("/api/feishu/reports/status")
      .then((reportStatus) => {
        const statusNode = $("#feishu-report-status");
        if (statusNode) {
          statusNode.textContent = reportStatus.enabled
            ? `飞书定时总结：${reportStatus.hourly}；${reportStatus.daily}。`
            : "飞书定时总结尚未启用。";
        }
      })
      .catch(() => {});
    renderMonitor(data, metrics || {});
  } catch (error) {
    if (request !== S.monitorRequest) return;
    $("#eventIndex").replaceChildren();
    $("#serviceMetrics").hidden = true;
    for (const id of ["monitor-kpis", "monitor-trend", "monitor-breakdown", "monitor-summary"]) {
      document.getElementById(id).replaceChildren();
    }
    $("#monitor-events").innerHTML =
      `<div class="err">实时监控加载失败：${esc(error.message)}</div>`;
  }
}

function monitorDistribution(title, items, labelFn) {
  const max = Math.max(1, ...(items || []).map((item) => item.count || 0));
  return `
    <div class="qa-section-title">${esc(title)}</div>
    <div class="qa-dist">${(items || []).slice(0, 10).map((item) => `
      <div>
        <span title="${esc(labelFn(item))}">${esc(labelFn(item))}</span>
        <i><b style="width:${Math.round(((item.count || 0) / max) * 100)}%"></b></i>
        <em>${item.count || 0}</em>
      </div>`).join("") || `<div class="empty-inline">暂无数据</div>`}</div>`;
}

function renderMonitor(data, metrics = {}) {
  const profile = monitorModeConfig();
  const totals = data.totals || {};
  const levels = Object.fromEntries(
    (data.by_level || []).map((item) => [item.level, item.count]),
  );
  initMonitorAgents(data);
  const titleNode = $("#monitor-list-title");
  if (titleNode) titleNode.textContent = profile.title;
  const subNode = $("#monitor-list-sub");
  if (subNode) subNode.textContent = profile.sub;
  const noteNode = $("#monitor-main-note");
  if (noteNode) noteNode.textContent = profile.note;
  const hintNode = $("#monitor-mode-hint");
  if (hintNode) hintNode.textContent = profile.hint;
  const trendSubNode = $("#monitor-trend-sub");
  if (trendSubNode) trendSubNode.textContent = profile.trendSub;
  const metricTotals = metrics.totals || {};
  const satisfaction = metricTotals.satisfaction || {};
  const durationText = (value) => {
    if (value === null || value === undefined) return "暂无";
    const seconds = Number(value);
    return seconds >= 60 ? `${(seconds / 60).toFixed(1)} 分钟` : `${Math.round(seconds)} 秒`;
  };
  const extraKpis = profile.mode === "sent" ? `
    <div class="qa-kpi"><span>首响（全员近 24 小时）</span><b>${esc(durationText(metricTotals.first_response_avg_sec))}</b>
      <em>${metricTotals.responses_observed || 0} 次可观测回复</em></div>
    <div class="qa-kpi"><span>均响（全员近 24 小时）</span><b>${esc(durationText(metricTotals.avg_response_sec))}</b>
      <em>接待 ${metricTotals.receptions || 0} 个会话</em></div>
    <div class="qa-kpi"><span>满意度（全员官方导出）</span><b>${satisfaction.rate === null || satisfaction.rate === undefined ? "--" : `${satisfaction.rate}%`}</b>
      <em>${satisfaction.satisfied || 0}/${satisfaction.rated || 0} 条好评${satisfaction.as_of ? ` · 更新 ${esc(satisfaction.as_of)}` : ""}</em></div>` : "";
  $("#monitor-kpis").innerHTML = `
    <div class="qa-kpi"><span>${profile.kpiFirst}</span><b>${totals.issues || 0}</b>
      <em>${totals.events || 0} 次检查触发提醒</em></div>
    <div class="qa-kpi warn"><span>错别字 / 术语错写</span><b>${totals.typos || 0}</b>
      <em>可在插件侧栏核对术语</em></div>
    <div class="qa-kpi"><span>其他错误点</span><b>${totals.other_issues || 0}</b>
      <em>安全、流程、表达与业务风险</em></div>
    <div class="qa-kpi"><span>涉及坐席</span><b>${totals.agents || 0}</b>
      <em>${totals.unknown_agents || 0} 条未识别坐席</em></div>
    <div class="qa-kpi ${levels.A ? "danger" : ""}"><span>A 类红线</span><b>${levels.A || 0}</b>
      <em>B 类 ${levels.B || 0} · C 类 ${levels.C || 0}</em></div>
    `;
  $("#serviceMetrics").hidden = !extraKpis;
  $("#serviceMetrics").innerHTML = extraKpis;

  $("#monitor-summary").innerHTML = `
    <span><b>${data.days}</b> 天范围</span>
    <span><b>${totals.issues || 0}</b> 个错误点</span>
    <span><b>${totals.typos || 0}</b> 个错字类问题</span>
    <span><b>${totals.unknown_agents || 0}</b> 条坐席待识别</span>`;

  const events = data.recent || [];
  const index = $("#eventIndex");
  const reader = $("#monitor-events");
  const selected = index.querySelector('[aria-current="true"]')?.dataset.id;
  const focused = index.contains(document.activeElement);
  const previousScroll = index.scrollTop;
  const key = event => String(event.id || event.client_event_id || [event.received_at, event.agent, event.conversation_key].join("|"));
  index.innerHTML = events.map((event, i) => {
    const grade = ["A", "B", "C"].find(l => event.counts?.[l]) || event.issues?.[0]?.level || "–";
    const lead = event.issues?.find(issue => issue.level === grade) || event.issues?.[0];
    return `<button data-id="${esc(key(event))}" data-row="${i}">
      <span class="severity ${esc(grade)}">${esc(grade)}</span>
      <b>${esc(event.agent || "未识别坐席")}</b>
      <time>${esc(monitorTime(event.received_at))}</time>
      <small>${esc(lead?.name || event.draft_excerpt || "查看详情")}</small>
    </button>`;
  }).join("");
  function selectEvent(i) {
    Array.from(index.children).forEach((button, j) => {
      button.setAttribute("aria-current", String(i === j));
      button.tabIndex = i === j ? 0 : -1;
    });
    const event = events[i];
    if (!event) {
      reader.innerHTML = `<div class="empty">${esc(profile.empty)}</div>`;
      return;
    }
    const issues = event.issues || [];
    const counts = event.counts || {};
    const unknownAgent = !event.agent || event.agent === "未识别坐席";
    const detail = `
      <article class="monitor-event">
        <div class="monitor-event-head">
          <b class="${unknownAgent ? "monitor-agent-empty" : ""}">${esc(event.agent || "未识别坐席")}</b>
          <span class="badge l1">${esc(monitorPlatformName(event.platform))}</span>
          ${counts.A ? `<span class="badge escalate">A ${counts.A}</span>` : ""}
          ${counts.B ? `<span class="badge suggest">B ${counts.B}</span>` : ""}
          ${counts.C ? `<span class="badge l0">C ${counts.C}</span>` : ""}
          <span class="muted">${esc(monitorTime(event.received_at))}</span>
        </div>
        <div class="monitor-event-meta">
          ${esc(event.project || "未识别项目")} · ${esc(event.page_path || "")}
        </div>
        <h3>${profile.mode === "sent" ? "发送内容" : "草稿内容"}</h3>
        <div class="monitor-draft">${esc(event.draft_excerpt || "（草稿为空）")}</div>
        <h3>命中问题 · ${issues.length}</h3><div class="monitor-issues">${issues.map((issue) => `
          <div class="monitor-issue ${issue.kind === "typo" ? "typo" : ""}">
            <span class="badge ${issue.level === "A" ? "escalate" : issue.level === "B" ? "suggest" : "l0"} level">${esc(issue.level)}</span>
            <div>
              <b>${esc(issue.name || issue.id)}</b>
              <span class="muted"> · ${esc(issue.category || "其他")}</span>
              <p>${esc(issue.message || "")}</p>
              ${issue.evidence ? `<div class="monitor-issue-evidence">命中：${esc(issue.evidence)}${issue.replacement ? ` → ${esc(issue.replacement)}` : ""}</div>` : ""}
            </div>
          </div>`).join("")}</div>
      </article>`;
    if (reader.renderedDetail !== detail || !reader.querySelector(".monitor-event")) {
      reader.innerHTML = detail;
      reader.renderedDetail = detail;
      reader.scrollTop = 0;
    }
  }
  index.onclick = e => {
    const button = e.target.closest("button");
    if (button) selectEvent(Number(button.dataset.row));
  };
  index.onkeydown = e => {
    if (!["ArrowDown", "ArrowUp"].includes(e.key)) return;
    e.preventDefault();
    const next = e.key === "ArrowDown" ? e.target.nextElementSibling : e.target.previousElementSibling;
    next?.click();
    next?.focus();
  };
  const match = events.findIndex(e => key(e) === selected);
  const active = Math.max(0, match);
  selectEvent(active);
  index.scrollTop = match < 0 ? 0 : previousScroll;
  if (focused) index.children[active]?.focus({preventScroll:true});

  const maxTrend = Math.max(1, ...(data.trend || []).map((item) => item.count || 0));
  $("#monitor-trend").innerHTML = `
    <div class="qa-section-title">每日问题趋势</div>
    <div class="trend-chart">${(data.trend || []).map((item) => `
      <div class="trend-col" title="${esc(item.date)} · ${item.count} 个错误点">
        <i style="height:${Math.max(8, Math.round((item.count / maxTrend) * 100))}%"></i>
        <span>${esc((item.date || "").slice(5))}</span>
      </div>`).join("") || `<div class="empty-inline">暂无趋势数据</div>`}</div>`;

  $("#monitor-breakdown").innerHTML =
    monitorDistribution("高频错误点", data.by_issue, (item) => item.name) +
    monitorDistribution("问题分类", data.by_category, (item) => item.category) +
    monitorDistribution("坐席分布", data.by_agent, (item) => item.agent) +
    monitorDistribution("平台分布", data.by_platform, (item) => monitorPlatformName(item.platform));
}

/* ---------------- 接待类型分析 ---------------- */
const RECEPTION_PLATFORM_CN = { qiyu: "七鱼", udesk: "UD" };

function receptionQuery() {
  const params = new URLSearchParams();
  const start = $("#reception-start")?.value || "";
  const end = $("#reception-end")?.value || "";
  if (start) params.set("start", start);
  if (end) params.set("end", end);
  params.set("platform", $("#reception-platform")?.value || "all");
  params.set("project", $("#reception-project")?.value || "all");
  const hour = $("#reception-hour")?.value || "";
  if (hour) params.set("hour", hour);
  if ($("#reception-valid-only")?.checked) params.set("only_valid", "1");
  return params;
}

function receptionSeconds(value) {
  if (value === null || value === undefined || value === "") return "--";
  const number = Number(value);
  return Number.isFinite(number) ? `${number.toFixed(1)} 秒` : "--";
}

async function loadReception() {
  try {
    let data = await api(`/api/reception/analysis?${receptionQuery().toString()}`);
    if (!S.receptionInitialized && data.available?.dates?.length) {
      S.receptionInitialized = true;
      const startNode = $("#reception-start");
      const endNode = $("#reception-end");
      if (!startNode.value) startNode.value = data.range.start || data.available.end;
      if (!endNode.value) endNode.value = data.range.end || data.available.end;
      for (const node of [startNode, endNode]) {
        node.min = data.available.start;
        node.max = data.available.end;
      }
      data = await api(`/api/reception/analysis?${receptionQuery().toString()}`);
    }
    S.reception = data;
    renderReception(data);
    loadReceptionBoard();
  } catch (error) {
    const note = $("#reception-note");
    if (note) note.textContent = `接待分析加载失败：${error.message}`;
  }
}

function renderReception(data) {
  const totals = data.totals || {};
  const range = data.range || {};
  const top = totals.top_category;
  const noteParts = [];
  if (range.start) noteParts.push(`统计范围 ${range.start} ~ ${range.end}`);
  if (data.hour_filter) noteParts.push(`小时筛选 ${data.hour_filter}:00 这一小时`);
  if (data.methodology) noteParts.push(`口径：${data.methodology}`);
  if (data.available?.start) noteParts.push(`数据可用 ${data.available.start} ~ ${data.available.end}`);
  const today = new Date().toLocaleDateString("sv-SE");
  if (data.available?.end && data.available.end < today) {
    noteParts.push(`今天 ${today} 的接待数据尚未入库，当前显示最新可用数据`);
  }
  if (data.sources?.length) noteParts.push(`来源文件：${data.sources.join("、")}`);
  if (data.capture_notes?.length) {
    noteParts.push(data.capture_notes.map((item) => item.note).filter(Boolean).join("；"));
  }
  if (totals.unclassified) noteParts.push(`未分类 ${totals.unclassified} 条（UD 导出需包含「业务收集分类」列）`);
  $("#reception-note").textContent = noteParts.join(" · ") || "暂无接待数据";

  const projectSelect = $("#reception-project");
  if (projectSelect) {
    const current = S.receptionProject || projectSelect.value || "all";
    const options = data.project_options || [];
    projectSelect.innerHTML = `<option value="all">全部项目</option>` + options.map((item) =>
      `<option value="${esc(item.name)}">${esc(item.name)}（${item.count}）</option>`).join("");
    projectSelect.value = options.some((item) => item.name === current) ? current : "all";
    S.receptionProject = projectSelect.value;
  }
  const hourSelect = $("#reception-hour");
  if (hourSelect) {
    const current = S.receptionHour || hourSelect.value || "";
    const options = data.hour_options || [];
    hourSelect.innerHTML = `<option value="">全部小时（当天累计）</option>` + options.map((item) =>
      `<option value="${esc(item.value)}">${esc(item.label.slice(0, 10))} ${esc(item.label.slice(11))}（${item.count}）</option>`).join("");
    hourSelect.value = options.some((item) => item.value === current) ? current : "";
    S.receptionHour = hourSelect.value;
  }

  $("#reception-kpis").innerHTML = `
    <div class="qa-kpi"><span>接待会话总数</span><b>${totals.sessions || 0}</b>
      <em>${totals.categories || 0} 个类型</em></div>
    <div class="qa-kpi"><span>有效会话</span><b>${totals.valid || 0}</b>
      <em>无效 ${totals.invalid || 0}</em></div>
    <div class="qa-kpi"><span>日均接待</span><b>${totals.avg_daily || 0}</b>
      <em>${(data.daily || []).length} 天</em></div>
    <div class="qa-kpi"><span>占比最高类型</span><b class="reception-top-name">${esc(top ? top.name : "--")}</b>
      <em>${top ? `${top.count} 条 · ${top.share}%` : "暂无"}</em></div>
    <div class="qa-kpi"><span>整体首次响应</span><b>${receptionSeconds(totals.first_response_avg_sec)}</b>
      <em>${totals.first_response_samples || 0} 条有效样本</em></div>
    <div class="qa-kpi"><span>整体平均响应</span><b>${receptionSeconds(totals.avg_response_avg_sec)}</b>
      <em>${totals.avg_response_samples || 0} 条有效样本</em></div>
    <div class="qa-kpi"><span>未分类会话</span><b>${totals.unclassified || 0}</b>
      <em>未匹配到分类字段</em></div>`;

  const categories = data.by_category || [];
  $("#reception-categories").innerHTML = categories.length ? `
    <div class="reception-row reception-head-row">
      <span>类型（分类路径）</span><span></span><span>会话数</span><span>占比</span>
    </div>` + categories.map((item) => `
    <div class="reception-row" title="${esc(item.name)}">
      <div class="reception-name"><span class="reception-name-text">${esc(item.name)}</span></div>
      <div class="reception-bar"><i style="width:${Math.max(2, Math.min(100, Number(item.share) || 0))}%"></i></div>
      <div class="reception-count">${item.count}</div>
      <div class="reception-share">${item.share}%</div>
    </div>`).join("") : `<div class="empty">当前范围暂无分类数据</div>`;

  const daily = data.daily || [];
  $("#reception-daily").innerHTML = daily.length ? daily.map((day) => `
    <article class="reception-day">
      <div class="reception-day-head">
        <b>${esc(day.date)}</b>
        <span>接待 <b>${day.total}</b> · 有效 <b>${day.valid}</b> · ${day.types} 种类型</span>
        <button class="ghost reception-day-btn" type="button" data-date="${esc(day.date)}">只看这天</button>
      </div>
      <div class="reception-day-types">
        ${(day.top || []).map((item) => `
          <div class="reception-type-chip" title="${esc(item.name)}">
            <span>${esc(item.name)}</span><em>${item.count} · ${item.share}%</em>
          </div>`).join("")}
      </div>
    </article>`).join("") : `<div class="empty">当前范围暂无每日数据</div>`;

  $$("#reception-daily [data-date]").forEach((button) => {
    button.onclick = () => {
      $("#reception-start").value = button.dataset.date;
      $("#reception-end").value = button.dataset.date;
      S.receptionProject = $("#reception-project").value || "all";
      loadReception();
    };
  });
}

/* ---------------- 人员接待看板（接待量 / 首响 / 均响 / 绝对满意度） ---------------- */
function boardSeconds(value) {
  if (value === null || value === undefined || value === "") return "--";
  const number = Number(value);
  if (!Number.isFinite(number)) return "--";
  if (number < 60) return `${Math.round(number)} 秒`;
  const minutes = Math.floor(number / 60);
  const seconds = Math.round(number - minutes * 60);
  return `${minutes} 分 ${String(seconds).padStart(2, "0")} 秒`;
}

function boardPercent(value) {
  if (value === null || value === undefined || value === "") return "--";
  const number = Number(value);
  return Number.isFinite(number) ? `${number.toFixed(1)}%` : "--";
}

function receptionBoardTable(rows) {
  const key = $("#agentSort").value;
  const keyword = $("#agentSearch").value.trim().toLowerCase();
  const agents = (rows || []).filter(row => (row.agent || "未识别").toLowerCase().includes(keyword));
  agents.sort((a,b) => {
    if (a[key] == null || b[key] == null) return Number(a[key] == null) - Number(b[key] == null);
    return (key === "absolute_satisfaction" ? 1 : -1) * (a[key] - b[key]);
  });
  if (!agents || !agents.length) {
    return `<div class="empty">该业务当前筛选范围暂无人员接待数据</div>`;
  }
  return `<div class="reception-board-scroll"><table class="reception-agents-table">
    <thead><tr>
      <th>#</th><th>人员</th><th>接待量</th><th>首响</th><th>均响</th>
      <th>满意 / 评价</th><th>绝对满意度</th>
    </tr></thead>
    <tbody>${agents.map((item, index) => `
      <tr>
        <td class="reception-agent-rank">${index + 1}</td>
        <td class="reception-agent-name">${esc(item.agent || "未识别")}</td>
        <td><b>${item.receptions || 0}</b></td>
        <td><b>${boardSeconds(item.first_response_avg_sec)}</b><em>${item.first_response_samples || 0} 样本</em></td>
        <td><b>${boardSeconds(item.avg_response_avg_sec)}</b><em>${item.avg_response_samples || 0} 样本</em></td>
        <td><b>${item.satisfied || 0} / ${item.rated || 0}</b></td>
        <td><b>${boardPercent(item.absolute_satisfaction)}</b></td>
      </tr>`).join("")}</tbody>
  </table></div>`;
}

function renderReceptionBoard(data) {
  const totals = data.totals || {};
  const warnNode = $("#reception-board-warn");
  if (warnNode) {
    let text = "";
    const coverage = data.udesk_satisfaction_coverage;
    if (coverage === "missing") {
      text = "UD 当前筛选范围的导出缺少「满意度-服务评价」列，UD 侧绝对满意度暂按 0 计；七鱼侧正常。";
    } else if (coverage === "partial") {
      text = "UD 当前筛选范围只有部分日期包含满意度字段，UD 侧绝对满意度可能偏低。";
    }
    warnNode.hidden = !text;
    warnNode.textContent = text;
  }
  const kpiNode = $("#reception-board-kpis");
  if (kpiNode) {
    kpiNode.innerHTML = `
      <div class="qa-kpi"><span>接待量</span><b>${totals.receptions || 0}</b>
        <em>当前筛选范围</em></div>
      <div class="qa-kpi"><span>首响</span><b>${boardSeconds(totals.first_response_avg_sec)}</b>
        <em>${totals.first_response_samples || 0} 条有效样本</em></div>
      <div class="qa-kpi"><span>均响</span><b>${boardSeconds(totals.avg_response_avg_sec)}</b>
        <em>${totals.avg_response_samples || 0} 条有效样本</em></div>
      <div class="qa-kpi"><span>绝对满意度</span><b>${boardPercent(totals.absolute_satisfaction)}</b>
        <em>满意 ${totals.satisfied || 0} / 接待 ${totals.receptions || 0}</em></div>`;
  }
  const panel = $("#reception-board-panels");
  if (!panel) return;
  const projects = data.by_project || [];
  panel.className = projects.length === 1 ? "reception-board-panels single" : "reception-board-panels";
  panel.innerHTML = projects.map((project) => {
    const stats = project.stats || {};
    const platforms = (project.platforms || []).map((item) =>
      `${RECEPTION_PLATFORM_CN[item.platform] || item.platform} ${item.count}`).join(" · ");
    return `<article class="reception-board-card">
      <div class="reception-board-card-head">
        <h3>${esc(project.name)}</h3>
        <span class="muted">接待 ${stats.receptions || 0} · 首响 ${boardSeconds(stats.first_response_avg_sec)} · 均响 ${boardSeconds(stats.avg_response_avg_sec)} · 绝对满意度 ${boardPercent(stats.absolute_satisfaction)}${platforms ? " · " + platforms : ""}</span>
      </div>
      ${receptionBoardTable(project.agents)}
    </article>`;
  }).join("") || `<div class="empty">当前筛选范围暂无人员接待数据</div>`;
}

async function loadReceptionBoard() {
  if (!can("board")) return;
  try {
    const data = await api(`/api/reception/board?${receptionQuery().toString()}`);
    renderReceptionBoard(data);
    $("#agentSearch").oninput = $("#agentSort").onchange = () => renderReceptionBoard(data);
  } catch (error) {
    const warnNode = $("#reception-board-warn");
    if (warnNode) {
      warnNode.hidden = false;
      warnNode.textContent = `人员接待看板加载失败：${error.message}`;
    }
  }
}

function renderReceptionSync(status) {
  const node = $("#reception-sync-status");
  const button = $("#btn-reception-sync");
  if (!node) return;
  const state = status?.state || {};
  const errors = state.errors || {};
  const counts = state.counts || {};
  if (status?.in_progress) {
    node.textContent = "正在从七鱼和 UD 抓取当天数据，请稍候…";
  } else if (state.status === "success") {
    node.textContent = `每小时自动同步正常 · 最近成功 ${String(state.last_success_at || "").replace("T", " ").slice(0, 16)} · 七鱼 ${counts.qiyu || 0} / UD ${counts.udesk || 0}`;
  } else if (state.status === "partial") {
    const failed = Object.entries(errors).map(([key, value]) =>
      `${key === "qiyu" ? "七鱼" : "UD"}：${value}`).join("；");
    node.textContent = `部分平台同步成功 · 七鱼 ${counts.qiyu || 0} / UD ${counts.udesk || 0}${failed ? " · " + failed : ""}`;
  } else if (state.status === "error") {
    node.textContent = `最近同步失败：${state.error || "未知错误"}`;
  } else {
    node.textContent = `每小时第 5 分钟自动抓取一次 · 下次 ${String(status?.next_run_at || "").replace("T", " ").slice(0, 16)}`;
  }
  if (button) {
    button.hidden = !canAny("monitor.all", "qa.review", "accounts.manage");
    button.disabled = Boolean(status?.in_progress);
  }
}

async function loadReceptionSyncStatus(poll = false) {
  try {
    const status = await api("/api/reception/sync/status");
    S.receptionSync = status;
    renderReceptionSync(status);
    if (status.in_progress) {
      clearTimeout(S.receptionSyncTimer);
      S.receptionSyncTimer = setTimeout(() => loadReceptionSyncStatus(true), 1800);
    } else if (poll) {
      await loadReception();
    }
  } catch (error) {
    const node = $("#reception-sync-status");
    if (node) node.textContent = `同步状态加载失败：${error.message}`;
  }
}

async function runReceptionSync() {
  const button = $("#btn-reception-sync");
  if (button) button.disabled = true;
  try {
    await api("/api/reception/sync/run", {
      date: new Date().toLocaleDateString("sv-SE"),
    });
    toast("已开始同步七鱼和 UD 接待数据");
    await loadReceptionSyncStatus();
  } catch (error) {
    toast(`同步失败：${error.message}`);
    if (button) button.disabled = false;
  }
}

/* ---------------- AI 数字主管 ---------------- */
function fillSupervisorHours() {
  for (const sel of [$("#sup-start"), $("#sup-end")]) {
    if (!sel || sel.options.length) continue;
    sel.innerHTML = Array.from({ length: 24 }, (_, i) =>
      `<option value="${i}">${String(i).padStart(2, "0")}:00</option>`).join("");
  }
}

async function loadSupervisor() {
  fillSupervisorHours();
  try {
    const data = await api("/api/supervisor");
    S.supervisor = data;
    const settings = data.settings || {};
    $("#sup-name").value = settings.name || "AI客服主管";
    $("#sup-persona").value = settings.persona_extra || "";
    $("#sup-start").value = String(settings.service_start_hour ?? 9);
    $("#sup-end").value = String(settings.service_end_hour ?? 18);
    renderSupervisorStatus(data);
  } catch (error) {
    const node = $("#supervisor-state-line");
    if (node) node.textContent = `数字主管状态加载失败：${error.message}`;
  }
}

function renderSupervisorStatus(data) {
  const bot = data.bot || {};
  const llm = data.llm || {};
  const settings = data.settings || {};
  const reports = data.reports || {};
  const hourly = reports.hourly_daily || {};
  const dual = reports.dual || {};
  const service = `${String(settings.service_start_hour ?? 9).padStart(2, "0")}:00-` +
    `${String(settings.service_end_hour ?? 18).padStart(2, "0")}:00`;
  $("#supervisor-kpis").innerHTML = `
    <div class="qa-kpi ${bot.running ? "" : "danger"}"><span>飞书机器人</span><b>${bot.running ? "已连接" : "未连接"}</b>
      <em>收 ${bot.messages || 0} · 回 ${bot.replies || 0}</em></div>
    <div class="qa-kpi ${llm.enabled ? "" : "warn"}"><span>大模型</span><b>${esc(llm.model || "未配置")}</b>
      <em>${llm.enabled ? "已启用" : "未启用"}${llm.error ? " · " + esc(llm.error) : ""}</em></div>
    <div class="qa-kpi"><span>服务时段</span><b>${service}</b>
      <em>自动播报仅在服务时段</em></div>
    <div class="qa-kpi"><span>自动播报</span><b>${dual.report_hour !== undefined ? `双版 ${String(dual.report_hour).padStart(2, "0")}:00` : "-"}</b>
      <em>小时报 ${hourly.enabled ? "开" : "关"} · 日报 ${hourly.daily || "-"}</em></div>`;
  const lines = [
    `机器人：${bot.running ? "长连接运行中" : "未运行"}${bot.last_error ? "（" + bot.last_error + "）" : ""}`,
    `上次小时报：${hourly.last_hourly || "暂无"} ｜ 上次日报：${hourly.last_daily || "暂无"}`,
    `双版通晒：草稿 ${dual.last_draft_day || "暂无"} ｜ 已发出 ${dual.last_sent_day || "暂无"}`,
  ];
  const node = $("#supervisor-state-line");
  if (node) node.textContent = lines.join(" · ");
}

async function saveSupervisor() {
  const status = $("#sup-save-status");
  status.textContent = "保存中…";
  try {
    await api("/api/supervisor/config", {
      settings: {
        name: $("#sup-name").value.trim(),
        persona_extra: $("#sup-persona").value.trim(),
        service_start_hour: Number($("#sup-start").value),
        service_end_hour: Number($("#sup-end").value),
      },
    });
    status.textContent = "已保存，立即生效";
    toast("数字主管配置已保存");
    loadSupervisor();
  } catch (error) {
    status.textContent = `保存失败：${error.message}`;
  }
}

async function testSupervisor() {
  const question = ($("#sup-question").value || "").trim() || "今天接待数据怎么样？最该盯什么？";
  const status = $("#sup-test-status");
  const answerNode = $("#sup-answer");
  status.textContent = "数字主管思考中…";
  answerNode.textContent = "";
  try {
    const res = await api("/api/supervisor/test", { question });
    answerNode.textContent = res.answer || "";
    status.textContent = res.ok ? "已完成" : "大模型未返回";
  } catch (error) {
    status.textContent = `失败：${error.message}`;
    answerNode.textContent = "";
  }
}

/* ---------------- 客户之声 ---------------- */
const VOC_STATUS = ["待确认", "处理中", "已修复", "已验证", "暂缓"];

function vocMetric(value, suffix = "") {
  return `${Number(value || 0).toLocaleString("zh-CN")}${suffix}`;
}

function vocPeriodLabel(grain) {
  return grain === "week" ? "周" : grain === "month" ? "月" : "日";
}

function updateVocExport() {
  const params = new URLSearchParams({
    grain: S.vocGrain,
    project: S.vocProject,
    start: $("#voc-start").value || "",
    end: $("#voc-end").value || "",
  });
  $("#voc-export").href = `/api/voc/export?${params.toString()}`;
  const dailyParams = new URLSearchParams({
    grain: "day",
    project: S.vocProject,
    start: $("#voc-start").value || "",
    end: $("#voc-end").value || "",
  });
  $("#voc-export-daily").href = `/api/voc/export?${dailyParams.toString()}`;
}

async function loadVoc() {
  if (!can("knowledge.read") || S.vocLoading) return;
  S.vocLoading = true;
  const params = new URLSearchParams({
    grain: S.vocGrain,
    project: S.vocProject,
    audience: S.vocAudience,
  });
  if ($("#voc-start").value) params.set("start", $("#voc-start").value);
  if ($("#voc-end").value) params.set("end", $("#voc-end").value);
  try {
    const data = await api(`/api/voc/summary?${params.toString()}`);
    S.voc = data;
    if (!$("#voc-start").value) $("#voc-start").value = data.range.start;
    if (!$("#voc-end").value) $("#voc-end").value = data.range.end;
    $("#voc-start").min = data.range.start;
    $("#voc-start").max = data.range.end;
    $("#voc-end").min = data.range.start;
    $("#voc-end").max = data.range.end;
    updateVocExport();
    renderVoc();
  } catch (error) {
    $("#voc-kpis").innerHTML = `<div class="err">客户之声加载失败：${esc(error.message)}</div>`;
  } finally {
    S.vocLoading = false;
  }
}

function renderVoc() {
  const data = S.voc;
  if (!data) return;
  const summary = data.summary || {};
  const trend = data.trend || [];
  const peak = trend.slice().sort((a, b) => b.total - a.total)[0];
  $("#voc-lede").textContent = `${data.project_name} · ${data.range.start && data.range.end ? data.range.start + " 至 " + data.range.end : "暂无统计周期"} · ${vocMetric(summary.sessions, " 个去重会话")}`;
  $("#voc-range-label").textContent = `${data.range.start.replaceAll("-", ".")} — ${data.range.end.replaceAll("-", ".")}`;
  $("#voc-trend-sub").textContent = `按${vocPeriodLabel(data.grain)}观察咨询量、项目差异和异常峰值。`;
  $("#voc-actions-title").textContent = data.grain === "day"
    ? "日度要甲方拍板"
    : data.grain === "week" ? "本周要甲方拍板" : "本月要甲方拍板";
  $("#voc-daily-label").textContent = `${(data.daily || []).length} 个自然日`;
  $("#voc-audience").hidden = !can("qa.review");
  $$("#voc-grain button").forEach((button) => button.classList.toggle("active", button.dataset.grain === data.grain));
  $$("#voc-audience button").forEach((button) => button.classList.toggle("active", button.dataset.audience === data.audience));
  $("#voc-project").value = data.project;
  $("#voc-quality-panel").hidden = data.audience !== "internal";

  if (peak) {
    const change = peak.change_pct == null ? "" : `，较上一${vocPeriodLabel(data.grain)} ${peak.change_pct >= 0 ? "+" : ""}${peak.change_pct}%`;
    $("#voc-alert").innerHTML = `<div class="voc-alert-box">
      <span><strong>${esc(peak.label)} 是当前峰值：</strong>${vocMetric(peak.total, " 个会话")}${change}。优先查看问题与证据，不要把热度等同于研发根因。</span>
      <span class="voc-pill p1">异常关注</span></div>`;
  } else {
    $("#voc-alert").innerHTML = "";
  }

  $("#voc-kpis").innerHTML = `
    <div class="voc-kpi"><span>去重会话</span><b>${vocMetric(summary.sessions)}</b><em>七鱼 ${summary.qiyu || 0} · UDesk ${summary.udesk || 0}</em></div>
    <div class="voc-kpi"><span>负向情绪</span><b>${summary.negative_rate || 0}%</b><em>${summary.negative || 0} 条 UDesk 抱怨/生气</em></div>
    <div class="voc-kpi"><span>报警会话</span><b>${summary.alarm_rate || 0}%</b><em>${summary.alarms || 0} 条超时、敏感词或满意度报警</em></div>
    <div class="voc-kpi"><span>已评价</span><b>${vocMetric(summary.rated)}</b><em>满意 ${summary.rated_satisfied || 0} 条，样本率需单独查看</em></div>
    <div class="voc-kpi"><span>七鱼一解率</span><b>${summary.first_resolution_rate == null ? "暂无样本" : `${summary.first_resolution_rate}%`}</b><em>仅统计七鱼可判定会话</em></div>`;

  renderVocTrend(trend, data.grain);
  renderVocDaily(data.daily || []);
  renderVocProjects(data.projects || []);
  renderVocActions(data.actions || []);
  renderVocIssues(data.issues || []);
  renderVocQuality(data.quality || {}, data.checksums || {});
}

function renderVocDaily(days) {
  if (!days.length) {
    $("#voc-daily").innerHTML = `<div class="voc-empty">当前范围没有日度数据</div>`;
    return;
  }
  $("#voc-daily").innerHTML = days.map((item) => {
    const leader = item.egg_duck >= item.speed_rush ? "超能下蛋鸭" : "一路狂飙";
    const change = item.change_pct == null
      ? "首日基准"
      : `较前一日 ${item.change_pct >= 0 ? "+" : ""}${item.change_pct}%`;
    return `<article class="voc-day-card">
      <header>
        <strong>${esc(item.label)}</strong>
        <span>${esc(change)}</span>
      </header>
      <div class="voc-day-total"><b>${vocMetric(item.total)}</b><span>总会话</span></div>
      <div class="voc-day-grid">
        <span><b>${vocMetric(item.egg_duck)}</b>下蛋鸭</span>
        <span><b>${vocMetric(item.speed_rush)}</b>狂飙</span>
        <span><b>${vocMetric(item.qiyu)}</b>七鱼</span>
        <span><b>${vocMetric(item.udesk)}</b>UDesk</span>
      </div>
      <div class="voc-day-risk">
        <span class="${item.negative ? "warn" : ""}">负向 ${item.negative}</span>
        <span class="${item.alarms ? "warn" : ""}">报警 ${item.alarms}</span>
        <span>主要项目 ${esc(leader)}</span>
      </div>
    </article>`;
  }).join("");
}

function renderVocTrend(trend, grain) {
  if (!trend.length) {
    $("#voc-trend").innerHTML = `<div class="voc-empty">当前范围没有会话</div>`;
    return;
  }
  const maxValue = Math.max(1, ...trend.flatMap((item) => [item.egg_duck, item.speed_rush]));
  $("#voc-trend").innerHTML = trend.map((item) => {
    const change = item.change_pct == null ? "基准" : `${item.change_pct >= 0 ? "+" : ""}${item.change_pct}%`;
    return `<div class="voc-trend-bucket" title="${esc(item.label)} · 总 ${item.total}">
      <div class="voc-bars">
        <div class="voc-bar" style="height:${Math.max(4, Math.round(item.egg_duck / maxValue * 100))}%"><b>${item.egg_duck}</b></div>
        <div class="voc-bar speed" style="height:${Math.max(4, Math.round(item.speed_rush / maxValue * 100))}%"><b>${item.speed_rush}</b></div>
      </div>
      <div class="voc-trend-label">${esc(item.label)}</div>
      <div class="voc-trend-total">${item.total}</div>
      <div class="voc-trend-change">${esc(change)}</div>
    </div>`;
  }).join("") + `
    <div class="voc-legend"><span><i></i>超能下蛋鸭</span><span><i class="speed"></i>一路狂飙</span></div>`;
}

function renderVocProjects(projects) {
  $("#voc-projects").innerHTML = projects.map((item) => `
    <article class="voc-project-card ${item.id === "speed_rush" ? "speed" : ""}">
      <header><strong>${esc(item.name)}</strong><b>${vocMetric(item.sessions)}</b></header>
      <p>七鱼 ${item.qiyu} · UDesk ${item.udesk} · 负向 ${item.negative_rate}% · 报警 ${item.alarm_rate}%</p>
      <p>主要业务影响：${item.id === "egg_duck"
        ? "星际资源与补偿、付费权益、账号访问"
        : "对局公平、下载转端、活动奖励与高价值玩家体验"}</p>
    </article>`).join("") || `<div class="voc-empty">当前范围没有项目数据</div>`;
}

function renderVocActions(actions) {
  const canEdit = S.voc?.audience === "internal" && can("qa.review");
  $("#voc-actions").innerHTML = actions.map((item) => `
    <article class="voc-action" data-action-id="${esc(item.id)}">
      <div class="voc-action-head">
        <strong>${esc(item.title)}</strong>
        <span class="voc-pill ${item.priority === "P1" ? "p1" : "p2"}">${esc(item.priority)}</span>
      </div>
      <p><b>业务影响：</b>${esc(item.impact)}</p>
      ${canEdit ? `<div class="voc-action-foot">
        <select class="voc-action-status">${VOC_STATUS.map((status) =>
          `<option ${item.status === status ? "selected" : ""}>${esc(status)}</option>`).join("")}</select>
        <input class="voc-action-owner" value="${esc(item.owner || "")}" placeholder="负责人">
        <input class="voc-action-due" type="date" value="${esc(item.due || "")}">
      </div>` : `<p><b>状态：</b>${esc(item.status || "待确认")} · <b>负责人：</b>${esc(item.owner || "待甲方确认")}</p>`}
    </article>`).join("") || `<div class="voc-empty">暂无待决策事项</div>`;
  if (canEdit) {
    $$(".voc-action").forEach((card) => {
      $$("select,input", card).forEach((control) => {
        control.onchange = () => updateVocAction(card.dataset.actionId, card);
      });
    });
  }
}

async function updateVocAction(id, card) {
  try {
    await api("/api/voc/action", {
      id,
      status: card.querySelector(".voc-action-status")?.value,
      owner: card.querySelector(".voc-action-owner")?.value,
      due: card.querySelector(".voc-action-due")?.value,
    });
    toast("客户之声决策状态已更新");
    await loadVoc();
  } catch (error) {
    toast("更新失败：" + error.message);
  }
}

function renderVocIssues(issues) {
  $("#voc-issues").innerHTML = issues.map((item) => {
    const evidence = (item.evidence || []).map((entry) => `
      <div class="voc-evidence-row">
        <b>${esc(entry.id)}</b> · ${esc(entry.time || "")} · 证据等级 ${esc(entry.grade || item.grade)}${entry.reference_only ? " · <strong>历史参考，不代表本次统计周期</strong>" : ""}
        <div>${esc(entry.summary || "")}</div>
        <div>待核实：${esc(entry.pending || "—")}</div>
      </div>`).join("") || `<div class="voc-evidence-row">当前视图仅展示聚合数量，内部视图可查看证据索引。</div>`;
    return `<details class="voc-issue">
      <summary>
        <span class="voc-pill ${item.priority === "P1" ? "p1" : item.priority === "P2" ? "p2" : "p3"}">${esc(item.priority)}</span>
        <span class="voc-issue-title"><b>${esc(item.title)}</b><span>${esc(item.project_name)} · ${esc(item.first_date)} 至 ${esc(item.last_date)}</span></span>
        <span class="voc-issue-impact">${esc(item.impact)}</span>
        <span class="voc-issue-count"><b>${item.sessions}</b><span>七鱼会话 · ${item.share}%</span></span>
      </summary>
      <div class="voc-issue-body">
        <div class="voc-issue-body-grid">
          <div class="voc-issue-note"><small>客户信号</small>${esc(item.signal)}</div>
          <div class="voc-issue-note"><small>建议动作</small>${esc(item.action)}</div>
          <div class="voc-issue-note"><small>证据等级</small>${esc(item.grade)} · 平台现象为 A，根因仍需后台核实</div>
              <div class="voc-issue-note"><small>当前边界</small>${esc(item.source_scope)}；不把玩家陈述直接写成研发已确认缺陷</div>
        </div>
        <div class="voc-evidence">${evidence}</div>
      </div>
    </details>`;
  }).join("") || `<div class="voc-empty">当前范围没有可展示的问题主题</div>`;
}

function renderVocQuality(quality, checksums) {
  if (!quality || !quality.target_total) {
    $("#voc-quality").innerHTML = "";
    return;
  }
  $("#voc-quality").innerHTML = `
    <div class="voc-quality-item"><span>七鱼原始行</span><b>${vocMetric(quality.qiyu_raw)}</b><em>去重后 ${quality.qiyu_unique_total}，当前筛选 ${quality.qiyu_selected}</em></div>
    <div class="voc-quality-item"><span>重复记录</span><b>${vocMetric(quality.qiyu_duplicates_removed)}</b><em>按会话 ID 去除</em></div>
    <div class="voc-quality-item"><span>UDesk 全租户</span><b>${vocMetric(quality.udesk_all_business)}</b><em>目标项目 ${quality.udesk_target_total}，当前筛选 ${quality.udesk_selected}</em></div>
    <div class="voc-quality-item"><span>全量目标会话</span><b>${vocMetric(quality.target_total)}</b><em>当前筛选 ${quality.selected_total} · ${esc(quality.date_min)} 至 ${esc(quality.date_max)}</em></div>
    <div class="voc-quality-note"><b>核验口径：</b>${esc(quality.rule)} ${esc(quality.limitation)}</div>
    <div class="voc-quality-note"><b>七鱼文件：</b><code>${esc(checksums.qiyu || "未生成")}</code></div>
    <div class="voc-quality-note"><b>UDesk 文件：</b><code>${esc(checksums.udesk || "未生成")}</code></div>
    <div class="voc-quality-note"><b>证据索引：</b><code>${esc(checksums.evidence || "未生成")}</code></div>`;
}

function copyVocFeishu() {
  const data = S.voc;
  if (!data) return;
  const summary = data.summary || {};
  const issues = (data.issues || []).slice(0, 5).map((item, index) =>
    `${index + 1}. ${item.project_name}｜${item.title}：${item.sessions} 个会话（${item.priority}）`).join("\n");
  const actions = (data.actions || []).slice(0, 5).map((item, index) =>
    `${index + 1}. ${item.title}｜${item.owner || "待甲方确认"}｜${item.status || "待确认"}`).join("\n");
  const daily = (data.daily || []).map((item) =>
    `${item.label}｜${item.total} 会话｜下蛋鸭 ${item.egg_duck}｜狂飙 ${item.speed_rush}｜负向 ${item.negative}｜报警 ${item.alarms}`).join("\n");
  const text = `【客户之声｜${data.project_name}｜${vocPeriodLabel(data.grain)}度】\n统计周期：${data.range.start && data.range.end ? data.range.start + " 至 " + data.range.end : "暂无统计周期"}\n去重会话：${summary.sessions}（七鱼 ${summary.qiyu} / UDesk ${summary.udesk}）\n负向情绪：${summary.negative_rate}%｜报警会话：${summary.alarm_rate}%\n\n【每日明细】\n${daily || "暂无"}\n\n【重点问题】\n${issues || "暂无"}\n\n【待拍板事项】\n${actions || "暂无"}\n\n口径：全量索引与分类统计，重点问题正文核验；根因待甲方后台确认。`;
  navigator.clipboard.writeText(text).then(
    () => toast("飞书摘要已复制"),
    () => toast("复制失败，请检查浏览器剪贴板权限"),
  );
}

async function recognizeScreenshot(file) {
  if (!file) return;
  if (file.size > 8 * 1024 * 1024) return toast("截图超过 8 MiB");
  const base64 = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || "").split(",", 2)[1] || "");
    reader.onerror = () => reject(new Error("读取图片失败"));
    reader.readAsDataURL(file);
  });
  try {
    const result = await api("/api/vision/ocr", {
      image_base64: base64,
      session_id: S.detail?.id || "",
    });
    if (S.detail && result.session_context) S.detail.evidence_context = result.session_context;
    if (result.text) {
      $("#input").value = [$("#input").value, "[图片识别]", result.text].filter(Boolean).join("\n");
    }
    const current = S.detail?.project || "";
    const mismatch = current && result.detected_projects?.length && !result.detected_projects.includes(current);
    await checkDraft($("#input").value, "send", { project: current });
    if (S.detail) renderChat();
    toast(result.text ? "截图识别完成" : "截图未识别出文字");
  } catch (e) {
    toast("截图识别失败：" + e.message);
  }
}

/* ---------------- 发送 ---------------- */
async function sendMessage(role, text) {
  if (!S.selected) return toast("先选择会话");
  text = (text ?? $("#input").value).trim();
  if (!text) return;
  if (role === "agent") {
    const checked = await checkDraft(text, "send");
    if (checked?.blocked) {
      toast("发送前检查未通过，请先处理红色问题");
      return;
    }
    if (checked?.requires_review && !window.confirm("发送前检查存在提醒项，确认继续发送？")) return;
  }
  try {
    const result = await api("/api/session/send", {
      id: S.selected,
      role,
      text,
      context: sessionGuardContext(text),
    });
    if (!result.ok && result.blocked) {
      renderGuard(result.guard);
      toast("服务端守卫已阻止发送");
      return;
    }
    $("#input").value = "";
    S.detail = await api(`/api/session/${encodeURIComponent(S.selected)}`);
    renderChat();
    await refresh();
    if (role === "customer") await suggest();
  } catch (e) {
    toast("发送失败：" + e.message);
  }
}

async function closeSession() {
  if (!S.selected) return toast("先选择会话");
  const summary = $("#close-summary").value.trim();
  const category = $("#close-category").value.trim();
  try {
    const r = await api("/api/session/close", {
      id: S.selected,
      summary,
      category,
      reason: summary,
    });
    if (!r.ok && r.blocked) {
      renderGuard(r.guard);
      toast("关单检查未通过，请修正服务小记、分类或回访待办");
      return;
    }
    S.detail = await api(`/api/session/${encodeURIComponent(S.selected)}`);
    renderChat();
    $("#close-panel").hidden = true;
    await refresh();
    toast("会话已结束");
  } catch (e) {
    toast("结束会话失败：" + e.message);
  }
}

/* ---------------- 知识抽取 ---------------- */
function initExtract() {
  $("#ex-project").innerHTML = Object.entries(S.projects)
    .map(([id, p]) => `<option value="${id}">${esc(p.name)}（${industryName(p.industry)}）</option>`).join("");
}

async function runExtract() {
  const project = $("#ex-project").value;
  const min = parseInt($("#ex-support").value || "2", 10);
  const useLlm = $("#ex-llm").checked;
  $("#extract-meta").textContent = "抽取中…";
  $("#extract-body").innerHTML = `<tr><td colspan="6" class="empty">抽取中…</td></tr>`;
  try {
    const r = await api("/api/extract", { project, min_support: min, use_llm: useLlm });
    S.drafts = r.drafts || [];
    S.checked.clear();
    $("#extract-meta").textContent =
      `项目 ${projectName(r.project)} · 候选 ${r.count} 条 · 已按出现次数与质检均分排序（与现有 L2 知识重复的已自动过滤）`;
    renderDrafts();
  } catch (e) {
    $("#extract-meta").textContent = "抽取失败：" + e.message;
  }
}

function renderDrafts() {
  if (!S.drafts.length) {
    $("#extract-body").innerHTML = `<tr><td colspan="6" class="empty">没有达到阈值的候选，试试降低最小出现次数</td></tr>`;
    return;
  }
  $("#extract-body").innerHTML = S.drafts.map((d, i) => `
    <tr>
      <td><input type="checkbox" data-i="${i}"></td>
      <td><span class="badge l2">${esc(intentName(d.intent))}</span></td>
      <td><b>${esc(d.q)}</b></td>
      <td class="ans">${esc(d.a)}</td>
      <td>${d.support}</td>
      <td>${d.avg_score}</td>
    </tr>`).join("");
  $$("#extract-body input[type=checkbox]").forEach((el) => {
    el.onchange = () => {
      const i = +el.dataset.i;
      el.checked ? S.checked.add(i) : S.checked.delete(i);
      updateApply();
    };
  });
  updateApply();
}

function updateApply() {
  const n = S.checked.size;
  $("#extract-sel").textContent = n ? `已选 ${n} 条` : "未选择";
  $("#btn-apply").disabled = !n;
}

async function applyDrafts() {
  const picks = [...S.checked].map((i) => S.drafts[i]);
  if (!picks.length) return;
  const project = $("#ex-project").value;
  try {
    const r = await api("/api/extract/apply", { project, drafts: picks });
    toast(`已写入 ${r.added} 条到 ${r.file.split(/[\\/]/).pop()}`);
    await refresh();
    runExtract();
  } catch (e) {
    toast("写入失败：" + e.message);
  }
}

/* ---------------- 质检整改 ---------------- */
function initInsightsProjects() {
  const sel = $("#qa-project");
  const current = S.qaProject || sel.value;
  sel.innerHTML = Object.entries(S.projects)
    .map(([id, p]) => `<option value="${id}">${esc(p.name)}</option>`).join("");
  if (current && S.projects[current]) sel.value = current;
  S.qaProject = sel.value;
}

async function loadInsights() {
  if (!S.qaProject) initInsightsProjects();
  const request = ++S.reviewRequest;
  try {
    const reviewParams = new URLSearchParams({
      days: $("#reviewDays").value,
      limit: "20", offset: String(S.reviewOffset),
      project: $("#reviewProject").value,
      agent: $("#reviewAgent").value.trim(),
      status: $("#quality-review-status").value,
      level: $("#quality-review-level")?.value || "",
    });
    const [r, quality] = await Promise.all([
      S.qaProject ? api(`/api/qa/insights?project=${encodeURIComponent(S.qaProject)}`).catch(() => null) : null,
      api(`/api/quality/review/queue?${reviewParams.toString()}`),
    ]);
    if (request !== S.reviewRequest) return;
    if (S.reviewOffset && !quality.items.length) {
      S.reviewOffset = Math.max(0, S.reviewOffset - 20);
      return loadInsights();
    }
    S.qualityReview = quality;
    if (!r) {
      renderQualityReview();
      $("#qa-findings").textContent = "项目整改数据暂不可用";
      return;
    }
    S.insights = r;
    renderInsights();
  } catch (e) {
    if (request !== S.reviewRequest) return;
    $("#reviewQueue").replaceChildren();
    $("#quality-review-list").textContent = "加载失败 · " + e.message;
    $("#qa-findings").innerHTML = `<div class="err">加载失败：${esc(e.message)}</div>`;
  }
}

function renderQualityReview() {
  const data = S.qualityReview || {};
  const counts = data.summary?.counts || {};
  const items = data.items || [];
  $("#quality-review-summary").innerHTML = [
    ["待复核", counts.pending], ["已确认", counts.confirmed],
    ["申诉待处理", counts.appealed], ["误报", counts.dismissed],
  ].map(([label, count]) => `<span>${label} <b>${Number(count || 0)}</b></span>`).join("");
  const total = data.filtered_total || 0;
  $("#prevReview").disabled = !S.reviewOffset;
  $("#nextReview").disabled = S.reviewOffset + items.length >= total;
  $("#pageReview").textContent = total ? `${S.reviewOffset + 1}–${S.reviewOffset + items.length} / ${total}` : "共 0 条";
  const queue = $("#reviewQueue");
  const current = queue.querySelector("[aria-current=true]");
  const priorIndex = Number(current?.dataset.index || 0);
  const priorKey = current?.dataset.key;
  queue.innerHTML = items.map((item, i) => `<button data-index="${i}" data-key="${esc(item.finding_key)}">
    <span class="severity ${esc(item.ai_level)}">${esc(item.ai_level)}</span>
    <b>${esc(item.agent)}</b><small>${esc(item.issue_name)}</small></button>`).join("");
  $("#quality-review-list").innerHTML = items.map((item) => {
    const canDecide = item.status === "pending";
    const canAppeal = item.status === "appealed";
    return `
      <article class="insight-card quality-review-card" data-key="${esc(item.finding_key)}">
        <div class="review-evidence">
        <div class="insight-head">
          <span class="badge ${item.ai_level === "A" ? "escalate" : "suggest"}">AI 初筛 ${esc(item.ai_level)}</span>
          <b>${esc(item.issue_name)}</b>
          <span class="qa-state">${esc(QUALITY_STATUS[item.status] || item.status)}</span>
          <span class="muted">${esc(item.agent || "未识别坐席")} · ${esc(monitorTime(item.received_at))}</span>
        </div>
        <div class="kv source-message"><span class="k">发送内容</span><span>${esc(item.message_excerpt || "-")}</span></div>
        <div class="kv"><span class="k">AI 线索</span><span>${esc(item.issue_message || "-")}</span></div>
        ${item.evidence ? `<div class="kv"><span class="k">命中证据</span><span>${esc(item.evidence)}${item.replacement ? ` → ${esc(item.replacement)}` : ""}</span></div>` : ""}
        ${item.needs_identity ? `<p class="muted">客服身份未识别：只能驳回，需恢复身份识别后才能确认定责。</p>` : ""}
        ${item.appeal_reason ? `<div class="kv"><span class="k">员工申诉</span><span>${esc(item.appeal_reason)}</span></div>` : ""}
        <p class="muted">${esc(item.project || "未识别项目")} · ${esc(monitorPlatformName(item.platform))} · ${esc(item.category)}</p>
        ${item.review_note ? `<p>复核意见 · ${esc(item.review_note)}</p>` : ""}
        ${item.decision_history?.length ? `<details><summary>处理记录</summary>${item.decision_history.map(h => `<p>${esc(h.actor)} · ${esc(h.action)} · ${esc(h.note)}</p>`).join("")}</details>` : ""}
        </div><div class="review-decision">
        <b>${item.final_level ? "正式定级 · " + esc(item.final_level) + " 类" : "人工复核"}</b>
        <p class="muted">${esc(item.status_label)} · ${item.deduction || 0} 分扣分</p>
        ${canDecide || canAppeal ? `<textarea rows="4" class="review-note" maxlength="600" aria-label="处理意见" placeholder="${canAppeal ? "请填写申诉处理依据" : "填写复核意见或误报原因"}"></textarea>` : ""}
        ${canDecide ? `<div class="qa-card-actions">
          <select aria-label="最终定级" class="final-grade">${["A","B","C"].map(level => `<option value="${level}" ${level === item.ai_level ? "selected" : ""}>${level} 类</option>`).join("")}</select>
          <button class="primary quality-confirm" data-key="${esc(item.finding_key)}" data-level="${esc(item.ai_level)}" ${item.needs_identity ? "disabled" : ""}>确认定级</button>
          <button class="ghost quality-dismiss" data-key="${esc(item.finding_key)}">判为误报</button>
        </div>` : ""}
        ${canAppeal ? `<div class="qa-card-actions">
          <button class="primary quality-appeal-accept" data-key="${esc(item.finding_key)}">申诉通过并撤销</button>
          <button class="ghost quality-appeal-uphold" data-key="${esc(item.finding_key)}">驳回申诉并维持</button>
        </div>` : ""}
      </div></article>`;
  }).join("") || `<div class="empty">所选范围暂无匹配线索。</div>`;

  function selectReview(index) {
    Array.from(queue.children).forEach((button, i) => {
      button.setAttribute("aria-current", String(i === index));
      $("#quality-review-list").children[i].hidden = i !== index;
    });
    $("#quality-review-list").scrollTop = 0;
  }
  queue.onclick = event => {
    const button = event.target.closest("button");
    if (button) selectReview(Number(button.dataset.index));
  };
  queue.onkeydown = event => {
    if (!["ArrowDown","ArrowUp"].includes(event.key)) return;
    event.preventDefault();
    const target = event.key === "ArrowDown" ? event.target.nextElementSibling : event.target.previousElementSibling;
    target?.click();
    target?.focus();
  };
  const match = items.findIndex(row => row.finding_key === priorKey);
  selectReview(match < 0 ? Math.min(priorIndex, items.length - 1) : match);

  const decide = async (button, decision) => {
    button.disabled = true;
    try {
      await api("/api/quality/review/decide", {
        finding_key: button.dataset.key,
        decision,
        final_level: button.closest("article").querySelector(".final-grade").value,
        note: button.closest("article").querySelector(".review-note").value.trim(),
      });
      toast(decision === "confirm" ? "已确认并生成正式质检结果" : "已标记误报");
      await loadInsights();
    } catch (error) {
      button.disabled = false;
      toast("复核失败：" + error.message);
    }
  };
  const resolveAppeal = async (button, resolution) => {
    const note = button.closest("article").querySelector(".review-note").value.trim();
    if (!note) return toast("请填写申诉处理依据");
    button.disabled = true;
    try {
      await api("/api/quality/appeal/resolve", {
        finding_key: button.dataset.key,
        resolution,
        note: note.trim(),
      });
      toast(resolution === "accept" ? "申诉已通过" : "申诉已驳回");
      await loadInsights();
    } catch (error) {
      button.disabled = false;
      toast("处理申诉失败：" + error.message);
    }
  };
  $$(".quality-confirm").forEach((button) => {
    button.onclick = () => decide(button, "confirm");
  });
  $$(".quality-dismiss").forEach((button) => {
    button.onclick = () => decide(button, "dismiss");
  });
  $$(".quality-appeal-accept").forEach((button) => {
    button.onclick = () => resolveAppeal(button, "accept");
  });
  $$(".quality-appeal-uphold").forEach((button) => {
    button.onclick = () => resolveAppeal(button, "uphold");
  });
}

async function loadMyQa() {
  loadToday($("#myToday"));
  try {
    S.myQa = await api("/api/quality/my-findings?days=30");
    renderMyQa();
  } catch (error) {
    S.myQa = null;
    $("#personalPlan").replaceChildren();
    $("#myqa-summary").replaceChildren();
    $("#myqa-list").innerHTML = `<div class="err">加载我的质检结果失败：${esc(error.message)}</div>`;
  }
}

function renderMyQa() {
  const data = S.myQa || {};
  const summary = data.summary || {};
  const items = data.items || [];
  $("#myqa-summary").innerHTML = `
    <span><b>${summary.confirmed || 0}</b> 项正式结果</span>
    <span><b>${summary.appealed || 0}</b> 项申诉处理中</span>
    <span><b>${summary.overturned || 0}</b> 项申诉撤销</span>
    <span><b>${summary.deduction || 0}</b> 分累计扣分</span>`;
  renderPersonalPlan(items, summary);
  const filter = $("#personalFilters [aria-pressed=true]").dataset.personal;
  const shown = items.filter(item => filter === "all" || item.status === filter ||
    (filter === "review" && ["confirmed", "appeal_rejected"].includes(item.status)));
  $("#myqa-list").innerHTML = shown.map((item) => `
    <article class="insight-card ${item.status === "appeal_accepted" ? "closed" : ""}">
      <div class="insight-head">
        <span class="badge ${item.final_level === "A" ? "escalate" : item.final_level === "B" ? "suggest" : "l1"}">${esc(item.final_level ? item.final_level + "类" : "已撤销")}</span>
        <b>${esc(item.issue_name)}</b>
        <span class="qa-state">${esc(QUALITY_STATUS[item.status] || item.status)}</span>
        <span class="muted">${esc(monitorTime(item.received_at))} · 扣 ${item.deduction || 0} 分</span>
      </div>
      <div class="kv source-message"><span class="k">发送内容</span><span>${esc(item.message_excerpt || "-")}</span></div>
      <div class="kv"><span class="k">判定依据</span><span>${esc(item.issue_message || "-")}</span></div>
      ${item.review_note ? `<div class="kv"><span class="k">质检说明</span><span>${esc(item.review_note)}</span></div>` : ""}
      ${item.appeal_reason ? `<div class="kv"><span class="k">我的申诉</span><span>${esc(item.appeal_reason)}</span></div>` : ""}
      ${item.appeal_resolution_note ? `<div class="kv"><span class="k">复核意见</span><span>${esc(item.appeal_resolution_note)}</span></div>` : ""}
      ${item.status === "confirmed" ? `<div class="qa-card-actions">
        <button class="ghost myqa-appeal" data-key="${esc(item.finding_key)}">提交申诉</button>
      </div>` : ""}
    </article>`).join("") || `<div class="empty">当前分类没有记录。</div>`;
  $$(".myqa-appeal").forEach((button) => {
    button.onclick = async () => {
      const reason = window.prompt(
        "请说明申诉理由，例如上下文缺失、系统消息误识别、规则适用有误",
        "",
      );
      if (reason === null || !reason.trim()) return;
      button.disabled = true;
      try {
        await api("/api/quality/appeal", {
          finding_key: button.dataset.key,
          reason: reason.trim(),
        });
        toast("申诉已提交，等待质检复核");
        await loadMyQa();
      } catch (error) {
        button.disabled = false;
        toast("提交申诉失败：" + error.message);
      }
    };
  });
}

function renderInsights() {
  const r = S.insights || {};
  const cases = r.cases || [];
  const candidates = r.monitor_candidates || [];
  const followups = r.followups || [];
  const openFollowups = followups.filter((x) => x.status === "open");
  const events = r.recent_guard_events || [];
  const ruleDrafts = r.rule_drafts || [];
  const quality = r.quality || {};
  renderQualityReview();
  $("#qa-kpis").innerHTML = `
    <div class="qa-kpi"><span>质检会话</span><b>${quality.sessions || 0}</b><em>${quality.avg_score || 0} 分均分</em></div>
    <div class="qa-kpi"><span>及格率</span><b>${Math.round((quality.pass_rate || 0) * 100)}%</b><em>红线 ${quality.auto_fail || 0} 条</em></div>
    <div class="qa-kpi ${r.recurrence_count ? "danger" : ""}"><span>问题复发率</span><b>${Math.round((r.recurrence_rate || 0) * 100)}%</b><em>${r.recurrence_count || 0} 项重复出现</em></div>
    <div class="qa-kpi"><span>守卫规则</span><b>${r.rules || 0}</b><em>${ruleDrafts.filter((x) => x.status === "pending_review").length} 份待审批草案</em></div>
    <div class="qa-kpi ${openFollowups.length ? "warn" : ""}"><span>未闭环回访</span><b>${openFollowups.length}</b><em>承诺反馈必须闭环</em></div>`;
  $("#qa-summary").innerHTML = `
    <span><b>${cases.length}</b> 项质检事件</span>
    ${Object.entries(r.status_counts || {}).map(([k, v]) => `<span><b>${v}</b> ${esc(QA_STATUS[k] || k)}</span>`).join("")}
    <span><b>${candidates.filter((item) => !item.case_id).length}</b> 条实时候选待复核</span>
    <span><b>${r.open_followups || 0}</b> 条未闭环回访</span>`;
  const candidateHtml = candidates.map((item) => `
    <article class="insight-card qa-case-card" data-candidate-id="${esc(item.id)}">
      <div class="insight-head">
        <span class="badge ${item.level === "A" ? "escalate" : "suggest"}">${esc(item.level)}类候选</span>
        <b>${esc(item.title)}</b>
        <span class="qa-state ${item.case_id ? esc(item.status) : "ai_triage"}">${esc(item.case_id ? (QA_STATUS[item.status] || item.status) : "待人工复核")}</span>
        <span class="muted">近 7 天 · ${item.occurrences || 0} 条 · ${item.affected_agents || 0} 名客服</span>
      </div>
      <div class="kv"><span class="k">问题分类</span><span>${esc(item.category || item.title)}</span></div>
      <div class="kv"><span class="k">最近命中</span><span>${esc(item.last_seen || "-")}</span></div>
      <p class="muted">${esc(item.review_note || "AI 聚合线索，确认前不作为处罚结论。")}</p>
      ${(item.samples || []).length ? `<details>
        <summary>查看 ${item.samples.length} 条匿名复核样本</summary>
        ${(item.samples || []).map((sample) => `<div class="kv">
          <span class="k">${esc(sample.received_at || "样本")}</span>
          <span>${esc(sample.draft_excerpt || sample.message || "-")}</span>
        </div>`).join("")}
      </details>` : ""}
      <div class="qa-card-actions">
        ${item.case_id
          ? `<button class="ghost qa-case-open" data-id="${esc(item.case_id)}">查看闭环</button>`
          : `<button class="ghost qa-candidate-promote" data-id="${esc(item.id)}" data-project="${esc(S.qaProject)}">转入人工复核</button>`}
      </div>
    </article>`).join("") || `<div class="empty">近 7 天暂无归属于该项目的 A/B 类实时质检候选。</div>`;
  const caseHtml = cases.map((item) => `
    <article class="insight-card qa-case-card" data-case-id="${esc(item.id)}">
      <div class="insight-head">
        <span class="badge ${item.level === "A" ? "escalate" : item.level === "B" ? "suggest" : "l1"}">${esc(item.level)}类</span>
        <b>${esc(item.category)}</b>
        <span class="qa-state ${esc(item.status)}">${esc(QA_STATUS[item.status] || item.status)}</span>
        <span class="muted">${esc(item.date)} · 复发 ${item.occurrences || 1} 次</span>
      </div>
      <p>${esc(item.finding)}</p>
      <div class="kv"><span class="k">质检信号</span><span>${esc(item.qa_signal)}</span></div>
      <div class="kv"><span class="k">整改要求</span><span>${esc(item.corrective_action)}</span></div>
      <div class="qa-rule-ids">${(item.rule_ids || []).map((id) => `<span>${esc(id)}</span>`).join("") || "<span>待生成规则</span>"}</div>
      <div class="qa-card-actions">
        <button class="ghost qa-case-open" data-id="${esc(item.id)}">查看证据与复核</button>
        ${item.status === "ai_triage" ? `<button class="ghost qa-quick-review" data-id="${esc(item.id)}">开始人工复核</button>` : ""}
        ${item.status !== "closed" && item.status !== "qa_confirmed" ? `<button class="ghost qa-quick-confirm" data-id="${esc(item.id)}">质检确认</button>` : ""}
      </div>
    </article>`).join("") || `<div class="empty">暂无质检事件</div>`;
  $("#qa-findings").innerHTML = `
    <div class="qa-section-title">实时质检 · 内部待复核候选</div>
    <p class="muted">A/B 类只接受 v0.8.25 及更新的上下文过滤结果，旧版误报只保留为历史原始记录，不进入复核池。C 类不聚合，确认前不处罚、不直接推送员工。</p>
    ${candidateHtml}
    <div class="qa-section-title">历史反馈与人工整改台账</div>
    ${caseHtml}`;

  const maxTrend = Math.max(1, ...(r.trend || []).map((item) => item.sessions));
  $("#qa-trend").innerHTML = `
    <div class="qa-section-title">近期趋势</div>
    <div class="trend-chart">${(r.trend || []).map((item) => `
      <div class="trend-col" title="${esc(item.date)} · ${item.sessions} 会话 · ${item.avg_score} 分">
        <i style="height:${Math.max(8, Math.round((item.sessions / maxTrend) * 100))}%"></i>
        <span>${esc((item.date || "").slice(5))}</span>
      </div>`).join("")}</div>`;
  const distribution = (title, items, key, nameFn = (value) => value) => `
    <div class="qa-section-title">${esc(title)}</div>
    <div class="qa-dist">${(items || []).slice(0, 8).map((item) => `
      <div><span title="${esc(item[key] || "")}">${esc(nameFn(item[key] || item.type || item.code || "未标注"))}</span>
        <i><b style="width:${Math.min(100, (item.count / Math.max(1, cases.length)) * 100)}%"></b></i>
        <em>${item.count}</em></div>`).join("") || `<div class="empty-inline">暂无数据</div>`}</div>`;
  $("#qa-breakdown").innerHTML =
    distribution("问题类型", r.issue_types, "type") +
    distribution("渠道分布", r.by_channel, "channel", chName) +
    distribution("坐席分布", r.by_agent, "agent") +
    distribution("班次分布", r.by_shift, "shift", shiftName) +
    distribution("守卫命中", r.rule_hits, "code", guardName);

  $("#followup-count").textContent = `${openFollowups.length} 条未完成`;
  $("#followup-list").innerHTML = followups.map((item) => `
    <article class="insight-card ${item.status === "closed" ? "closed" : ""}">
      <div class="insight-head"><b>${esc(item.customer || item.player_id || "玩家")}</b>
        <span class="badge ${item.status === "open" ? "suggest" : "auto"}">${item.status === "open" ? "待回访" : "已闭环"}</span></div>
      <p>${esc(item.content)}</p>
      <div class="kv"><span class="k">到期</span><span>${esc(item.due_at || "-")}</span></div>
      ${item.status === "open" ? `<button class="ghost followup-close" data-id="${esc(item.id)}">标记完成</button>` : ""}
    </article>`).join("") || `<div class="empty">暂无回访待办</div>`;

  $("#rule-draft-count").textContent = `${ruleDrafts.length} 份`;
  $("#rule-drafts").innerHTML = ruleDrafts.map((draft) => `
    <article class="insight-card rule-draft-card">
      <div class="insight-head">
        <b>${esc(draft.rule?.title || draft.case_id)}</b>
        <span class="badge ${draft.status === "approved" ? "auto" : draft.status === "rejected" ? "escalate" : "suggest"}">${esc({
          pending_review: "待审批", needs_patterns: "缺关键词", approved: "已发布", rejected: "已驳回",
        }[draft.status] || draft.status)}</span>
      </div>
      <div class="kv"><span class="k">规则名称</span><span title="${esc(draft.rule?.code || "")}">${esc(guardName(draft.rule?.code))}</span></div>
      <div class="kv"><span class="k">命中项</span><span>${esc((draft.rule?.patterns || []).join(" / ") || "需补充")}</span></div>
      <div class="kv"><span class="k">来源</span><span>${esc(draft.case_id)}</span></div>
      ${draft.status === "pending_review" ? `<div class="qa-card-actions">
        <button class="primary rule-approve" data-id="${esc(draft.id)}">审批并推送副驾</button>
        <button class="ghost rule-reject" data-id="${esc(draft.id)}">驳回草案</button>
      </div>` : ""}
    </article>`).join("") || `<div class="empty">暂无规则草案。打开质检事件即可从确认问题生成。</div>`;

  $("#guard-events").innerHTML = events.map((event) => `
    <article class="insight-card">
      <div class="insight-head"><b>${esc(event.time)}</b>
        <span class="badge ${event.blocked ? "escalate" : "suggest"}">${event.blocked ? "已阻断" : "提醒"}</span></div>
      <p>${esc((event.issues || []).map((issue) => issue.title).join("；") || "无风险")}</p>
      <div class="qa-rule-ids">${(event.issues || []).map((issue) => `<span title="${esc(issue.code)}">${esc(guardName(issue.code))}</span>`).join("")}</div>
    </article>`).join("") || `<div class="empty">暂无发送前检查记录</div>`;

  $$(".qa-case-open").forEach((el) => el.onclick = () => openQaCase(el.dataset.id));
  $$(".qa-candidate-promote").forEach((el) => el.onclick = async () => {
    el.disabled = true;
    try {
      const result = await api("/api/qa/monitor-candidate/promote", {
        project: el.dataset.project,
        id: el.dataset.id,
      });
      toast("已转入人工复核");
      await loadInsights();
      if (result?.case?.id) openQaCase(result.case.id);
    } catch (error) {
      toast("转入失败：" + error.message);
      el.disabled = false;
    }
  });
  $$(".qa-quick-review").forEach((el) => el.onclick = async (event) => {
    event.stopPropagation();
    await reviewQaCase(el.dataset.id, { status: "human_review", note: "进入人工复核" });
  });
  $$(".qa-quick-confirm").forEach((el) => el.onclick = async (event) => {
    event.stopPropagation();
    await reviewQaCase(el.dataset.id, { status: "qa_confirmed", note: "质检员确认问题成立" });
  });
  $$(".followup-close").forEach((el) => el.onclick = async () => {
    const resolution = window.prompt("回访结果", "已联系玩家并处理完成") || "";
    await api("/api/followup/close", { id: el.dataset.id, resolution });
    await loadInsights();
  });
  $$(".rule-approve").forEach((el) => el.onclick = () => decideRuleDraft(el.dataset.id, "approve"));
  $$(".rule-reject").forEach((el) => el.onclick = () => decideRuleDraft(el.dataset.id, "reject"));
}

async function reviewQaCase(id, patch, close = false) {
  try {
    await api("/api/qa/case/review", { id, reviewer: "质检管理员", ...patch });
    toast("质检状态已更新");
    await loadInsights();
    if (!close && S.qaCase?.case?.id === id) await openQaCase(id);
  } catch (e) {
    toast("更新失败：" + e.message);
  }
}

async function openQaCase(id) {
  if (S.qaCaseBusy) return;
  S.qaCaseBusy = true;
  try {
    S.qaCase = await api(`/api/qa/cases/${encodeURIComponent(id)}`);
    renderQaCase();
    $("#qa-case-modal").hidden = false;
  } catch (e) {
    toast("加载质检证据失败：" + e.message);
  } finally {
    S.qaCaseBusy = false;
  }
}

function evidenceDetails(items, label) {
  const rows = items || [];
  return `<details class="qa-evidence-group">
    <summary>${esc(label)} · ${rows.length} 条</summary>
    ${rows.map((item) => `<details class="qa-evidence-row">
      <summary><b>${esc(item.title || item.id)}</b><span>${esc(item.summary || "")}</span></summary>
      <pre>${esc(JSON.stringify(item.raw || item, null, 2))}</pre>
    </details>`).join("") || `<div class="empty-inline">暂无匹配证据</div>`}
  </details>`;
}

function renderQaCase() {
  const detail = S.qaCase || {};
  const item = detail.case || {};
  const evidence = detail.evidence || {};
  if (!item.id) return;
  $("#qa-case-title").textContent = `${item.category} · ${item.level} 类`;
  $("#qa-case-subtitle").textContent = `${item.id} · ${QA_STATUS[item.status] || item.status} · 复发 ${item.occurrences || 1} 次`;
  const attachments = (evidence.attachments || []).map((attachment) => `
    <figure class="qa-attachment">
      <a href="${esc(attachment.url)}" target="_blank" rel="noreferrer">
        <img src="${esc(attachment.url)}" alt="${esc(attachment.caption)}"></a>
      <figcaption>${esc(attachment.caption)} · ${esc(attachment.created_at)}</figcaption>
      ${attachment.ocr_text ? `<pre>${esc(attachment.ocr_text)}</pre>` : ""}
    </figure>`).join("");
  $("#qa-case-dialog-body").innerHTML = `
    <section class="qa-detail-summary">
      <p><b>问题事实：</b>${esc(item.finding)}</p>
      <p><b>公司质检判定口径：</b>${esc(item.expected)}</p>
      <p><b>识别信号：</b>${esc(item.qa_signal)}</p>
      <p><b>整改动作：</b>${esc(item.corrective_action)}</p>
      <div class="qa-rule-ids">${(item.rule_ids || []).map((id) => `<span>${esc(id)}</span>`).join("")}</div>
    </section>
    <section class="qa-review-form">
      <label>最终定级<select id="qa-case-level">
        ${["A", "B", "C"].map((value) => `<option ${(item.final_level || item.level) === value ? "selected" : ""}>${value}</option>`).join("")}
      </select></label>
      <label>复发次数<input id="qa-case-occurrences" type="number" min="1" value="${item.occurrences || 1}"></label>
      <label>复核结果<textarea id="qa-case-result" rows="2">${esc(item.review_result || "")}</textarea></label>
      <label>申辩原因<textarea id="qa-case-appeal" rows="2">${esc(item.appeal_reason || "")}</textarea></label>
      <label>关闭结论<textarea id="qa-case-resolution" rows="2">${esc(item.resolution || "")}</textarea></label>
      <div class="qa-card-actions">
        <button class="primary" id="qa-save-review">保存复核</button>
        <button class="ghost" id="qa-set-appeal">发起申辩</button>
        <button class="ghost" id="qa-set-confirm">质检确认</button>
        <button class="ghost" id="qa-set-close">关闭事件</button>
      </div>
    </section>
    <section class="qa-detail-actions">
      <button class="ghost" id="qa-training-card">生成培训卡</button>
      <button class="ghost" id="qa-rule-draft">生成守卫规则草案</button>
      <button class="ghost" id="qa-upload-evidence">上传截图附件</button>
      <input id="qa-evidence-file" type="file" accept="image/png,image/jpeg,image/gif,image/bmp" hidden>
    </section>
    <div id="qa-training-output"></div>
    <section class="qa-evidence">
      ${evidenceDetails(evidence.sessions, "原始会话证据")}
      ${evidenceDetails(evidence.feedback, "历史反馈证据")}
      ${evidenceDetails(evidence.guard_events, "发送前拦截证据")}
      ${evidenceDetails(evidence.manual_refs, "人工补充证据")}
      <details class="qa-evidence-group" open>
        <summary>截图附件 · ${(evidence.attachments || []).length} 个</summary>
        <div class="qa-attachments">${attachments || `<div class="empty-inline">暂无截图</div>`}</div>
      </details>
    </section>
    <section class="qa-audit">
      <div class="qa-section-title">审计记录</div>
      ${(item.audit || []).slice().reverse().map((audit) => `
        <div class="qa-audit-row"><b>${esc(audit.time)}</b><span>${esc(audit.actor)}</span>
          <em>${esc(audit.action)}</em><p>${esc(audit.note || "")}</p></div>`).join("")}
    </section>`;

  const reviewPayload = (status) => ({
    id: item.id,
    status,
    reviewer: "质检管理员",
    final_level: $("#qa-case-level").value,
    occurrences: +$("#qa-case-occurrences").value || 1,
    review_result: $("#qa-case-result").value.trim(),
    appeal_reason: $("#qa-case-appeal").value.trim(),
    resolution: $("#qa-case-resolution").value.trim(),
  });
  $("#qa-save-review").onclick = () => reviewQaCase(item.id, reviewPayload(item.status || "human_review"));
  $("#qa-set-appeal").onclick = () => reviewQaCase(item.id, { ...reviewPayload("appeal"), note: "发起申辩" });
  $("#qa-set-confirm").onclick = () => reviewQaCase(item.id, { ...reviewPayload("qa_confirmed"), note: "质检确认" });
  $("#qa-set-close").onclick = () => reviewQaCase(item.id, { ...reviewPayload("closed"), note: "质检事件关闭" });
  $("#qa-training-card").onclick = () => generateTrainingCard(item.id);
  $("#qa-rule-draft").onclick = () => createGuardDraft(item.id);
  $("#qa-upload-evidence").onclick = () => $("#qa-evidence-file").click();
  $("#qa-evidence-file").onchange = (event) => uploadQaEvidence(item.id, event.target.files?.[0], event.target);
}

async function generateTrainingCard(id) {
  try {
    const result = await api("/api/qa/case/training", { id, reviewer: "质检管理员" });
    $("#qa-training-output").innerHTML = `<details class="qa-training-card" open>
      <summary>培训卡已生成 · ${esc(result.path.split(/[\\/]/).pop())}</summary>
      <pre>${esc(result.content)}</pre></details>`;
    toast("培训卡已生成");
  } catch (e) {
    toast("培训卡生成失败：" + e.message);
  }
}

async function createGuardDraft(id) {
  try {
    let result = await api("/api/qa/rule-draft", { case_id: id, reviewer: "质检管理员" });
    if (result.status === "needs_patterns") {
      const patterns = window.prompt("该问题没有现成禁语，请输入需要拦截的关键词，用逗号分隔", "");
      if (!patterns) return;
      result = await api("/api/qa/rule-draft", { case_id: id, reviewer: "质检管理员", patterns });
    }
    toast(result.status === "pending_review" ? "规则草案已生成，等待审批" : "规则草案缺少可执行关键词");
    await loadInsights();
    await openQaCase(id);
  } catch (e) {
    toast("规则草案生成失败：" + e.message);
  }
}

async function decideRuleDraft(id, decision) {
  const note = window.prompt(
    decision === "approve" ? "审批说明" : "驳回原因",
    decision === "approve" ? "公司质检确认后发布" : "",
  ) || "";
  if (decision === "reject" && !note.trim()) return toast("请填写驳回原因");
  try {
    await api("/api/qa/rule-draft/decide", { id, decision, reviewer: "质检管理员", note });
    toast(decision === "approve" ? "规则已发布到副驾守卫" : "规则草案已驳回");
    await loadInsights();
  } catch (e) {
    toast("规则审批失败：" + e.message);
  }
}

async function uploadQaEvidence(caseId, file, input) {
  if (!file) return;
  if (file.size > 8 * 1024 * 1024) return toast("截图超过 8 MiB");
  try {
    const base64 = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || "").split(",", 2)[1] || "");
      reader.onerror = () => reject(new Error("读取图片失败"));
      reader.readAsDataURL(file);
    });
    let ocrText = "";
    try {
      const ocr = await api("/api/vision/ocr", { image_base64: base64 });
      ocrText = ocr.text || "";
    } catch (e) { /* The image can still be archived without OCR. */ }
    await api("/api/qa/case/evidence", {
      id: caseId, image_base64: base64, caption: file.name, ocr_text: ocrText, actor: "质检管理员",
    });
    toast("截图附件已归档");
    await openQaCase(caseId);
  } catch (e) {
    toast("截图归档失败：" + e.message);
  } finally {
    if (input) input.value = "";
  }
}

/* ---------------- 登录、账号与密码 ---------------- */
function tabAllowed(tab) {
  if (!tab) return false;
  const permission = tab.dataset.permission;
  if (permission) return can(permission);
  const any = (tab.dataset.permissionAny || "").split(",").filter(Boolean);
  return any.length ? canAny(...any) : true;
}

function applyAuthenticatedUser(user) {
  S.user = user;
  $("#authUser").hidden = false;
  $("#dashUser").textContent = user.display_name || user.username;
  $("#dashUser").onclick = () => openPasswordModal(false);
  $("#authName").textContent = user.display_name || user.username;
  $("#authRole").textContent = user.role.startsWith("client_") ? user.role_label : `${user.role_label} · ${user.channels
    .map((channel) => chName(channel))
    .join(" / ") || "未分配平台"}`;
  $("#authAvatar").textContent = (user.display_name || user.username || "用").slice(0, 1);
  document.body.dataset.role = user.role;
  $$("[data-permission], .tab[data-permission-any]").forEach((tab) => {
    tab.hidden = !tabAllowed(tab);
  });
}

async function initializeSession() {
  const me = await api("/api/auth/me");
  applyAuthenticatedUser(me.user);
  S.forcedPasswordChange = Boolean(me.user.must_change_password);
  if (S.forcedPasswordChange) {
    openPasswordModal(true);
  }
  return me.user;
}

async function logout() {
  try {
    await api("/api/auth/logout", {});
  } finally {
    location.replace("/login");
  }
}

function openPasswordModal(force = false) {
  S.forcedPasswordChange = force || Boolean(S.user?.must_change_password);
  $("#password-modal").hidden = false;
  $("#password-title").textContent = S.forcedPasswordChange ? "首次登录，请设置新密码" : "修改登录密码";
  $("#password-subtitle").textContent = S.forcedPasswordChange
    ? "临时密码仅用于首次登录。设置新密码后需要重新登录。"
    : "修改密码后，当前和其他设备上的登录会话都会失效。";
  $("#password-cancel").hidden = S.forcedPasswordChange;
  $("#password-error").hidden = true;
  $("#current-password").value = "";
  $("#new-password").value = "";
  $("#confirm-password").value = "";
  $("#current-password").focus();
}

async function submitPasswordChange(event) {
  event.preventDefault();
  const errorNode = $("#password-error");
  errorNode.hidden = true;
  const currentPassword = $("#current-password").value;
  const newPassword = $("#new-password").value;
  const confirmation = $("#confirm-password").value;
  if (newPassword !== confirmation) {
    errorNode.textContent = "两次输入的新密码不一致";
    errorNode.hidden = false;
    return;
  }
  try {
    await api("/api/auth/change-password", {
      current_password: currentPassword,
      new_password: newPassword,
    });
    location.replace("/login?password_changed=1");
  } catch (error) {
    errorNode.textContent = error.message;
    errorNode.hidden = false;
  }
}

function showTemporaryCredentials(user, password) {
  const modal = document.createElement("div");
  modal.className = "password-modal";
  modal.innerHTML = `
    <div class="password-dialog">
      <span class="eyebrow">ONE-TIME CREDENTIAL</span>
      <h2>临时密码</h2>
      <p class="muted">请将以下信息单独发给 ${esc(user.display_name)}。该密码只显示这一次，首次登录后必须修改。</p>
      <label>登录账号<input id="temp-account" readonly value="${esc(user.username)}"></label>
      <label>临时密码<input id="temp-password" readonly value="${esc(password)}"></label>
      <div class="password-actions">
        <button class="ghost" id="temp-copy" type="button">复制账号和密码</button>
        <button class="primary" id="temp-close" type="button">我已保存</button>
      </div>
    </div>`;
  document.body.appendChild(modal);
  const close = () => modal.remove();
  modal.querySelector("#temp-close").onclick = close;
  modal.querySelector("#temp-copy").onclick = async () => {
    const text = `中台账号：${user.username}\n初始密码：${password}`;
    try {
      await navigator.clipboard.writeText(text);
      toast("账号和临时密码已复制");
    } catch {
      modal.querySelector("#temp-password").select();
      document.execCommand("copy");
      toast("已复制临时密码");
    }
  };
}

async function loadAccounts() {
  try {
    const data = await api("/api/admin/users");
    S.accounts = data.users || [];
    renderAccounts();
  } catch (error) {
    $("#accounts-body").innerHTML =
      `<tr><td colspan="7" class="err">账号加载失败：${esc(error.message)}</td></tr>`;
  }
}

function renderAccounts() {
  const admins = S.accounts.filter((user) => user.role === "admin").length;
  const active = S.accounts.filter((user) => user.status === "active").length;
  $("#accounts-summary").innerHTML = `
    <span><b>${S.accounts.length}</b> 个账号</span>
    <span><b>${active}</b> 个启用</span>
    <span><b>${admins}</b> 个管理员</span>
    <span><b>${S.accounts.filter((user) => user.must_change_password).length}</b> 个待首次改密</span>`;
  const query = $("#memberSearch").value.trim().toLowerCase();
  const status = $("#memberStatus").value;
  const visible = S.accounts.filter(user => {
    const match = [user.display_name, user.username].some(name => String(name).toLowerCase().includes(query));
    return match && (!status || (status === "active") === (user.status === "active"));
  });
  $("#accounts-body").innerHTML = visible.map((user) => `
    <tr>
      <td>
        <div class="account-person">
          <div class="account-avatar">${esc((user.display_name || user.username).slice(0, 1))}</div>
          <div><strong>${esc(user.display_name)}</strong><span>${user.id === S.user?.id ? "当前登录" : "员工账号"}</span></div>
        </div>
      </td>
      <td>${esc(user.username)}</td>
      <td><span class="badge ${user.role === "admin" ? "escalate" : "l1"}">${esc(user.role_label)}</span></td>
      <td><div class="account-platform">${(user.channels || []).map((channel) =>
        `<span class="${esc(channel)}">${esc(chName(channel))}</span>`).join("") || "<span>未分配</span>"}</div></td>
      <td><span class="account-status ${esc(user.status)}">${user.status === "active" ? "启用" : "停用"}</span></td>
      <td>${esc(user.last_login_at ? monitorTime(user.last_login_at) : "尚未登录")}</td>
      <td><div class="account-row-actions">
        <button class="ghost account-edit" data-id="${user.id}" type="button">编辑</button>
        <button class="ghost account-reset" data-id="${user.id}" type="button">重置密码</button>
      </div></td>
    </tr>`).join("") || `<tr><td colspan="7" class="empty">没有符合条件的账号</td></tr>`;
  $$(".account-edit").forEach((button) => {
    button.onclick = () => {
      const user = S.accounts.find((item) => item.id === Number(button.dataset.id));
      if (user) openAccountForm(user);
    };
  });
  $$(".account-reset").forEach((button) => {
    button.onclick = () => resetAccountPassword(Number(button.dataset.id));
  });
}

function openAccountForm(user = null) {
  const editing = Boolean(user);
  $("#account-form-title").textContent = editing ? `编辑账号 · ${user.display_name}` : "新增账号";
  $("#account-id").value = user?.id || "";
  $("#account-display-name").value = user?.display_name || "";
  $("#account-username").value = user?.username || "";
  $("#account-username").disabled = editing;
  $("#account-role").value = user?.role || "agent";
  updateChannelVisibility();
  $("#account-channel-ud").checked = Boolean(user?.channels?.includes("ud"));
  $("#account-channel-qiyu").checked = Boolean(user?.channels?.includes("qiyu"));
  $("#account-status").value = user?.status || "active";
  $("#account-status-field").hidden = !editing;
  $("#account-form-error").hidden = true;
  $("#account-form-panel").hidden = false;
  $("#account-display-name").focus();
}

function closeAccountForm() {
  $("#account-form-panel").hidden = true;
  $("#accountForm").reset();
  $("#account-id").value = "";
  $("#account-username").disabled = false;
}

async function saveAccount(event) {
  event.preventDefault();
  const errorNode = $("#account-form-error");
  errorNode.hidden = true;
  const id = Number($("#account-id").value || 0);
  const payload = {
    display_name: $("#account-display-name").value.trim(),
    role: $("#account-role").value,
    channels: $("#account-role").value.startsWith("client_") ? [] : [
      $("#account-channel-ud").checked ? "ud" : "",
      $("#account-channel-qiyu").checked ? "qiyu" : "",
    ].filter(Boolean),
  };
  if (!payload.display_name) {
    errorNode.textContent = "请输入员工姓名";
    errorNode.hidden = false;
    return;
  }
  try {
    if (id) {
      await api("/api/admin/users/update", {
        id,
        ...payload,
        status: $("#account-status").value,
      });
      toast("账号信息已更新");
    } else {
      const result = await api("/api/admin/users", {
        username: $("#account-username").value.trim(),
        ...payload,
      });
      closeAccountForm();
      showTemporaryCredentials(result.user, result.temporary_password);
    }
    await loadAccounts();
  } catch (error) {
    errorNode.textContent = error.message;
    errorNode.hidden = false;
  }
}

async function resetAccountPassword(id) {
  const user = S.accounts.find((item) => item.id === id);
  if (!user || !window.confirm(`确认重置 ${user.display_name} 的密码？该账号现有登录会立即失效。`)) {
    return;
  }
  try {
    const result = await api("/api/admin/users/reset-password", { id });
    showTemporaryCredentials(user, result.temporary_password);
    await loadAccounts();
  } catch (error) {
    toast(`重置失败：${error.message}`);
  }
}

/* ---------------- 通用 ---------------- */
async function refresh() {
  if (!can("workbench")) return;
  try {
    const d = await api("/api/state");
    S.sessions = d.sessions;
    S.stats = d.stats;
    S.projects = d.projects;
    S.llm = d.llm;
    renderStats(d.stats);
    renderLLM(d.llm);
    fillProjectFilter(d.projects);
    renderList();
  } catch (e) { /* 服务重启期间忽略 */ }
}

const APP_VIEWS = ["overview", "report", "voc", "kb", "monitor", "myqa", "reception", "supervisor", "insights", "accounts"];

function switchView(v) {
  if (!APP_VIEWS.includes(v)) v = "monitor";
  const requestedTab = $(`.tab[data-view="${v}"]`);
  if (requestedTab && requestedTab.hidden) {
    const fallback = $$(".tab").find((tab) => !tab.hidden && tab.dataset.view);
    v = fallback && APP_VIEWS.includes(fallback.dataset.view) ? fallback.dataset.view : "monitor";
  }
  $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.view === v));
  $$("main.view").forEach((node) => {
    node.hidden = node.id !== `view-${v}`;
  });
  if (v === "report") loadServiceReport();
  if (v === "overview") loadOverview();
  if (v === "voc") loadVoc();
  if (v === "kb") loadKb();
  if (v === "reception") {
    $(".reception-board-panel").hidden = !can("board");
    $("#btn-reception-sync").hidden = !can("monitor.all");
    loadReception();
    loadReceptionSyncStatus();
  }
  if (v === "supervisor") {
    loadSupervisor();
    if (can("qa.review")) loadTeamBrief();
  }
  if (v === "insights") {
    $('[data-review-view="queue"]').click();
    initInsightsProjects();
    loadInsights();
  }
  if (v === "monitor") {
    loadMonitor();
  }
  if (v === "myqa") {
    loadMyQa();
  }
  if (v === "accounts") {
    loadAccounts();
  }
  if (location.hash !== `#${v}`) {
    history.replaceState(null, "", `${location.pathname}${location.search}#${v}`);
  }
}

function boot() {
  bindOverview();
  bindService();
  $("#memberSearch").oninput = renderAccounts;
  $("#memberStatus").onchange = renderAccounts;
  $("#focusAgents").onclick = e => {
    const focus = $("#view-reception").classList.toggle("agents-only");
    e.currentTarget.setAttribute("aria-pressed", String(focus));
    e.currentTarget.textContent = focus ? "查看全部分析" : "聚焦人员看板";
  };
  $$("[data-review-view]").forEach(button => {
    button.onclick = () => {
      $$("[data-review-view]").forEach(b => b.setAttribute("aria-pressed", String(b === button)));
      $("#caseDesk").hidden = button.dataset.reviewView !== "cases";
      $(".quality-review-panel").hidden = !$("#caseDesk").hidden;
    };
  });
  $$(".tab").forEach((t) => t.onclick = () => switchView(t.dataset.view));
  $("#authUser").onclick = () => openPasswordModal(false);
  $("#logoutButton").onclick = (event) => {
    event.stopPropagation();
    logout();
  };
  $("#passwordForm").onsubmit = submitPasswordChange;
  $("#password-cancel").onclick = () => {
    if (!S.forcedPasswordChange) $("#password-modal").hidden = true;
  };
  $("#btn-open-account-form").onclick = () => openAccountForm();
  $("#btn-close-account-form").onclick = closeAccountForm;
  $("#accountForm").onsubmit = saveAccount;
  $("#btn-send").onclick = () => sendMessage("agent");
  $("#btn-customer").onclick = () => sendMessage("customer");
  $("#btn-suggest").onclick = suggest;
  $("#btn-check").onclick = () => checkDraft($("#input").value || S.suggest?.reply || "", "send");
  $("#btn-satisfaction").onclick = () => checkDraft($("#input").value || "", "send", {
    ask_satisfaction: true,
    resolved: S.detail?.status === "closed",
  });
  $("#btn-vision").onclick = () => $("#vision-file").click();
  $("#vision-file").onchange = (e) => {
    recognizeScreenshot(e.target.files?.[0]);
    e.target.value = "";
  };
  $("#btn-followup").onclick = createFollowupPrompt;
  $("#btn-open-close").onclick = () => { $("#close-panel").hidden = false; };
  $("#btn-close-cancel").onclick = () => { $("#close-panel").hidden = true; };
  $("#btn-close-confirm").onclick = closeSession;
  $("#btn-extract").onclick = runExtract;
  $("#btn-apply").onclick = applyDrafts;
  $("#btn-refresh-insights").onclick = loadInsights;
  function reviewPage(offset) {
    S.reviewOffset = offset;
    $("#reviewQueue").replaceChildren();
    $("#reviewQueue").scrollTop = 0;
    $("#quality-review-list").scrollTop = 0;
    loadInsights();
  }
  for (const id of ["reviewAgent", "reviewDays", "reviewProject", "quality-review-status", "quality-review-level"]) {
    $("#" + id).onchange = () => reviewPage(0);
  }
  $("#prevReview").onclick = () => reviewPage(Math.max(0, S.reviewOffset - 20));
  $("#nextReview").onclick = () => reviewPage(S.reviewOffset + 20);
  $("#btn-refresh-myqa").onclick = loadMyQa;
  $("#btn-refresh-monitor").onclick = loadMonitor;
  $("#btn-voc-refresh").onclick = loadVoc;
  $("#btn-voc-copy").onclick = copyVocFeishu;
  $("#voc-project").onchange = () => {
    S.vocProject = $("#voc-project").value;
    loadVoc();
  };
  $("#voc-start").onchange = loadVoc;
  $("#voc-end").onchange = loadVoc;
  $$("#voc-grain button").forEach((button) => {
    button.onclick = () => {
      S.vocGrain = button.dataset.grain;
      loadVoc();
    };
  });
  $$("#voc-audience button").forEach((button) => {
    button.onclick = () => {
      S.vocAudience = button.dataset.audience;
      loadVoc();
    };
  });
  $("#monitor-project").onchange = loadMonitor;
  $("#monitor-days").onchange = loadMonitor;
  $("#monitor-agent").onchange = loadMonitor;
  $("#monitor-platform").onchange = loadMonitor;
  $("#monitor-level").onchange = loadMonitor;
  $$(".mode-tab[data-monitor-mode]").forEach((btn) => {
    btn.onclick = () => {
      const mode = btn.dataset.monitorMode;
      if (!mode || mode === S.monitorMode) return;
      S.monitorMode = mode;
      $$(".mode-tab[data-monitor-mode]").forEach((b) => b.classList.toggle("active", b === btn));
      loadMonitor();
    };
  });
  const receptionRefresh = $("#btn-refresh-reception");
  if (receptionRefresh) receptionRefresh.onclick = loadReception;
  ["#reception-platform", "#reception-valid-only"].forEach((selector) => {
    const node = $(selector);
    if (node) node.onchange = loadReception;
  });
  ["#reception-start", "#reception-end"].forEach((selector) => {
    const node = $(selector);
    if (node) node.onchange = () => {
      S.receptionHour = "";
      loadReception();
    };
  });
  const receptionHour = $("#reception-hour");
  if (receptionHour) {
    receptionHour.onchange = () => {
      S.receptionHour = receptionHour.value;
      loadReception();
    };
  }
  const receptionProject = $("#reception-project");
  if (receptionProject) {
    receptionProject.onchange = () => {
      S.receptionProject = receptionProject.value;
      loadReception();
    };
  }
  const receptionSyncButton = $("#btn-reception-sync");
  if (receptionSyncButton) receptionSyncButton.onclick = runReceptionSync;
  const saveSupervisorBtn = $("#btn-save-supervisor");
  if (saveSupervisorBtn) saveSupervisorBtn.onclick = saveSupervisor;
  const testSupervisorBtn = $("#btn-sup-test");
  if (testSupervisorBtn) testSupervisorBtn.onclick = testSupervisor;
  $("#qa-project").onchange = () => { S.qaProject = $("#qa-project").value; loadInsights(); };
  $("#qa-case-close").onclick = () => { $("#qa-case-modal").hidden = true; S.qaCase = null; };
  $("#qa-case-modal").onclick = (event) => {
    if (event.target === $("#qa-case-modal")) {
      $("#qa-case-modal").hidden = true;
      S.qaCase = null;
    }
  };
  $("#btn-kb-new").onclick = () => { $("#kb-form").hidden = !$("#kb-form").hidden; if (!$("#kb-form").hidden) $("#kb-form-q").focus(); };
  $("#btn-kb-cancel").onclick = () => { $("#kb-form").hidden = true; };
  $("#kb-form").onsubmit = saveKbEntry;
  $("#kb-project").onchange = () => { S.kbProject = $("#kb-project").value; loadKb(); };
  $("#kb-kind").onchange = loadKb;
  $("#kb-scope").onchange = loadKb;
  $("#kb-status").onchange = loadKb;
  $("#kb-search").oninput = () => {
    clearTimeout(S.kbTimer);
    S.kbTimer = setTimeout(loadKb, 220);
  };
  $("#ex-all").onchange = (e) => {
    $$("#extract-body input[type=checkbox]").forEach((el) => {
      el.checked = e.target.checked;
      const i = +el.dataset.i;
      el.checked ? S.checked.add(i) : S.checked.delete(i);
    });
    updateApply();
  };
  $("#input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage("agent");
    }
  });
  $$("#filters .chip").forEach((c) => c.onclick = () => {
    $$("#filters .chip").forEach((x) => x.classList.remove("active"));
    c.classList.add("active");
    S.filter = c.dataset.filter;
    renderList();
  });

  initializeSession().then(async (user) => {
    if (user.must_change_password) {
      return;
    }
    await refresh();
    const qp = new URLSearchParams(location.search);
    const proj = qp.get("project");
    if (proj) {
      S.project = proj;
      const sel = $("#filter-project");
      if (sel) sel.value = proj;
      renderList();
    }
    const h = location.hash.replace("#", "");
    if (h && APP_VIEWS.includes(h)) {
      switchView(h);
    } else {
      switchView("overview");
    }
  }).catch((error) => {
    toast(error.message || "账号信息加载失败");
  });
  S.timer = setInterval(() => { if (!$("#view-work").hidden) refresh(); }, 2000);
  S.monitorTimer = setInterval(() => {
    if (document.hidden || S.forcedPasswordChange) return;
    if (!$("#view-monitor").hidden) loadMonitor();
    if (!$("#view-overview").hidden && !$("#evidence").open) loadOverview();
  }, 10000);
}

boot();
