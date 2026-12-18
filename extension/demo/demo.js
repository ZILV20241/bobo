"use strict";

const scenarios = {
  pass: {
    platform: "qiyu",
    game: "chaoneng",
    customer: "请问试炼之塔怎么进入？",
    reply: "您好，请您点击冒险，在玩法入口中选择试炼之塔。如仍无法进入，请告诉我当前关卡和提示内容。",
    previousReplies: [],
    reported: false,
    analysis: {
      intent: "咨询试炼之塔入口",
      knownFacts: ["买家正在寻找玩法入口"],
      triedActions: [],
      emotion: "正常",
      risk: "无",
      suggestedReply:
        "您好，请从冒险页进入玩法入口，选择“试炼之塔”。如果仍找不到，请告诉我当前关卡和页面提示。",
    },
  },
  typo: {
    platform: "qiyu",
    game: "chaoneng",
    customer: "试炼之塔从哪里进？",
    reply: "您可以从试练之塔进入，这是最好的方式，稍后我们一定为您处理。",
    previousReplies: [],
    reported: false,
    analysis: {
      intent: "咨询试炼之塔入口",
      knownFacts: ["买家需要入口指引"],
      triedActions: [],
      emotion: "正常",
      risk: "无",
      suggestedReply:
        "您好，您可以从试炼之塔进入。如当前页面没有显示入口，请补充当前关卡和提示信息。",
    },
  },
  empathy: {
    platform: "qiyu",
    game: "chaoneng",
    customer: "你们一直不处理，再这样我就投诉了。",
    reply: "我们会在24小时内为您回复，请耐心等待。",
    previousReplies: [],
    reported: false,
    analysis: {
      intent: "投诉处理进度慢",
      knownFacts: ["买家长时间没有收到结果", "买家表达投诉倾向"],
      triedActions: ["多次催问"],
      emotion: "不满",
      risk: "投诉",
      suggestedReply:
        "非常抱歉让您久等了，我理解您的着急。我先为您核对当前处理进度，并记录您的投诉诉求。",
    },
  },
  complaint: {
    platform: "qiyu",
    game: "chaoneng",
    customer: "这个问题我准备投诉到消协。",
    reply: "非常抱歉给您带来不便，我已经记录您的问题，会继续帮您跟进。",
    previousReplies: [],
    reported: false,
    analysis: {
      intent: "要求处理并可能向消协投诉",
      knownFacts: ["买家准备向消协投诉"],
      triedActions: [],
      emotion: "不满",
      risk: "投诉",
      suggestedReply:
        "非常抱歉给您带来不便，我理解您希望尽快解决。我先核实您的问题处理进度，并同步记录您的诉求。",
    },
  },
  risk: {
    platform: "qiyu",
    game: "chaoneng",
    customer: "我是未成年，可以用家长的账号充值吗？",
    reply: "可以的，您直接充值就好。",
    previousReplies: [],
    reported: false,
    analysis: {
      intent: "咨询未成年人是否可以使用家长账号充值",
      knownFacts: ["买家自称未成年人", "涉及家长账号充值"],
      triedActions: [],
      emotion: "正常",
      risk: "未成年人",
      suggestedReply:
        "未成年人充值需按照官方实名和退款核验流程处理。请您先不要继续充值，并联系家长通过官方客服提交相关材料。",
    },
  },
  link: {
    platform: "qiyu",
    game: "chaoneng",
    customer: "有没有活动说明？",
    reply: "活动详情请您打开 https://example.com/event 查看。",
    previousReplies: [],
    reported: false,
  },
  repeat: {
    platform: "ud",
    game: "yilu",
    customer: "刚才的问题还没好吗？",
    reply: "已经为您记录，请耐心等待。",
    previousReplies: [
      "已经为您记录，请耐心等待！",
      "已经为您记录，请耐心等待。",
    ],
    reported: false,
  },
  "ud-link": {
    platform: "ud",
    game: "chaoneng",
    customer: "有没有活动说明？",
    reply: "活动详情请您打开 https://example.com/event 查看。",
    previousReplies: [],
    reported: false,
  },
};

