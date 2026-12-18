// ==UserScript==
// @name         BPO AI 副驾（UDesk / 七鱼）
// @namespace    bpo.copilot
// @version      0.2.0
// @description  在 UDesk / 网易七鱼坐席工作台里生成回复、识别客户截图，并在发送前执行项目/ID/隐私/承诺/回访守卫
// @author       BPO
// @match        *://*.udesk.cn/*
// @match        *://*.udesk.com/*
// @match        *://*.qiyukf.com/*
// @match        *://*.qiyu.com/*
// @grant        GM_xmlhttpRequest
// @grant        GM_getValue
// @grant        GM_setValue
// @connect      127.0.0.1
// @connect      localhost
// @connect      *
// @run-at       document-idle
// ==/UserScript==

(function () {
  "use strict";

  const DEFAULTS = {
    api: "http://127.0.0.1:8767",
    project: "",
    containerSel: "",
    inputSel: "",
    playerIdSel: "",
    backendIdSel: "",
    summarySel: "",
    categorySel: "",
    imageSel: "",
    sendSel: "",
    expectedForm: "",
  };
  let lastVision = { text: "", projects: [], player_ids: [], collected_at: "" };
  let allowNextSend = false;
  let activeApi = store.get("api").replace(/\/$/, "");
  let serviceProbe = null;
  const store = {
    get: (k) => {
      try { return GM_getValue(k, DEFAULTS[k]); } catch (e) { return localStorage.getItem("bpo_" + k) ?? DEFAULTS[k]; }
    },
    set: (k, v) => {
      try { GM_setValue(k, v); } catch (e) { localStorage.setItem("bpo_" + k, v); }
    },
  };

  const CONTAINER_CANDIDATES = [
    ".message-list", ".chat-content", ".msg-list", ".session-content",
    ".chat-message-list", "[class*='message-list']", "[class*='chat-content']",
    "[class*='msg-list']", "[class*='conversation']", "[class*='session'] [class*='content']",
  ];
  const INPUT_CANDIDATES = [
    "textarea", "[contenteditable='true']", ".chat-input textarea",
    "[class*='editor'] [contenteditable='true']", "[class*='input'] textarea",
  ];

  function pickContainer() {
    const custom = store.get("containerSel");
    if (custom) {
      const el = document.querySelector(custom);
      if (el) return el;
    }
    let best = null, bestLen = 0;
    for (const sel of CONTAINER_CANDIDATES) {
      document.querySelectorAll(sel).forEach((el) => {
        if (!el.offsetParent) return;
        const len = (el.innerText || "").length;
        if (len > bestLen && len < 6000) { best = el; bestLen = len; }
      });
    }
    return best;
  }

  function grabText() {
    const el = pickContainer();
    if (el) {
      const lines = (el.innerText || "").split("\n").map((s) => s.trim())
        .filter((s) => s && s.length > 1 && !/^\d{1,2}:\d{2}/.test(s));
      return lines.slice(-6).join("\n");
    }
    const sel = String(window.getSelection() || "").trim();
    return sel.length ? sel : "";
  }

  function fillInput(text) {
    const custom = store.get("inputSel");
    let target = custom ? document.querySelector(custom) : null;
    if (!target) {
      const all = [];
      for (const sel of INPUT_CANDIDATES) document.querySelectorAll(sel).forEach((el) => {
        if (el.offsetParent) all.push(el);
      });
      target = all[all.length - 1];
    }
    if (!target) return false;
    if (target.tagName === "TEXTAREA" || target.tagName === "INPUT") {
      const setter = Object.getOwnPropertyDescriptor(target.constructor.prototype, "value").set;
      setter.call(target, text);
    } else {
      target.focus();
      target.innerText = text;
      target.dispatchEvent(new InputEvent("input", { bubbles: true, data: text }));
    }
    target.dispatchEvent(new Event("input", { bubbles: true }));
    target.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  }

  function readInput() {
    const custom = store.get("inputSel");
    let target = custom ? document.querySelector(custom) : null;
    if (!target) {
      const all = [];
      for (const sel of INPUT_CANDIDATES) document.querySelectorAll(sel).forEach((el) => {
        if (el.offsetParent) all.push(el);
      });
      target = all[all.length - 1];
    }
    if (!target) return "";
    if (target.tagName === "TEXTAREA" || target.tagName === "INPUT") return String(target.value || "").trim();
    return String(target.innerText || target.textContent || "").trim();
  }

  function valueOf(selector, root = document) {
    if (!selector) return "";
    const el = root.querySelector(selector);
    if (!el) return "";
    return String(el.value || el.innerText || el.textContent || el.getAttribute("data-id") || "").trim();
  }

  function currentProject() {
    return $(".project")?.value || "";
  }

  function currentContext(draft, stage = "send") {
    const context = grabText();
    return {
      project: currentProject(),
      channel: location.hostname.includes("qiyu") ? "qiyu" : "udesk",
      current_player_id: valueOf(store.get("playerIdSel")),
      backend_player_id: valueOf(store.get("backendIdSel")),
      customer_text: context,
      screenshot_text: lastVision.text,
      screenshot_projects: lastVision.projects,
      draft,
      stage,
      summary: valueOf(store.get("summarySel")),
      category: valueOf(store.get("categorySel")),
      form_ok: !store.get("expectedForm") || location.href.includes(store.get("expectedForm")),
      form_url: location.href,
      previous_agent_messages: [],
    };
  }

  async function guardCheck(draft, stage = "send", extra = {}) {
    const result = await api("/api/guard/check", { ...currentContext(draft, stage), ...extra });
    showGuards(result);
    return result;
  }

  function showGuards(result) {
    const box = $(".guards");
    const issues = result?.issues || [];
    box.className = "guards " + (result?.blocked ? "block" : issues.length ? "warn" : "ok");
    box.replaceChildren();
    const title = document.createElement("b");
    title.textContent = result?.blocked
      ? "禁止继续，请先处理"
      : issues.length ? `发送前提醒：${issues.length} 项` : "发送前检查通过";
    box.appendChild(title);
    for (const issue of issues) {
      const line = document.createElement("div");
      line.textContent = `${issue.title}：${issue.action}`;
      box.appendChild(line);
    }
  }

  async function imageToBase64(url) {
    const blob = await new Promise((resolve, reject) => {
      GM_xmlhttpRequest({
        method: "GET",
        url,
        responseType: "arraybuffer",
        timeout: 30000,
        onload: (r) => resolve(new Blob([r.response])),
        onerror: () => reject(new Error("无法读取客户图片")),
        ontimeout: () => reject(new Error("读取客户图片超时")),
      });
    });
    const dataUrl = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(new Error("图片编码失败"));
      reader.readAsDataURL(blob);
    });
    return dataUrl.split(",", 2)[1];
  }

  function gmGetJson(url) {
    return new Promise((resolve, reject) => {
      GM_xmlhttpRequest({
        method: "GET",
        url,
        timeout: 5000,
        onload: (response) => {
          try { resolve(JSON.parse(response.responseText)); }
          catch (e) { resolve({}); }
        },
        onerror: () => reject(new Error("offline")),
        ontimeout: () => reject(new Error("timeout")),
      });
    });
  }

  async function ensureService() {
    if (serviceProbe) return serviceProbe;
    serviceProbe = (async () => {
      const configured = store.get("api").replace(/\/$/, "");
      const candidates = [...new Set([
        configured, "http://127.0.0.1:8767", "http://127.0.0.1:8765",
        "http://127.0.0.1:8766",
      ].filter(Boolean))];
      for (const base of candidates) {
        try {
          const data = await gmGetJson(
            base + "/api/qa/insights?project=" + encodeURIComponent(currentProject() || "egg_duck"),
          );
          if (data && data.quality && data.status_counts) {
            activeApi = base;
            return activeApi;
          }
        } catch (e) { /* Try the next local service candidate. */ }
      }
      activeApi = configured;
      return activeApi;
    })();
    return serviceProbe;
  }

  async function recognizeImage() {
    const selector = store.get("imageSel");
    const container = pickContainer();
    const image = selector ? document.querySelector(selector)
      : container ? Array.from(container.querySelectorAll("img")).at(-1) : null;
    if (!image || !(image.currentSrc || image.src)) {
      $(".src").textContent = "未找到客户图片";
      return;
    }
    $(".src").textContent = "图片识别中…";
    try {
      const image_base64 = await imageToBase64(image.currentSrc || image.src);
      const result = await api("/api/vision/ocr", { image_base64 });
      lastVision = {
        text: result.text || "",
        projects: result.detected_projects || [],
        player_ids: result.player_ids || [],
        collected_at: new Date().toISOString(),
      };
      $(".query").value = [grabText(), result.text].filter(Boolean).join("\n[图片识别]\n");
      await guardCheck("", "send");
      $(".src").textContent = result.text ? "图片识别完成" : "图片未识别出文字";
    } catch (e) {
      $(".src").textContent = "图片识别失败：" + e.message;
    }
  }

  function api(path, body) {
    return ensureService().then((base) => new Promise((resolve, reject) => {
      GM_xmlhttpRequest({
        method: "POST",
        url: base + path,
        headers: { "Content-Type": "application/json" },
        data: JSON.stringify(body || {}),
        timeout: 60000,
        onload: (r) => {
          try { resolve(JSON.parse(r.responseText)); } catch (e) { reject(new Error("响应解析失败")); }
        },
        onerror: () => reject(new Error("无法连接副驾服务，检查 API 地址或服务是否启动")),
        ontimeout: () => reject(new Error("请求超时")),
      });
    }));
  }

  // ---------------- UI ----------------
  const host = document.createElement("div");
  host.style.cssText = "position:fixed;z-index:2147483000;right:20px;bottom:20px;";
  document.documentElement.appendChild(host);
  const root = host.attachShadow({ mode: "open" });

  root.innerHTML = `
  <style>
    *{box-sizing:border-box;font-family:system-ui,-apple-system,"Microsoft YaHei",sans-serif}
    .fab{width:52px;height:52px;border-radius:50%;border:0;cursor:pointer;
      background:linear-gradient(135deg,#2563eb,#7c3aed);color:#fff;font-weight:800;
      box-shadow:0 6px 20px rgba(37,99,235,.35);font-size:15px}
    .panel{position:fixed;right:20px;bottom:80px;width:380px;max-height:76vh;display:none;
      flex-direction:column;background:#fff;border:1px solid #e4e8ef;border-radius:12px;
      box-shadow:0 18px 50px rgba(15,23,42,.18);overflow:hidden}
    .panel.open{display:flex}
    .hd{display:flex;align-items:center;gap:8px;padding:10px 12px;border-bottom:1px solid #eef1f6;
      font-size:13px;font-weight:700;color:#17202e}
    .hd .src{margin-left:auto;font-weight:400;font-size:11px;color:#6b7789}
    .bd{padding:10px 12px;overflow:auto;display:flex;flex-direction:column;gap:8px}
    select,textarea,input{width:100%;border:1px solid #e4e8ef;border-radius:8px;padding:7px 9px;
      font:12.5px/1.5 system-ui;outline:none;background:#fff}
    textarea{resize:vertical;min-height:66px}
    select:focus,textarea:focus,input:focus{border-color:#9db9f7;box-shadow:0 0 0 3px #eaf1ff}
    .row{display:flex;gap:8px}
    .row>*{flex:1}
    button.b{border:0;border-radius:8px;padding:8px 10px;font-size:12.5px;font-weight:600;
      cursor:pointer;background:#2563eb;color:#fff}
    button.b:hover{background:#1d4fd8}
    button.g{background:#fff;border:1px solid #e4e8ef;color:#334155;font-weight:500}
    button.g:hover{background:#f7f9fc}
    .out{border:1px solid #dbe7ff;background:linear-gradient(180deg,#f8fbff,#fff);
      border-radius:9px;padding:10px;font-size:13px;line-height:1.65;white-space:pre-wrap;
      min-height:40px;color:#17202e}
    .meta{font-size:11px;color:#6b7789;display:flex;gap:6px;flex-wrap:wrap}
    .tag{background:#f1f5f9;border-radius:5px;padding:1px 6px}
    .tag.warn{background:#fef3c7;color:#92400e}
    .tag.bad{background:#fee2e2;color:#991b1b}
    .tag.ok{background:#eaf7ee;color:#15803d}
    .err{background:#fdeeee;border:1px solid #f3cfcf;color:#991b1b;border-radius:8px;
      padding:7px 9px;font-size:12px}
    details{font-size:12px;color:#6b7789}
    details summary{cursor:pointer;padding:4px 0}
    details input{margin-top:6px}
    .hint{font-size:11px;color:#94a3b8;line-height:1.5}
    .today{display:none;background:#fff7ed;border:1px solid #fed7aa;border-radius:8px;
      padding:7px 9px;font-size:11.5px;color:#9a3412;line-height:1.45}
    .today b{display:block;margin-bottom:3px}
    .src-list{font-size:11.5px;color:#475569;border-top:1px dashed #e4e8ef;padding-top:7px}
    .src-list div{padding:3px 0}
    .guards{border-radius:9px;padding:8px 9px;font-size:11.5px;display:none}
    .guards.ok{display:block;background:#eaf7ee;border:1px solid #bce7c8;color:#15803d}
    .guards.warn{display:block;background:#fef6e7;border:1px solid #f6e2bd;color:#92400e}
    .guards.block{display:block;background:#fdeeee;border:1px solid #f3cfcf;color:#991b1b}
    .guards b{display:block;margin-bottom:3px}
    .guards div{padding:2px 0}
  </style>
  <button class="fab" title="AI 副驾">AI</button>
  <div class="panel">
    <div class="hd">BPO 副驾<span class="src"></span></div>
    <div class="bd">
      <select class="project"></select>
      <div class="today"></div>
      <textarea class="query" placeholder="客户消息（自动抓取，可手动修改）"></textarea>
      <div class="row">
        <button class="b gen">生成建议</button>
        <button class="b g grab">重新抓取</button>
        <button class="b g check">发送前检查</button>
        <button class="b g formcheck">检查表单</button>
        <button class="b g sat">邀评建议</button>
        <button class="b g ocr">识别截图</button>
      </div>
      <div class="out" style="display:none"></div>
      <div class="meta" style="display:none"></div>
      <div class="src-list" style="display:none"></div>
      <div class="guards"></div>
      <div class="row actions" style="display:none">
        <button class="b g copy">复制</button>
        <button class="b fill">填入回复框</button>
      </div>
      <details>
        <summary>设置</summary>
        <input class="api" placeholder="服务地址 http://127.0.0.1:8765">
        <input class="csel" placeholder="消息容器选择器（留空自动识别）">
        <input class="isel" placeholder="回复输入框选择器（留空自动识别）">
        <input class="pidsel" placeholder="玩家ID元素选择器">
        <input class="bidsel" placeholder="后台查询ID元素选择器">
        <input class="sumsel" placeholder="服务小记选择器">
        <input class="catsel" placeholder="咨询分类选择器">
        <input class="imgsel" placeholder="客户图片选择器">
        <input class="sendsel" placeholder="发送按钮选择器（建议配置，用于拦截人工发送）">
        <input class="formurl" placeholder="指定客服对接表URL包含的片段">
        <div class="hint">如果抓不到消息或填不进去，用浏览器开发者工具定位元素后把选择器填到这里。</div>
      </details>
    </div>
  </div>`;

  const $ = (s) => root.querySelector(s);
  const panel = $(".panel");

  $(".api").value = store.get("api");
  $(".csel").value = store.get("containerSel");
  $(".isel").value = store.get("inputSel");
  $(".pidsel").value = store.get("playerIdSel");
  $(".bidsel").value = store.get("backendIdSel");
  $(".sumsel").value = store.get("summarySel");
  $(".catsel").value = store.get("categorySel");
  $(".imgsel").value = store.get("imageSel");
  $(".sendsel").value = store.get("sendSel");
  $(".formurl").value = store.get("expectedForm");
  $(".api").onchange = (e) => store.set("api", e.target.value.trim());
  $(".csel").onchange = (e) => store.set("containerSel", e.target.value.trim());
  $(".isel").onchange = (e) => store.set("inputSel", e.target.value.trim());
  $(".pidsel").onchange = (e) => store.set("playerIdSel", e.target.value.trim());
  $(".bidsel").onchange = (e) => store.set("backendIdSel", e.target.value.trim());
  $(".sumsel").onchange = (e) => store.set("summarySel", e.target.value.trim());
  $(".catsel").onchange = (e) => store.set("categorySel", e.target.value.trim());
  $(".imgsel").onchange = (e) => store.set("imageSel", e.target.value.trim());
  $(".sendsel").onchange = (e) => store.set("sendSel", e.target.value.trim());
  $(".formurl").onchange = (e) => store.set("expectedForm", e.target.value.trim());

  let projectsLoaded = false;
  async function loadProjects() {
    if (projectsLoaded) return;
    try {
      await ensureService();
      const r = await new Promise((resolve, reject) => {
        GM_xmlhttpRequest({
          method: "GET",
          url: activeApi + "/api/projects",
          timeout: 8000,
          onload: (x) => resolve(JSON.parse(x.responseText)),
          onerror: () => reject(new Error("offline")),
        });
      });
      const sel = $(".project");
      sel.innerHTML = `<option value="">自动识别</option>` +
        Object.entries(r).map(([id, p]) => `<option value="${id}">${p.name}</option>`).join("");
      projectsLoaded = true;
    } catch (e) {
      $(".src").textContent = "服务未连接";
    }
  }

  let rulesLoaded = false;
  async function loadTodayRules() {
    if (rulesLoaded) return;
    try {
      await ensureService();
      const r = await new Promise((resolve, reject) => {
        GM_xmlhttpRequest({
          method: "GET",
          url: activeApi + "/api/guard/rules",
          timeout: 8000,
          onload: (x) => resolve(JSON.parse(x.responseText)),
          onerror: () => reject(new Error("offline")),
        });
      });
      const findings = (r.findings?.findings || []).slice(-3).reverse();
      if (findings.length) {
        const box = $(".today");
        box.style.display = "block";
        box.replaceChildren();
        const title = document.createElement("b");
        title.textContent = "今日质检提醒";
        box.appendChild(title);
        for (const item of findings) {
          const line = document.createElement("div");
          line.textContent = `${item.category}：${item.finding}`;
          box.appendChild(line);
        }
      }
      rulesLoaded = true;
    } catch (e) {
      // Keep the copilot usable when rules are unavailable.
    }
  }

  function show(html, meta) {
    $(".out").style.display = "block";
    $(".out").innerHTML = html;
    $(".meta").style.display = "flex";
    $(".meta").innerHTML = meta;
    $(".actions").style.display = "flex";
  }

  function showSources(sources) {
    const box = $(".src-list");
    box.replaceChildren();
    if (!sources || !sources.length) {
      box.style.display = "none";
      return;
    }
    box.style.display = "block";
    for (const source of sources) {
      const line = document.createElement("div");
      line.textContent = `内部资料：${source.title || source.id}（${source.status || "draft"}，需人工核对）`;
      box.appendChild(line);
    }
  }

  async function generate() {
    const text = $(".query").value.trim();
    if (!text) { $(".src").textContent = "先抓取或输入客户消息"; return; }
    $(".src").textContent = "生成中…";
    try {
      const r = await api("/api/reply", { project: $(".project").value || null, text });
      const tags = [
        `<span class="tag">${r.intent}</span>`,
        `<span class="tag ${r.decision === "escalate" ? "bad" : "ok"}">${r.decision}</span>`,
        `<span class="tag">${r.source}</span>`,
        r.low_grounding ? `<span class="tag warn">引用不足</span>` : "",
        r.citations && r.citations.length ? `<span class="tag">引用 ${r.citations.length}</span>` : "",
        r.source_citations && r.source_citations.length
          ? `<span class="tag warn">内部资料 ${r.source_citations.length}</span>` : "",
      ].join("");
      show(r.reply, tags);
      $(".out").textContent = r.reply || "";
      showSources(r.source_citations);
      await guardCheck(r.reply || "", "send", {
        project: r.project || currentProject(),
        confidence: r.confidence,
        intent: r.intent,
      });
      $(".out").dataset.text = r.reply;
      $(".src").textContent = r.project_name || "";
    } catch (e) {
      $(".out").style.display = "block";
      $(".out").innerHTML = `<span style="color:#991b1b">${e.message}</span>`;
      $(".src").textContent = "失败";
    }
  }

  $(".gen").onclick = generate;
  $(".check").onclick = async () => {
    try {
      const checked = await guardCheck(
        readInput() || $(".out").dataset.text || "",
        "send",
      );
      $(".src").textContent = checked.blocked ? "检查未通过" : "发送前检查完成";
    } catch (e) {
      $(".src").textContent = "检查失败：" + e.message;
    }
  };
  $(".ocr").onclick = recognizeImage;
  $(".formcheck").onclick = async () => {
    try {
      const checked = await guardCheck("", "submit_form");
      $(".src").textContent = checked.blocked ? "表单检查未通过" : "表单检查通过";
    } catch (e) {
      $(".src").textContent = "表单检查失败：" + e.message;
    }
  };
  $(".sat").onclick = async () => {
    try {
      const checked = await guardCheck("", "send", { ask_satisfaction: true, resolved: false });
      $(".src").textContent = checked.blocked ? "暂不建议邀评" : "已给出邀评建议";
    } catch (e) {
      $(".src").textContent = "邀评检查失败：" + e.message;
    }
  };
  $(".grab").onclick = () => {
    const t = grabText();
    $(".query").value = t;
    $(".src").textContent = t ? "已抓取" : "未抓到消息，请手动输入或配置选择器";
  };
  $(".copy").onclick = async () => {
    const t = $(".out").dataset.text || "";
    try { await navigator.clipboard.writeText(t); $(".src").textContent = "已复制"; }
    catch (e) { $(".src").textContent = "复制失败，请手动选择"; }
  };
  $(".fill").onclick = async () => {
    const t = $(".out").dataset.text || "";
    try {
      const checked = await guardCheck(t, "send");
      if (checked.blocked) {
        $(".src").textContent = "检查未通过，已阻止填入";
        return;
      }
      $(".src").textContent = fillInput(t) ? "已填入回复框" : "没找到输入框，请配置选择器";
    } catch (e) {
      $(".src").textContent = "检查失败，未填入：" + e.message;
    }
  };

  // Safety net for manually authored replies: capture the configured send
  // button before the host workplace handles the click.
  document.addEventListener("click", async (event) => {
    const selector = store.get("sendSel");
    if (!selector) return;
    const button = event.target instanceof Element ? event.target.closest(selector) : null;
    if (!button || allowNextSend) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    panel.classList.add("open");
    const draft = readInput() || $(".out").dataset.text || "";
    try {
      const checked = await guardCheck(draft, "send");
      if (checked.blocked) {
        $(".src").textContent = "已拦截发送：请先处理红色问题";
        return;
      }
      allowNextSend = true;
      button.click();
      setTimeout(() => { allowNextSend = false; }, 800);
      $(".src").textContent = "发送前检查通过，已放行";
    } catch (e) {
      $(".src").textContent = "发送检查失败，已阻止：" + e.message;
    }
  }, true);

  // 打开面板时自动抓取
  $(".fab").onclick = () => {
    panel.classList.toggle("open");
    if (panel.classList.contains("open")) {
      loadProjects();
      loadTodayRules();
      if (!$(".query").value) $(".query").value = grabText();
    }
  };
})();
