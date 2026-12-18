// The demo uses only the local engine. The production content script is restricted to supported sites.
(() => {
  const engine = new QAEngine.QAEngine(QA_CONFIG);
  const editor = document.getElementById("reply");
  const slot = document.getElementById("assistantSlot") || document.createElement("div");
  const floating = !slot.isConnected;
  const state = { platform: "qiyu", game: "auto", previousMessages: [], previousReplies: [], manualState: {} };
  const list = document.createElement("div");
  list.className = "demo-findings";
  list.setAttribute("aria-live", "polite");
  const toggle = document.createElement("button");
  if (floating) {
    slot.className = "floating-results";
    toggle.onclick = () => {
      list.hidden = !list.hidden;
      toggle.setAttribute("aria-expanded", String(!list.hidden));
    };
    list.hidden = true;
    toggle.setAttribute("aria-expanded", "false");
    slot.append(toggle);
    document.body.append(slot);
  }
  slot.append(list);
  function analyze() {
    const text = editor.value;
    const result = engine.analyze({ ...state, text });
    list.replaceChildren();
    toggle.textContent = "实时质检 · " + result.issues.length + " 项提醒";
    if (!result.issues.length) list.textContent = text ? "未命中本地规则" : "等待输入回复";
    for (const issue of result.issues) {
      const item = document.createElement("article");
      item.dataset.level = issue.level;
      const title = document.createElement("strong");
      title.textContent = issue.level + " 类 · " + issue.name;
      const message = document.createElement("p");
      message.textContent = issue.message;
      item.append(title, message);
      const source = issue.evidence;
      if (source && issue.replacement && text.indexOf(source) >= 0 && text.indexOf(source) === text.lastIndexOf(source)) {
        const replace = document.createElement("button");
        replace.textContent = "替换为「" + issue.replacement + "」";
        replace.onclick = () => {
          if (editor.value !== text) return analyze();
          editor.value = text.replace(source, () => issue.replacement);
          analyze();
        };
        item.append(replace);
      }
      list.append(item);
    }
    window.dispatchEvent(new CustomEvent("qa-assistant:result", { detail: result }));
    return result;
  }
  editor.addEventListener("input", analyze);
  window.QA_ASSISTANT = {
    analyze,
    setSite(site) { state.platform = site.platform; state.game = site.game; analyze(); },
    setMessages(messages) { state.previousMessages = messages; analyze(); },
    setPreviousReplies(replies) { state.previousReplies = [...replies]; },
    setReported(value) { state.manualState.reportCompleted = value; },
    setEditorText(text) { editor.value = text; analyze(); },
    markSent(text) { state.previousReplies.push(text); },
    resetSession() { state.previousReplies = []; state.previousMessages = []; state.manualState = {}; },
  };
})();