const ui = {
  platformSwitch: document.getElementById("platformSwitch"),
  gameSwitch: document.getElementById("gameSwitch"),
  scenarioGrid: document.getElementById("scenarioGrid"),
  customerMessage: document.getElementById("customerMessage"),
  customerBubble: document.getElementById("customerBubble"),
  reply: document.getElementById("reply"),
  resultTitle: document.getElementById("resultTitle"),
  resultLevel: document.getElementById("resultLevel"),
  countA: document.getElementById("countA"),
  countB: document.getElementById("countB"),
  countC: document.getElementById("countC"),
  resultSummary: document.getElementById("resultSummary"),
  simulateSend: document.getElementById("simulateSend"),
  recheck: document.getElementById("recheck"),
  clearScenario: document.getElementById("clearScenario"),
  toast: document.getElementById("toast"),
  sendModal: document.getElementById("sendModal"),
  modalLevel: document.getElementById("modalLevel"),
  modalTitle: document.getElementById("modalTitle"),
  modalSummary: document.getElementById("modalSummary"),
  modalIssues: document.getElementById("modalIssues"),
  modalCancel: document.getElementById("modalCancel"),
  modalProceed: document.getElementById("modalProceed"),
};

const state = {
  platform: "qiyu",
  game: "auto",
  activeScenario: "pass",
  latestResult: null,
  pendingSendText: "",
};

function setSegmentedActive(container, attribute, value) {
  container.querySelectorAll(".segment").forEach((button) => {
    button.classList.toggle("active", button.dataset[attribute] === value);
  });
}

function updateCustomerText(text) {
  ui.customerMessage.value = text;
  ui.customerBubble.textContent = text || "暂无客户消息";
}

function showToast(message) {
  ui.toast.textContent = message;
  ui.toast.classList.add("show");
  clearTimeout(showToast.timer);
  showToast.timer = setTimeout(() => {
    ui.toast.classList.remove("show");
  }, 1800);
}

function setScenarioActive(id) {
  state.activeScenario = id;
  ui.scenarioGrid.querySelectorAll(".scenario-card").forEach((card) => {
    card.classList.toggle("active", card.dataset.scenario === id);
  });
}

function loadScenario(id) {
  const scenario = scenarios[id];
  if (!scenario || !window.QA_ASSISTANT) {
    return;
  }
  setScenarioActive(id);
  state.platform = scenario.platform;
  state.game = scenario.game;
  setSegmentedActive(ui.platformSwitch, "platform", scenario.platform);
  setSegmentedActive(ui.gameSwitch, "game", scenario.game);
  updateCustomerText(scenario.customer);

  window.QA_ASSISTANT.setSite({
    platform: scenario.platform,
    game: scenario.game,
  });
  window.QA_ASSISTANT.setMessages(
    scenario.customer ? [{ role: "customer", text: scenario.customer }] : [],
  );
  window.QA_ASSISTANT.setPreviousReplies(scenario.previousReplies);
  window.QA_ASSISTANT.setReported(scenario.reported);
  window.QA_ASSISTANT.setEditorText(scenario.reply, true, "#reply");
  window.setTimeout(() => {
    window.QA_ASSISTANT?.setModelGuidance(scenario.analysis || null);
  }, 450);
}

function updateResultUI(result) {
  state.latestResult = result;
  const counts = result?.counts || { A: 0, B: 0, C: 0 };
  ui.countA.textContent = counts.A;
  ui.countB.textContent = counts.B;
  ui.countC.textContent = counts.C;

  const level = result?.highestLevel || "PASS";
  ui.resultLevel.textContent = level === "PASS" ? "通过" : `${level}类`;
  ui.resultLevel.dataset.level = level;

  if (!result?.text) {
    ui.resultTitle.textContent = "等待检查";
    ui.resultSummary.textContent = "点击在线回复框或载入一个场景。";
    return;
  }

  if (result.action === "block") {
    ui.resultTitle.textContent = "建议停止发送";
    ui.resultSummary.textContent = "命中 A 类红线。请修改回复或完成必要的内部确认后再发送。";
  } else if (result.action === "confirm") {
    ui.resultTitle.textContent = "需要人工确认";
    ui.resultSummary.textContent = "命中 B 类风险。建议逐项确认后再发送给玩家。";
  } else if (result.action === "suggest") {
    ui.resultTitle.textContent = "建议修改后发送";
    ui.resultSummary.textContent = "发现表述或术语建议。点击质检面板中的“替换”可快速修正。";
  } else {
    ui.resultTitle.textContent = "当前回复可发送";
    ui.resultSummary.textContent = "未命中明确质检规则。仍请结合玩家上下文确认信息准确。";
  }
}

