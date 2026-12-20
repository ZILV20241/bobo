// One source per decision. Review reminders never change the formal ledger.
function renderPriorities(summary) {
  const node = $("#priorities");
  if (!summary?.attention) {
    node.textContent = "复核数据暂不可用，请刷新核对。";
    return;
  }
  const { pending_a, slow, oldest_pending } = summary.attention;
  const recurring = summary.by_agent.filter(row => row.recurring && row.agent !== "未识别坐席");
  const hours = oldest_pending ? Math.max(0, Math.floor((Date.now() - Date.parse(oldest_pending)) / 3600000)) : 0;
  const rows = [
    ["pending", "A", "A 类待核", pending_a, "先核实原话和判定依据", "urgent"],
    ["slow", "", "严重超时", slow, "首响或会话均响超过 10 分钟", "urgent"],
    ["appealed", "", "申诉待处理", summary.counts.appealed, "核对员工补充的上下文", "warn"],
    ["oldest", "", "待复核总量", summary.counts.pending, oldest_pending ?
      "最早线索距今 " + (hours ? hours + " 小时" : "不足 1 小时") : "暂无积压", "warn"],
    ["recurring", "", "重复问题人数", recurring.length, "同一问题已确认至少两次", "coach"],
  ];
  const markup = rows.map(([target, grade, title, count, hint, style]) =>
    `<button data-target="${target}" data-grade="${grade}" class="${count ? style : ""}">
      <span>${title} ↗</span><strong>${count}</strong><small>${hint}</small></button>`).join("");
  if (node.innerHTML !== markup) node.innerHTML = markup;
}

function renderPersonalPlan(items, summary) {
  const formal = items.filter(row => ["confirmed", "appeal_rejected"].includes(row.status));
  const groups = new Map();
  for (const row of formal) {
    if (!groups.has(row.issue_name)) groups.set(row.issue_name, { row, n: 0 });
    const group = groups.get(row.issue_name);
    if (row.final_level === "A" && group.row.final_level !== "A") group.row = row;
    group.n++;
  }
  const ranked = Array.from(groups.values()).sort((a,b) =>
    Number(b.row.final_level === "A") - Number(a.row.final_level === "A") || b.n - a.n);
  $("#personalPlan").innerHTML = `<div class="panel-head"><h2>优先改进</h2>
    <span class="muted">近 30 天 · 仅本人正式结果 · 申诉中和已撤销的记录不参与排序</span></div>
    <div class="coach-list">${ranked.slice(0,3).map(({row,n}) =>
      `<article><strong>${esc(row.issue_name)} · ${n} 次</strong>
      <p>${esc(row.review_note || row.issue_message || "请核对发送内容与质检依据。")}</p>
      ${row.replacement ? `<p>建议核对用词　${esc(row.replacement)}</p>` : ""}
      <button class="jump" data-focus-result="${items.indexOf(row)}">查看对应记录 →</button></article>`).join("") ||
      "<p>暂无需要复盘的正式结果。接待时请留意插件侧栏的等候提醒和发送前检查。</p>"}
    ${summary.appealed ? `<button class="ghost" data-show-appeals>跟进 ${summary.appealed} 项申诉 →</button>` : ""}</div>`;
}

