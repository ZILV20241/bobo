// The monitor counts detected risks. Only the review API returns formal decisions.
function projectOptions(select, names, label = "全部项目") {
  const value = select.value;
  select.replaceChildren(new Option(label, ""));
  for (const name of new Set([...names, value].filter(Boolean))) {
    select.add(new Option(name, name));
  }
  select.value = value;
}

function trendChart(series, keys, mini = false) {
  if (!series.length) return "";
  const width = mini ? 90 : 700;
  const height = mini ? 36 : 230;
  const left = mini ? 2 : 40;
  const floor = height - (mini ? 2 : 28);
  const top = mini ? 4 : 14;
  const peak = Math.max(1, ...series.flatMap(row => keys.map(k => row[k])));
  const unit = Math.ceil(peak / 4);
  const x = i => left + (width - left - (mini ? 2 : 26)) * (series.length === 1 ? .5 : i / (series.length - 1));
  const y = n => floor - n * (floor - top) / (mini ? peak : unit * 4);
  let svg = '<svg viewBox="0 0 ' + width + ' ' + height + '" aria-hidden="true">';
  if (!mini) {
    for (let i = 0; i <= 4; i++) {
      const h = y(unit * i);
      svg += `<path d="M${left} ${h}H685" stroke="#383b41" stroke-dasharray="4 4"/>
        <text x="31" y="${h+4}" text-anchor="end">${unit*i}</text>`;
    }
  }
  keys.forEach((key, j) => {
    const color = mini ? "currentColor" : ["#ffc45f", "#77dbff"][j];
    // Midpoint cubic segments stay between adjacent values.
    const path = series.map((row, i) => {
      if (!i) return "M" + x(i) + " " + y(row[key]);
      const mid = (x(i-1) + x(i)) / 2;
      return `C${mid} ${y(series[i-1][key])} ${mid} ${y(row[key])} ${x(i)} ${y(row[key])}`;
    }).join(" ");
    if (!mini) svg += `<defs><linearGradient id="area${j}" x2="0" y2="1">
      <stop stop-color="${color}" stop-opacity=".21"/><stop offset="1" stop-color="${color}" stop-opacity="0"/>
      </linearGradient></defs><path d="${path} V${floor} H${x(0)} Z" fill="url(#area${j})"/>`;
    svg += `<path d="${path}" fill="none" stroke="${color}" stroke-width="${mini ? 1.4 : 2.2}" stroke-linejoin="round"/>`;
    if (series.length === 1) svg += `<circle cx="${x(0)}" cy="${y(series[0][key])}" r="3" fill="${color}"/>`;
  });
  if (!mini) series.forEach((row,i) => {
    const stride = Math.ceil(series.length / 9);
    if (!(i % stride)) svg += `<text x="${x(i)}" y="225" text-anchor="middle">${esc(row.label)}</text>`;
  });
  return svg + "</svg>";
}