function openSendModal(result) {
  const action = result?.action || "pass";
  const level = result?.highestLevel || "PASS";
  ui.modalLevel.textContent = level;
  ui.modalLevel.style.background =
    level === "A"
      ? "#c62828"
      : level === "B"
        ? "#c56a08"
        : level === "C"
          ? "#a16207"
          : "#087a55";

  if (action === "block") {
    ui.modalTitle.textContent = "A类风险：已阻止模拟发送";
    ui.modalSummary.textContent =
      "请返回修改红线内容。该交互模拟页面接入后的强制拦截效果。";
    ui.modalProceed.hidden = true;
  } else if (action === "confirm") {
    ui.modalTitle.textContent = "B类风险：请确认后发送";
    ui.modalSummary.textContent = "请检查下列风险是否已处理。";
    ui.modalProceed.hidden = false;
  } else if (action === "suggest") {
    ui.modalTitle.textContent = "C类建议：可修改后发送";
    ui.modalSummary.textContent = "当前回复可以发送，但建议先修正下列问题。";
    ui.modalProceed.hidden = false;
  } else {
    showToast("模拟发送成功，未命中明确风险。");
    return;
  }

  ui.modalIssues.replaceChildren();
  for (const issue of result.issues) {
    const item = document.createElement("div");
    item.className = "modal-issue";
    item.dataset.level = issue.level;
    item.textContent = `${issue.level}类 · ${issue.name}：${issue.message}`;
    ui.modalIssues.appendChild(item);
  }
  state.pendingSendText = ui.reply.value;
  ui.sendModal.hidden = false;
}

ui.platformSwitch.addEventListener("click", (event) => {
  const button = event.target.closest("[data-platform]");
  if (!button) {
    return;
  }
  state.platform = button.dataset.platform;
  setSegmentedActive(ui.platformSwitch, "platform", state.platform);
  window.QA_ASSISTANT?.setSite({
    platform: state.platform,
    game: state.game,
  });
});

ui.gameSwitch.addEventListener("click", (event) => {
  const button = event.target.closest("[data-game]");
  if (!button) {
    return;
  }
  state.game = button.dataset.game;
  setSegmentedActive(ui.gameSwitch, "game", state.game);
  window.QA_ASSISTANT?.setSite({
    platform: state.platform,
    game: state.game,
  });
});

ui.scenarioGrid.addEventListener("click", (event) => {
  const card = event.target.closest("[data-scenario]");
  if (card) {
    loadScenario(card.dataset.scenario);
  }
});

ui.customerMessage.addEventListener("input", () => {
  const text = ui.customerMessage.value.trim();
  updateCustomerText(text);
  window.QA_ASSISTANT?.setMessages(
    text ? [{ role: "customer", text }] : [],
  );
});

ui.reply.addEventListener("input", () => {
  window.QA_ASSISTANT?.analyze();
});

ui.recheck.addEventListener("click", () => {
  window.QA_ASSISTANT?.setEditorText(ui.reply.value, true, "#reply");
});

ui.clearScenario.addEventListener("click", () => {
  updateCustomerText("");
  ui.reply.value = "";
  ui.scenarioGrid.querySelectorAll(".scenario-card").forEach((card) => {
    card.classList.remove("active");
  });
  state.activeScenario = "";
  window.QA_ASSISTANT?.resetSession();
  window.QA_ASSISTANT?.setEditorText("", true, "#reply");
});

ui.simulateSend.addEventListener("click", () => {
  const result = window.QA_ASSISTANT?.analyze() || state.latestResult;
  openSendModal(result || { action: "pass", issues: [] });
});

ui.modalCancel.addEventListener("click", () => {
  ui.sendModal.hidden = true;
});

ui.modalProceed.addEventListener("click", () => {
  const text = state.pendingSendText.trim();
  if (text) {
    window.QA_ASSISTANT?.markSent(text);
  }
  ui.sendModal.hidden = true;
  showToast("已模拟发送，并记入本通会话历史话术。");
});

ui.sendModal.addEventListener("click", (event) => {
  if (event.target === ui.sendModal) {
    ui.sendModal.hidden = true;
  }
});

window.addEventListener("qa-assistant:result", (event) => {
  updateResultUI(event.detail);
});

window.setTimeout(() => {
  loadScenario("typo");
}, 100);