let reportRequest = 0;
async function loadServiceReport() {
  const seq = ++reportRequest;
  const project = $("#reportProject");
  project.hidden = !can("board");
  const params = new URLSearchParams({days: $("#reportDays").value});
  if (!project.hidden) params.set("project", project.value);
  const node = $("#serviceReport");
  node.textContent = "正在统计已导入的会话…";
  $("#printReport").disabled = true;
  try {
    const report = await api("/api/service-report?" + params);
    if (seq !== reportRequest) return;
    const {current:c, previous:p, days, trend, decisions} = report;
    const complete = c.covered_days === days && p.covered_days === days;
    function card(key, title, base, suffix = "%") {
      const value = c[key];
      const delta = complete && value != null && p[key] != null
        ? Math.round((value - p[key]) * 10) / 10 : null;
      const change = delta == null ? "暂无可比数据" :
        "较上期 " + (delta > 0 ? "+" : "") + delta + (suffix ? " 个百分点" : " 次");
      return `<article><span>${title}</span><strong>${value == null ? "—" : value + suffix}</strong>
        <small>${base}</small><small>${change}</small></article>`;
    }
    const peak = Math.max(1, ...trend.map(row => row.sessions));
    const dates = new Map(trend.map(row => [row.date,row.sessions]));
    const bars = Array.from({length:days}, (_,i) => {
      const date = new Date(c.start + "T00:00:00Z");
      date.setUTCDate(date.getUTCDate() + i);
      const iso = date.toISOString().slice(0,10);
      const n = dates.get(iso);
      return `<div title="${iso}"><b>${n ?? "—"}</b><i style="height:${n ? Math.max(2,n/peak*95) : 0}px"></i>
        <small>${days === 7 ? iso.slice(5) : iso.slice(8)}</small></div>`;
    }).join("");
    node.innerHTML = `<div class="report-intro"><h2>${esc(report.name)}</h2>
      <span>${c.start} 至 ${c.end}　·　对照期 ${p.start} 至 ${p.end}</span>
      <p>有记录 ${c.covered_days} / ${days} 天　·　最近有记录 ${report.latest || "暂无"}　·　仅统计已导入的完整自然日</p>
      ${complete ? "" : "<p class='sample-note'>部分日期没有记录，可能未导入或没有会话。暂停显示环比，缺失数据用 — 表示。</p>"}</div>
      <div class="report-grid">
      ${card("sessions","去重会话", "七鱼 " + c.qiyu + " · UDesk " + c.udesk, "")}
      ${card("satisfaction","已评价满意率", "满意 " + c.rated_satisfied + " / 已评价 " + c.rated)}
      ${card("first_resolution_rate","七鱼一次解决率", "可判定 " + c.resolution_samples + " 次")}
      ${card("negative_rate","UDesk 负向率", "负向 " + c.negative + " / " + c.udesk)}
      ${card("alarm_rate","报警会话占比", "报警 " + c.alarms + " / " + c.sessions)}
      </div>
      <section class="panel"><div class="panel-head"><h2>每日会话量</h2><span class="muted">按导入日期统计 · 单位为次</span></div>
        <div class="report-bars">${bars}</div></section>
      <section class="panel"><div class="panel-head"><h2>建议甲方确认</h2>
      <span class="muted">基于七鱼咨询分类 · 同一会话可命中多个主题 · 需核实原因</span></div>
      ${decisions.map(d => `<article class="decision-line"><div><b>${esc(d.title)}</b>
        <p>${d.sessions} 次 · 占项目七鱼会话 ${d.share}%</p></div>
        <div><small>潜在影响</small><p>${esc(d.impact)}</p></div>
        <div><small>建议决策</small><p>${esc(d.action)}</p></div></article>`).join("") ||
        '<p class="empty">本期未匹配到可提报的咨询主题。</p>'}</section>`;
    $("#printReport").disabled = false;
  } catch {
    if (seq === reportRequest) node.textContent = "服务报告加载失败，请检查数据源和项目权限后刷新。";
  }
}

function updateChannelVisibility() {
  $("#account-channel-ud").closest("fieldset").hidden = $("#account-role").value.startsWith("client_");
}

function bindService() {
  $("#account-role").onchange = updateChannelVisibility;
  $("#reportDays").onchange = $("#reportProject").onchange = $("#refreshReport").onclick = loadServiceReport;
  $("#printReport").onclick = () => window.print();
  $("#personalFilters").onclick = event => {
    const button = event.target.closest("button");
    if (!button || !S.myQa) return;
    $$("#personalFilters button").forEach(b => b.setAttribute("aria-pressed", String(b === button)));
    renderMyQa();
  };
  $("#personalPlan").onclick = event => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.hasAttribute("data-show-appeals")) {
      $('[data-personal="appealed"]').click();
      $("#myqa-list").scrollIntoView({block:"nearest"});
    } else {
      $('[data-personal="all"]').click();
      $("#myqa-list").children[Number(button.dataset.focusResult)]?.scrollIntoView({block:"center"});
    }
  };
}

async function loadToday(node) {
  const request = node.requestId = (node.requestId || 0) + 1;
  try {
    const m = await api("/api/service-today");
    if (node.requestId !== request) return;
    const rate = m.first ? Math.round(1000 * m.within / m.first) / 10 + "%" : "—";
    const scope = node.id === "myToday" ? "本人" : "全团队";
    node.innerHTML = `<strong>今日 · ${scope}</strong>
      <span>接待 <b>${m.sessions}</b> 人次</span>
      <span>60 秒内首响 <b>${rate}</b>　${m.within}/${m.first}</span>
      <span>均响 <b>${m.samples ? m.average + " 秒" : "—"}</b></span>
      <span title="90% 的已回复样本不超过此值">响应 P90 <b>${m.samples ? m.p90 + " 秒" : "—"}</b></span>
      <small>${m.latest ? "最近采集 " + esc(m.latest) + " · 已回复 " + m.samples + " 次" : "暂无采集记录，请核对插件连接"}</small>`;
  } catch {
    if (node.requestId === request) node.textContent = "今日接待数据暂不可用";
  }
}