let dashRequest = 0;
async function loadOverview() {
  loadToday($("#teamToday"));
  const id = ++dashRequest;
  const params = new URLSearchParams({
    state: "sent", days: $("#dashDays").value,
    platform: $("#dashPlatform").value, project: $("#dashProject").value,
  });
  $("#dashTime").textContent = "正在同步…";
  const [risks, review] = await Promise.allSettled([
    api("/api/monitor/summary?" + params),
    can("qa.review") ? api("/api/quality/review/queue?days=7&limit=1") : null,
  ]);
  if (id !== dashRequest) return;
  renderPriorities(review.value?.summary);
  const counts = review.value?.summary?.counts;
  const pending = (counts?.pending || 0) + (counts?.appealed || 0);
  const bell = $("#dashBell");
  bell.hidden = !can("qa.review");
  bell.classList.toggle("has-tasks", pending > 0);
  bell.title = counts ? "近 7 天待处理 " + pending + " 条" : "查看复核队列";
  bell.setAttribute("aria-label", bell.title);
  $("#tasks").innerHTML = counts ? [
    ["pending", "待人工复核", "◎"], ["appealed", "待处理申诉", "⚖"],
    ["confirmed", "已确认", "✓"], ["dismissed", "判为误报", "⊘"],
  ].map(([key,label,icon]) => `<button data-queue="${key}"><i>${icon}</i>${label}<strong>${counts[key] || 0}</strong>›</button>`).join("")
    : (can("qa.review") ? "复核数据暂不可用，请刷新" : "当前账号无复核权限");
  $("#dashError").hidden = !!risks.value;
  if (!risks.value) {
    $("#dashError").textContent = "监控加载失败，请重试 · " + risks.reason.message;
    for (const sel of ["#dashKpis","#trendPlot","#riskRows","#dashTime"]) $(sel).replaceChildren();
    return;
  }
  const { series, totals, by_level, recent, projects } = risks.value;
  projectOptions($("#dashProject"), ["超能下蛋鸭","一路狂飙", ...projects], "项目筛选");
  $("#raceSubtitle").textContent = params.get("project") || "超能下蛋鸭　 /　 一路狂飙";
  const high = by_level.find(row => row.level === "A")?.count || 0;
  $("#dashKpis").innerHTML = [
    ["风险事件", totals.events, "events"], ["问题点", totals.issues, "issues"],
    ["涉及坐席", totals.agents, null], ["错字与术语", totals.typos, "typos"], ["A 类线索", high, "high"],
  ].map(([label,n,key]) => `<article class="dash-box">${label}<div><b>${n.toLocaleString()}</b>${key ? trendChart(series,[key],true) : '<span>人</span>'}</div></article>`).join("");
  $("#trendPlot").innerHTML = totals.events ? trendChart(series,["events","high"]) +
    '<div class="plot-hit">' + series.map((r,i) => `<button style="flex:${i && i < series.length-1 ? 2 : 1}" aria-label="${esc(r.label)}，事件 ${r.events}，A 类 ${r.high}"><span>${esc(r.label)}<br>事件 ${r.events} · A 类 ${r.high}</span></button>`).join("") + '</div>'
    : '<div class="empty">所选范围暂无已发送风险事件</div>';
  $("#riskRows").innerHTML = recent.slice(0,8).map((row,i) => {
    const issue = [...row.issues].sort((a,b) => a.level.localeCompare(b.level))[0];
    return `<tr><td><b class="severity ${esc(issue.level)}">${esc(issue.level)} 类</b></td>
      <td>${esc(issue.name)}${row.issues.length > 1 ? " 等 " + row.issues.length + " 项" : ""}</td>
      <td>${esc(row.agent)}</td><td>${esc(row.project || "未识别")}</td><td>${esc(monitorPlatformName(row.platform))}</td>
      <td>${esc(monitorTime(row.received_at))}</td><td><button class="jump" data-risk="${i}">查看详情　›</button></td></tr>`;
  }).join("") || '<tr><td colspan="7" class="empty">没有匹配的风险记录</td></tr>';
  $("#riskRows").onclick = e => {
    const button = e.target.closest("[data-risk]");
    if (!button) return;
    const row = recent[Number(button.dataset.risk)];
    $("#riskDetail").innerHTML = `<h2>风险详情</h2><p>${esc(row.agent)} · ${esc(row.project)} · ${esc(monitorTime(row.received_at))}</p>
      <blockquote>${esc(row.draft_excerpt)}</blockquote>` + row.issues.map(item =>
      `<h3>${esc(item.level)} 类 · ${esc(item.name)}</h3><p>${esc(item.message)}</p><p>命中证据　${esc(item.evidence || "需人工核对")}</p>`).join("");
    $("#evidence").showModal();
  };
  $("#dashTime").textContent = "仅统计已发送消息的风险线索，须经人工复核定责　·　更新于 " + new Date().toLocaleTimeString("zh-CN");
}

