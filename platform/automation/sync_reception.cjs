const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");

const CHROME =
  process.env.BPO_CHROME_EXE ||
  "C:/Program Files/Google/Chrome/Application/chrome.exe";
const TZ_OFFSET_MS = 8 * 60 * 60 * 1000;
const TARGET_PROJECTS = ["超能下蛋鸭", "疯狂下蛋鸭", "一路狂飙"];

function parseArgs(argv) {
  const result = {};
  for (let index = 0; index < argv.length; index += 1) {
    const value = argv[index];
    if (value.startsWith("--")) {
      result[value.slice(2)] = argv[index + 1] || "";
      index += 1;
    }
  }
  return result;
}

function localDate(now = new Date()) {
  return new Date(now.getTime() + TZ_OFFSET_MS).toISOString().slice(0, 10);
}

function dayBounds(dateText) {
  const [year, month, day] = dateText.split("-").map(Number);
  const start = Date.UTC(year, month - 1, day, 0, 0, 0, 0) - TZ_OFFSET_MS;
  return { start, end: start + 24 * 60 * 60 * 1000 - 1 };
}

function isoLocal(value) {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "";
  return new Date(parsed.getTime() + TZ_OFFSET_MS)
    .toISOString()
    .slice(0, 19)
    .replace("T", " ");
}

function qiyuTime(ms) {
  const parsed = new Date(Number(ms));
  if (Number.isNaN(parsed.getTime())) return "";
  return new Date(parsed.getTime() + TZ_OFFSET_MS)
    .toISOString()
    .slice(5, 16)
    .replace("T", " ");
}

