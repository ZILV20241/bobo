const B = {
  data: null,
  busy: false,
};

const $b = (selector) => document.querySelector(selector);
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => (
  { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]
));

async function boardApi(path) {
  const response = await fetch(path);
  if (!response.ok) {
    let message = `${response.status} ${path}`;
    try {
      const data = await response.json();
      message = data.error || message;
    } catch { /* Keep the status message. */ }
    throw new Error(message);
  }
  return response.json();
}

function metric(value, suffix = "") {
  return `${Number(value || 0).toLocaleString("zh-CN")}${suffix}`;
}

function percent(value) {
  return `${Math.round(Number(value || 0) * (Number(value) <= 1 ? 100 : 1))}%`;
}

function statusLabel(data, key) {
  return {
    ai_triage: "AI 初筛",
    human_review: "人工复核",
    client_confirmed: "甲方确认",
    appeal: "申辩中",
    closed: "已关闭",
  }[key] || data[key]?.label || key;
}

function formatTime(value) {
  if (!value) return "时间未知";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

async function loadBoard() {
  if (B.busy) return;
  B.busy = true;
  $("#board-refresh").disabled = true;
  $("#board-error").hidden = true;
  const params = new URLSearchParams({
    project: $("#board-project").value,
    days: $("#board-days").value,
  });
  try {
    B.data = await boardApi(`/api/board/summary?${params.toString()}`);
    renderBoard();
  } catch (error) {
    $("#board-error").hidden = false;
    $("#board-error").textContent = `看板加载失败：${error.message}`;
  } finally {
    B.busy = false;
    $("#board-refresh").disabled = false;
  }
}

function renderBoard() {
  const data = B.data;
  if (!data) return;
  const totals = data.totals || {};
  $("#board-generated").textContent = `更新于 ${formatTime(data.generated_at)}`;
  $("#board-kpis").innerHTML = `
    <div class="kpi"><span>质检会话</span><b>${metric(totals.quality_sessions)}</b><em>均分 ${totals.avg_score || 0} · 及格 ${percent(totals.pass_rate)}</em></div>
    <div class="kpi warn"><span>待闭环问题</span><b>${metric(totals.open_cases)}</b><em>共 ${metric(totals.cases)} 项甲方质检事件</em></div>
    <div class="kpi danger"><span>A 类红线未闭环</span><b>${metric(totals.redline_cases)}</b><em>隐私、错误 ID、结果承诺等</em></div>
    <div class="kpi warn"><span>复发问题</span><b>${metric(totals.recurrence_cases)}</b><em>同类问题出现超过一次</em></div>
    <div class="kpi"><span>待回访</span><b>${metric(totals.open_followups)}</b><em>承诺核实、反馈和补发后闭环</em></div>
    <div class="kpi ${totals.monitor_a ? "danger" : ""}"><span>实时错误点</span><b>${metric(totals.monitor_issues)}</b><em>A 类 ${totals.monitor_a || 0} · 错字 ${totals.monitor_typos || 0}</em></div>`;

  $("#project-cards").innerHTML = (data.projects || []).map((project) => {
    const quality = project.quality || {};
    return `<article class="project-card ${project.id === "speed_rush" ? "speed" : "egg"}">
      <header><h3>${esc(project.name)}</h3><b>${quality.avg_score || 0}</b></header>
      <div class="project-metrics">
        <span>质检会话<b>${project.quality.sessions || 0}</b></span>
        <span>及格率<b>${percent(project.quality.pass_rate)}</b></span>
        <span>待闭环<b>${project.open_cases || 0}</b></span>
        <span>A 类未闭环<b>${project.redline_cases || 0}</b></span>
        <span>复发问题<b>${project.recurrence_cases || 0}</b></span>
        <span>实时错误<b>${project.monitor_issues || 0}</b></span>
      </div>
    </article>`;
  }).join("") || `<div class="empty">暂无项目数据</div>`;

  const statusTotal = Math.max(1, Object.values(data.status_counts || {}).reduce((sum, value) => sum + Number(value || 0), 0));
  $("#status-pipeline").innerHTML = Object.entries(data.status_counts || {}).map(([key, count]) => `
    <div class="pipeline-row">
      <span>${esc(statusLabel(data.status_counts, key))}</span>
      <i><b style="width:${Math.max(count ? 5 : 0, Math.round(count / statusTotal * 100))}%"></b></i>
      <em>${count || 0}</em>
    </div>`).join("");

  $("#risk-lanes").innerHTML = (data.risk_lanes || []).map((lane) => `
    <article class="risk-lane">
      <header><h3>${esc(lane.title)}</h3><span class="count">${lane.open || 0}</span></header>
      <p>建议责任：${esc(lane.owner_hint)}</p>
      <div class="risk-pills">
        <span>事件 ${lane.total || 0}</span>
        ${lane.redline ? `<span class="red">红线 ${lane.redline}</span>` : ""}
        ${lane.recurrence ? `<span class="orange">复发 ${lane.recurrence}</span>` : ""}
      </div>
      <div class="risk-top">${lane.top_case ? `${esc(lane.top_case.project)}：${esc(lane.top_case.finding)}` : "当前无未闭环问题"}</div>
    </article>`).join("");

  $("#priority-body").innerHTML = (data.priority_queue || []).map((item) => `
    <tr>
      <td><span class="level ${esc(item.level)}">${esc(item.level)}</span></td>
      <td>${esc(item.project)}</td>
      <td class="issue-cell"><strong>${esc(item.category)}</strong><span>${esc(item.finding)}</span></td>
      <td>${item.occurrences > 1 ? `复发 ${item.occurrences}` : "首次"}</td>
      <td><span class="status">${esc(item.status_label || item.status)}</span></td>
      <td>${esc(item.assignee)}</td>
    </tr>`).join("") || `<tr><td colspan="6" class="empty">当前没有待处理问题</td></tr>`;

  const clusterHtml = (data.monitor?.clusters || []).slice(0, 4).map((cluster) => `
    <div class="cluster-alert">
      <strong>聚集预警 · ${cluster.count} 条</strong>
      <span>${esc(cluster.project)}：${esc(cluster.issue_name)}</span>
      <em>${cluster.agents?.length || 0} 名坐席，最近 ${esc(formatTime(cluster.last_seen))}</em>
    </div>`).join("");
  $("#realtime-list").innerHTML = clusterHtml + ((data.monitor?.recent || []).slice(0, 8).map((event) => `
    <article class="realtime-event">
      <header><strong>${esc(event.agent || "未识别坐席")} · ${esc(event.project_name || event.project || "未识别项目")}</strong><time>${esc(formatTime(event.received_at))}</time></header>
      <p>${esc(event.draft_excerpt || "（草稿为空）")}</p>
      <div class="realtime-issues">${(event.issues || []).slice(0, 5).map((issue) => `
        <span class="${issue.level === "A" ? "red" : ""}">${esc(issue.level)} · ${esc(issue.name)}</span>`).join("")}</div>
    </article>`).join("") || `<div class="empty">当前范围没有实时草稿错误</div>`);

  const issueMax = Math.max(1, ...(data.monitor?.by_issue || []).map((item) => item.count || 0));
  $("#issue-bars").innerHTML = (data.monitor?.by_issue || []).slice(0, 10).map((item) => `
    <div class="bar-row">
      <span title="${esc(item.name)}">${esc(item.name)}</span>
      <i><b style="width:${Math.round((item.count || 0) / issueMax * 100)}%"></b></i>
      <em>${item.count || 0}</em>
    </div>`).join("") || `<div class="empty">暂无数据</div>`;

  $("#rule-drafts").innerHTML = (data.rule_drafts || []).slice(0, 6).map((item) => `
    <div class="rule-item">
      <strong>${esc(item.name || item.title || item.rule || "规则草案")}</strong>
      <span>${esc(item.status || "待审批")} · ${esc(item.project || "项目规则")}</span>
    </div>`).join("") || `<div class="empty">暂无待审批规则</div>`;
}

$("#board-refresh").addEventListener("click", loadBoard);
$("#board-project").addEventListener("change", loadBoard);
$("#board-days").addEventListener("change", loadBoard);
loadBoard();