function bindOverview() {
  for (const select of $$(".bar select")) select.onchange = loadOverview;
  $("#dashRefresh").onclick = loadOverview;
  $("#goMonitor").onclick = () => {
    projectOptions($("#monitor-project"), Array.from($("#dashProject").options, o => o.value));
    for (const key of ["days","platform","project"]) $("#monitor-"+key).value = $("#dash"+key[0].toUpperCase()+key.slice(1)).value;
    $("#monitor-level").value = $("#monitor-agent").value = "";
    S.monitorMode = "sent";
    $$(".mode-tab").forEach(el => el.classList.toggle("active",el.dataset.monitorMode === "sent"));
    switchView("monitor");
  };
  $("#dashBell").onclick = () => openQueue("actionable");
  $("#tasks").onclick = e => {
    const button = e.target.closest("[data-queue]");
    if (button) openQueue(button.dataset.queue);
  };
  $("#priorities").onclick = event => {
    const item = event.target.closest("button[data-target]");
    if (item) openQueue(item.dataset.target, item.dataset.grade || "");
  };
  function openQueue(status, grade = "") {
    $("#reviewDays").value = "7";
    $("#reviewQueue").replaceChildren();
    $("#reviewAgent").value = $("#reviewProject").value = "";
    $("#quality-review-level").value = grade;
    $("#quality-review-status").value = status;
    S.reviewOffset = 0;
    switchView("insights");
    $("#view-insights").scrollTop = 0;
  };
}

async function loadTeamBrief() {
  const node = $("#teamBrief");
  const save = $("#saveBrief");
  save.disabled = true;
  node.textContent = "正在汇总已复核结果…";
  try {
    const {summary} = await api("/api/quality/review/queue?days=7&limit=1");
    const c = summary.counts;
    const reviewed = c.confirmed + c.dismissed + c.appealed + c.appeal_accepted + c.appeal_rejected;
    const ratio = reviewed ? (100*c.dismissed/reviewed).toFixed(1)+"%" : "暂无样本";
    const rows = summary.by_agent.filter(r => r.agent !== "未识别坐席");
    node.innerHTML = `<p>近七天共 ${summary.total} 条线索，待复核 ${c.pending} 条，申诉待处理 ${c.appealed} 条。初审误报占比 ${ratio}（${c.dismissed} / ${reviewed}）。</p>
      <p>${c.appealed ? "优先核对申诉证据，再处理待复核线索。" : c.pending ? "请优先核对待复核的高风险线索。" : "当前没有积压的复核或申诉。"}</p>
      <div class="scroll-table"><table><thead><tr><th>坐席</th><th>待复核</th><th>确认</th><th>误报</th><th>申诉中</th><th>当前扣分</th><th>重复确认问题</th></tr></thead>
      <tbody>${rows.map(r => `<tr><td><button class="jump" data-agent="${esc(r.agent)}">${esc(r.agent)}　↗</button></td><td>${r.pending}</td><td>${r.confirmed}</td><td>${r.dismissed}</td><td>${r.appealed}</td><td>${r.deduction}</td><td>${r.recurring ? esc(r.recurring.name) + " × " + r.recurring.count : "—"}</td></tr>`).join("")}</tbody></table></div>`;
    node.onclick = event => {
      const button = event.target.closest("[data-agent]");
      if (!button) return;
      $("#reviewQueue").replaceChildren();
      $("#reviewAgent").value = button.dataset.agent;
      $("#reviewDays").value = "7";
      $("#reviewProject").value = $("#quality-review-status").value = $("#quality-review-level").value = "";
      S.reviewOffset = 0;
      switchView("insights");
      $("#view-insights").scrollTop = 0;
    };
    save.disabled = false;
    save.onclick = () => {
      const link = document.createElement("a");
      link.href = URL.createObjectURL(new Blob([node.innerText], {type:"text/plain;charset=utf-8"}));
      link.download = "BOBO-近七天质检简报.txt";
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    };
  } catch (e) { node.textContent = "简报暂不可用 · " + e.message; }
}