function hms(seconds) {
  const total = Number(seconds);
  if (!Number.isFinite(total) || total < 0) return "";
  const rounded = Math.round(total);
  const hours = Math.floor(rounded / 3600);
  const minutes = Math.floor((rounded % 3600) / 60);
  const secs = rounded % 60;
  return `${hours}:${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

function seconds(value) {
  const number = Number(value);
  return Number.isFinite(number) && number > 0 ? Math.round(number * 10) / 10 : null;
}

function atomicWrite(filename, content) {
  const temporary = `${filename}.tmp-${process.pid}`;
  fs.writeFileSync(temporary, content, "utf8");
  fs.renameSync(temporary, filename);
}

function csvCell(value) {
  const text = value === null || value === undefined ? "" : String(value);
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

function csv(rows, columns) {
  const lines = [
    columns.map(csvCell).join(","),
    ...rows.map((row) => columns.map((column) => csvCell(row[column])).join(",")),
  ];
  return `\uFEFF${lines.join("\r\n")}\r\n`;
}

async function launchProfile(profileDir) {
  fs.mkdirSync(profileDir, { recursive: true });
  return chromium.launchPersistentContext(profileDir, {
    executablePath: CHROME,
    headless: true,
    viewport: { width: 1600, height: 1000 },
    args: ["--no-first-run", "--disable-background-networking"],
  });
}

async function loginQiyu(page) {
  const username = process.env.BPO_QIYU_USER || "";
  const password = process.env.BPO_QIYU_PASS || "";
  await page.goto("https://bokecs.qiyukf.com/login", {
    waitUntil: "domcontentloaded",
    timeout: 45000,
  });
  await page.waitForTimeout(1500);
  if (await page.locator("input[name=username]").count()) {
    if (!username || !password) throw new Error("七鱼登录已失效且未配置自动登录凭据");
    await page.fill("input[name=username]", username);
    await page.fill("input[name=password]", password);
    await page.waitForTimeout(400);
    const submit = page.locator("button:has-text('登录'), button[type=submit]").first();
    if (!(await submit.isEnabled().catch(() => false))) {
      throw new Error("七鱼登录需要人工完成滑块验证（点击完成验证）");
    }
    await submit.click();
    await page.waitForTimeout(6000);
  }
  if (await page.locator("input[name=password]").count()) {
    throw new Error("七鱼自动登录未成功，请检查账号或验证码");
  }
}

async function captureQiyu(dateText, profileRoot) {
  const context = await launchProfile(path.join(profileRoot, "qiyu"));
  try {
    const page = context.pages()[0] || (await context.newPage());
    let token = "";
    page.on("request", (request) => {
      if (!request.url().includes("/chat/api/session/history")) return;
      const match = request.url().match(/token=([^&]+)/);
      if (match) token = decodeURIComponent(match[1]);
    });
    await loginQiyu(page);
    await page.locator("text=会话记录").first().click({ timeout: 15000 }).catch(() => {});
    await page.waitForTimeout(6500);
    if (!token) {
      throw new Error("七鱼未捕获到会话记录访问令牌");
    }
    const { start, end } = dayBounds(dateText);
    const result = await page.evaluate(
      async ({ accessToken, startTime, endTime }) => {
        const items = [];
        let total = null;
        const limit = 100;
        for (let offset = 0; offset < 20000; offset += limit) {
          const response = await fetch(
            `/chat/api/session/history?token=${encodeURIComponent(accessToken)}`,
            {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                offset,
                limit,
                startTime,
                endTime,
                order: "desc",
                sortBy: "et",
                hasRobot: 0,
                launcher: [1, 3],
              }),
            }
          );
          if (!response.ok) {
            throw new Error(`七鱼会话接口返回 HTTP ${response.status}`);
          }
          const payload = await response.json();
          const list = Array.isArray(payload.result) ? payload.result : [];
          if (total === null) total = Number(payload.total || 0);
          items.push(...list);
          if (!list.length || items.length >= total) break;
        }
        return { total, items };
      },
      { accessToken: token, startTime: start, endTime: end }
    );
    const rows = result.items
      .map((item) => {
        const agent = item.kefu || {};
        return {
          sid: String(item.id || ""),
          entry_time: qiyuTime(item.startTime),
          agent: String(agent.realname || agent.nickname || agent.username || ""),
          start: qiyuTime(item.startTime),
          valid: item.isValid === 1 ? "有效会话" : "无效会话",
          effective: item.isValid === 1,
          category: String((item.category || {}).path || ""),
          satisfaction: String(item.satisfactionName || ""),
          turns: Number(item.roundNumber || 0),
          agent_msgs: Number(item.staffMessageCount || 0),
          visitor_msgs: Number(item.userMessageCount || 0),
          beginer: Number(item.beginer || 0),
          related_session_type: Number(item.relatedSessionType || 0),
          customer_initiated:
            Number(item.beginer || 0) === 1 &&
            Number(item.relatedSessionType || 0) === 0,
          first_response_sec: seconds(
            typeof item.firstRespDuration === "number"
              ? item.firstRespDuration / 1000
              : null
          ),
          avg_response_sec: seconds(
            typeof item.avgRespDuration === "number"
              ? item.avgRespDuration / 1000
              : null
          ),
        };
      })
      .filter((row) => row.sid);
    return {
      platform: "qiyu",
      rows,
      total: Number(result.total || rows.length),
      filename: `qiyu_${dateText.replace(/-/g, "")}_all.json`,
    };
  } finally {
    await context.close().catch(() => {});
  }
}

function selectFieldOptions(fields, name) {
  const field = (fields.custom_fields || []).find((item) => item.name === name);
  return (field && field.select_options) || [];
}

function resolveCategory(parts, options) {
  const output = [];
  let nodes = options || [];
  for (const part of parts) {
    const hit = (nodes || []).find(
      (node) => String(node.value) === String(part)
    );
    if (!hit) break;
    output.push(String(hit.title || "").trim());
    nodes = hit.subs || [];
  }
  return output;
}

const PLUGIN_MAP = {
  "1659744": "一路狂飙（APP）",
  "1659724": "超能下蛋鸭",
  "1660034": "超能下蛋鸭小程序支付宝（渠道）",
};

async function loginUdesk(page) {
  const username = process.env.BPO_UD_USER || "";
  const password = process.env.BPO_UD_PASS || "";
  await page.goto("https://boke.udesk.cn/users/sign_in", {
    waitUntil: "domcontentloaded",
    timeout: 45000,
  });
  await page.waitForTimeout(1500);
  if (await page.locator("#user_email, input[name=email]").count()) {
    if (!username || !password) throw new Error("UD登录已失效且未配置自动登录凭据");
    await page.fill("#user_email, input[name=email]", username);
    await page.fill("#user_password, input[name=password]", password);
    await page.locator("input[type=submit], button[type=submit]").first().click();
    await page.waitForTimeout(6500);
  }
  if (page.url().includes("/users/sign_in")) {
    throw new Error("UD自动登录未成功，请检查账号或验证码");
  }
}

async function captureUdesk(dateText, profileRoot) {
  const context = await launchProfile(path.join(profileRoot, "udesk"));
  try {
    const page = context.pages()[0] || (await context.newPage());
    let capturedUrl = "";
    page.on("request", (request) => {
      if (!capturedUrl && request.url().includes("/cs/im/agent/im_sessions?")) {
        capturedUrl = request.url();
      }
    });
    await loginUdesk(page);
    await page.goto("https://boke.udesk.cn/entry/analysis/im/record/index", {
      waitUntil: "domcontentloaded",
      timeout: 45000,
    });
    for (let index = 0; index < 20 && !capturedUrl; index += 1) {
      await page.waitForTimeout(1000);
    }
    if (!capturedUrl) throw new Error("UD未捕获到会话记录接口");

    const udeskPayload = await page.evaluate(
      async ({ baseUrl, date }) => {
        const fieldsResponse = await fetch("/cs/ts/api/init_data/custom_fields", {
          headers: { Accept: "application/json" },
        });
        if (!fieldsResponse.ok) {
          throw new Error(`UD字段接口返回 HTTP ${fieldsResponse.status}`);
        }
        const fields = await fieldsResponse.json();
        const items = [];
        let total = null;
        for (let pageNumber = 1; pageNumber <= 200; pageNumber += 1) {
          const url = new URL(baseUrl, location.origin);
          url.searchParams.set("all_conditions[0][field_desc]", "时间范围");
          url.searchParams.set("all_conditions[0][field_name]", "created_at");
          url.searchParams.set("all_conditions[0][operation]", "range");
          url.searchParams.set(
            "all_conditions[0][value]",
            `${date} 00:00:00,${date} 23:59:59`
          );
          url.searchParams.set("page", String(pageNumber));
          url.searchParams.set("page_size", "100");
          const response = await fetch(url.toString(), {
            headers: { Accept: "application/json" },
          });
          if (!response.ok) {
            throw new Error(`UD会话接口返回 HTTP ${response.status}`);
          }
          const payload = await response.json();
          const list = Array.isArray(payload.items) ? payload.items : [];
          if (total === null) {
            total = Number((payload.meta || {}).total_records || 0);
          }
          items.push(...list);
          if (!list.length || items.length >= total) break;
        }
        return { fields, result: { total, items } };
      },
      { baseUrl: capturedUrl, date: dateText }
    );
    const fields = udeskPayload.fields;
    const result = udeskPayload.result;
    const options = selectFieldOptions(fields, "SelectField_139144");
    const rows = result.items
      .map((item) => {
        const agent = item.agent || {};
        const note = (item.note || {}).custom_fields || {};
        const rawCategory = String(note.SelectField_139144 || "");
        const parts = rawCategory.split(",").filter(Boolean);
        const category = parts.length ? resolveCategory(parts, options) : [];
        const pluginId = String(item.im_web_plugin_id || "");
        const code = String(item.session_code || "");
        const sid = code ? `#${code}` : String(item.im_session_id || item.id || "");
        return {
          对话ID: sid,
          对话开始时间: isoLocal(item.created_at),
          客服: String(agent.nick_name || agent.name || ""),
          来源插件:
            PLUGIN_MAP[pluginId] ||
            (pluginId ? `插件${pluginId}` : ""),
          业务收集分类: category.join("/"),
          "平均响应时长(秒)":
            item.avg_resp_seconds === null ||
            item.avg_resp_seconds === undefined
              ? ""
              : item.avg_resp_seconds,
          "首次响应时间(时分秒)": hms(item.resp_seconds),
          "持续时间(时分秒)": hms(item.sustain_seconds),
          客服消息数: item.agent_msg_num ?? "",
          对话客户消息数: item.customer_msg_num ?? "",
          客户情绪:
            { negative: "抱怨", positive: "满意" }[
              String(item.customer_sub_sentiment_type || "")
            ] || "中性",
        };
      })
      .filter((row) => row["对话ID"]);
    return {
      platform: "udesk",
      rows,
      total: Number(result.total || rows.length),
      filename: `udesk_${dateText.replace(/-/g, "")}_all.csv`,
    };
  } finally {
    await context.close().catch(() => {});
  }
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const date = args.date || localDate();
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) throw new Error("日期格式必须为 YYYY-MM-DD");
  const outDir = path.resolve(args["out-dir"] || "");
  const profileRoot = path.resolve(args["profile-root"] || "");
  if (!args["out-dir"] || !args["profile-root"]) {
    throw new Error("缺少 --out-dir 或 --profile-root");
  }
  fs.mkdirSync(outDir, { recursive: true });
  fs.mkdirSync(profileRoot, { recursive: true });

  const selected = new Set(
    String(args.platforms || "qiyu,udesk")
      .split(",")
      .map((value) => value.trim())
      .filter(Boolean)
  );
  const jobs = [];
  if (selected.has("qiyu")) {
    jobs.push({ platform: "qiyu", promise: captureQiyu(date, profileRoot) });
  }
  if (selected.has("udesk")) {
    jobs.push({ platform: "udesk", promise: captureUdesk(date, profileRoot) });
  }
  if (!jobs.length) throw new Error("未选择需要抓取的平台");
  const settled = await Promise.allSettled(jobs.map((job) => job.promise));
  const captured = [];
  const errors = {};
  settled.forEach((outcome, index) => {
    const platform = jobs[index].platform;
    if (outcome.status === "fulfilled") {
      captured.push(outcome.value);
    } else {
      errors[platform] = String(
        (outcome.reason && outcome.reason.message) || outcome.reason
      );
    }
  });
  if (!captured.length) {
    throw new Error(
      Object.entries(errors)
        .map(([platform, message]) => `${platform}: ${message}`)
        .join("；")
    );
  }
  const qiyu = captured.find((item) => item.platform === "qiyu");
  const udesk = captured.find((item) => item.platform === "udesk");
  if (qiyu) {
    atomicWrite(
      path.join(outDir, qiyu.filename),
      JSON.stringify(qiyu.rows, null, 2)
    );
  }
  const udeskColumns = [
    "对话ID",
    "对话开始时间",
    "客服",
    "来源插件",
    "业务收集分类",
    "平均响应时长(秒)",
    "首次响应时间(时分秒)",
    "持续时间(时分秒)",
    "客服消息数",
    "对话客户消息数",
    "客户情绪",
  ];
  if (udesk) {
    atomicWrite(path.join(outDir, udesk.filename), csv(udesk.rows, udeskColumns));
  }
  const manifest = {
    ok: true,
    partial: Object.keys(errors).length > 0,
    date,
    captured_at: new Date().toISOString(),
    errors,
    qiyu: qiyu
      ? { filename: qiyu.filename, total: qiyu.total, rows: qiyu.rows.length }
      : null,
    udesk: udesk
      ? {
          filename: udesk.filename,
          total: udesk.total,
          rows: udesk.rows.length,
        }
      : null,
  };
  atomicWrite(path.join(outDir, "manifest.json"), JSON.stringify(manifest, null, 2));
  process.stdout.write(`${JSON.stringify(manifest)}\n`);
}

main().catch((error) => {
  process.stderr.write(
    `${JSON.stringify({ ok: false, error: String((error && error.message) || error) })}\n`
  );
  process.exitCode = 1;
});
