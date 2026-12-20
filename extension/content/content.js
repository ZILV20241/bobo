(function initQAContent() {
  "use strict";

  if (!globalThis.QASitePolicy?.isSupportedUrl(location.href)) {
    return;
  }

  if (window.__QA_ASSISTANT_LOADED__) {
    return;
  }
  window.__QA_ASSISTANT_LOADED__ = true;

  const config = globalThis.QA_CONFIG;
  const engineApi = globalThis.QAEngine;
  if (!config || !engineApi?.QAEngine) {
    console.warn("QA assistant configuration or engine did not load.");
    return;
  }

  const engine = new engineApi.QAEngine(config);
  const HOST_ID = "qa-assistant-host";
  const SELECTOR_REVISION = 7;
  const SEMANTIC_DEBOUNCE_MS = 3000;
  const SEMANTIC_CACHE_TTL_MS = 5 * 60 * 1000;
  const SEMANTIC_CACHE_MAX = 80;
  const MAX_DOM_CONTEXT_MESSAGES = 80;
  const MAX_CONVERSATION_MESSAGES = 80;
  const MESSAGE_META_SELECTOR =
    '[class*="time"], [class*="date"], [class*="meta"], [class*="avatar"], [class*="nickname"], .msg-header, .msg-footer, .chater-name, .senderName, .nick-name, .u-msg-icon-portrait, [class*="portrait"]';
  const MESSAGE_NON_TEXT_SELECTOR =
    'script, style, noscript, template, video, audio, canvas, svg, iframe, object, embed, [hidden], [aria-hidden="true"], [role="slider"], [role="menu"], [class*="video-js"], [class*="video-player"], [class*="vjs-"], [class*="plyr"]';
  const state = {
    activeEditor: null,
    compositionActive: false,
    debounceTimer: null,
    previousMessages: Array.isArray(window.QA_DEMO_MESSAGES)
      ? window.QA_DEMO_MESSAGES
      : [],
    previousReplies: [],
    conversationMemory: new globalThis.QAContextMemory.ConversationMemory({
      maxMessages: MAX_CONVERSATION_MESSAGES,
    }),
    lastContextRoot: null,
    currentConversationIdentity: "",
    responseTracker: null,
    responseTrackers: new Map(),
    heartbeatTimer: null,
    lastInsertedSuggestion: null,
    manualState: {
      reportCompleted: false,
    },
    site: null,
    collapsed: true,
    lastResult: null,
    lastAutoAlertKey: "",
    embedded: false,
    modelConfig: null,
    semanticTimer: null,
    semanticToken: 0,
    draftReportTimer: null,
    lastDraftReportKey: "",
    lastDraftReportAt: 0,
    semanticCache: new Map(),
    semanticInFlight: new Map(),
    sentCheckChain: Promise.resolve(),
    contextTimer: null,
    contextObserver: null,
    observedContextRoot: null,
    contextSignature: "",
    customerImages: [],
    imageOcrCache: new Map(),
    imageOcrInFlight: new Map(),
    semanticStatus: "disabled",
    semanticStatusLabel: "未启用",
    pageProject: "",
    pageProfile: {},
    autoDetectedGame: null,
    qcStandardRevision: "",
    qcStandardStatus: "bundled",
  };

  const QC_STANDARD_REFRESH_MS = 20 * 1000;
  const DRAFT_REPORT_STABLE_MS = 4000;
  const DRAFT_REPORT_DEDUPE_MS = 10 * 60 * 1000;

  function applyQcStandardPayload(response) {
    if (!response?.ok || !response?.standard) {
      state.qcStandardStatus = state.qcStandardRevision ? "stale-cache" : "bundled-fallback";
      return false;
    }
    const changed = engine.setQcStandard(response.standard, {
      revision: response.revision || "",
      updatedAt: response.updated_at || response.standard.updated_at || "",
    });
    state.qcStandardRevision = String(response.revision || "");
    state.qcStandardStatus = response.stale ? "stale-cache" : "live";
    if (
      changed &&
      state.activeEditor &&
      readEditorText(state.activeEditor).trim()
    ) {
      clearTimeout(state.debounceTimer);
      state.debounceTimer = setTimeout(analyzeNow, 0);
    }
    return changed;
  }

  async function refreshQcStandard(force = false) {
    if (!globalThis.chrome?.runtime?.id) {
      return false;
    }
    try {
      const response = await chrome.runtime.sendMessage({
        type: "QA_QC_STANDARD_GET",
        force,
      });
      return applyQcStandardPayload(response);
    } catch {
      state.qcStandardStatus = "bundled-fallback";
      return false;
    }
  }

  function inferPlatform(hostname) {
    const platform = globalThis.QASitePolicy?.getPlatformForUrl(location.href);
    if (platform) {
      return platform;
    }
    if (/qiyu|qiyukf/i.test(hostname)) {
      return "qiyu";
    }
    if (/udesk|ud\./i.test(hostname)) {
      return "ud";
    }
    return document.body?.dataset?.platform || "ud";
  }

  function detectAgentIdentity() {
    const root = document.documentElement;
    let name =
      root.dataset.qaAgentName ||
      document.querySelector("[data-agent-name]")?.getAttribute("data-agent-name") ||
      "";
    let agentId = root.dataset.qaAgentId || "";

    if (!name) {
      const selectors =
        state.site?.platform === "qiyu"
          ? [
              ".avatar-nickname-wrapper [title]",
              "[class*='staff-name']",
              "[class*='agent-name']",
              "[class*='agent-nickname']",
            ]
          : [
              ".agent-info .name",
              ".agent-info .nick-name",
              ".user-info-box .user-text",
              ".agent-info",
            ];
      for (const selector of selectors) {
        const node = document.querySelector(selector);
        if (!node) {
          continue;
        }
        const candidate =
          node.getAttribute("title") ||
          node.getAttribute("aria-label") ||
          node.textContent ||
          "";
        const line = String(candidate)
          .split(/\r?\n/)
          .map((item) => item.trim())
          .find(
            (item) =>
              item &&
              item.length <= 40 &&
              !/^(在线|离线|忙碌|用餐|小休|工单|挂起)$/.test(item),
          );
        if (line) {
          name = line;
          break;
        }
      }
    }

    return {
      name: String(name || "").trim().slice(0, 80),
      id: String(agentId || "").trim().slice(0, 80),
    };
  }

  function collectPageProfile() {
    const profile = {};
    const matchers = [
      ["uid", /(?:^|[^a-z])(uid|userid|用户id|玩家id|角色id|游戏id)(?:$|[^a-z])/i],
      ["order_no", /订单号|订单编号|order.?no/i],
      ["server", /区服|服务器|server/i],
      ["role_name", /角色名|角色昵称|游戏昵称|role.?name/i],
      ["device", /机型|手机型号|设备型号|device/i],
      ["version", /系统版本|app版本|客户端版本|版本号/i],
      ["channel", /来源插件|渠道|客户端|终端/i],
      ["phone_masked", /手机号|联系电话|电话/i],
    ];
    const fields = [
      ...document.querySelectorAll("input, textarea, select"),
    ].filter((element) => {
      if (element === state.activeEditor || element.closest(`#${HOST_ID}`)) {
        return false;
      }
      const rect = element.getBoundingClientRect();
      return rect.width > 0 && rect.height > 0;
    });
    for (const element of fields) {
      let value =
        element instanceof HTMLSelectElement
          ? element.options[element.selectedIndex]?.textContent || ""
          : element.value || "";
      value = String(value).replace(/\s+/g, " ").trim();
      if (!value || value.length > 100 || /请输入|请选择|搜索|search/i.test(value)) {
        continue;
      }
      const labelNode =
        (element.id && document.querySelector(`label[for="${CSS.escape(element.id)}"]`)) ||
        element.closest("label");
      const parentText =
        element.parentElement?.parentElement?.innerText?.slice(0, 120) || "";
      const label = [
        element.getAttribute("aria-label"),
        element.getAttribute("placeholder"),
        element.getAttribute("name"),
        element.getAttribute("id"),
        labelNode?.innerText,
        parentText,
      ]
        .filter(Boolean)
        .join(" ");
      const matched = matchers.find(([, pattern]) => pattern.test(label));
      if (!matched) {
        continue;
      }
      const [key] = matched;
      if (profile[key]) {
        continue;
      }
      if (key === "phone_masked") {
        const digits = value.replace(/\D/g, "");
        profile[key] = digits.length >= 4 ? `尾号${digits.slice(-4)}` : "已读取";
      } else {
        profile[key] = value.slice(0, 80);
      }
    }
    return profile;
  }

  function resolveSelectedGame() {
    let selectedGame = state.site?.game || "auto";
    if (selectedGame === "auto" && state.autoDetectedGame) {
      selectedGame = state.autoDetectedGame;
    }
    if (selectedGame === "auto" && state.pageProject) {
      const projectGame = Object.entries(config.games).find(([, game]) =>
        state.pageProject.includes(game.label),
      );
      if (projectGame) {
        selectedGame = projectGame[0];
      }
    }
    return selectedGame;
  }

  function sentSemanticRequestKey(baseResult, customerMessages, imageEvidence, snapshot) {
    return JSON.stringify({
      conversationKey: snapshot.key,
      project: baseResult.game?.activeGameIds || [],
      draft: baseResult.text || "",
      customerMessages: customerMessages.map((message) => [
        message.role || "",
        message.text || "",
      ]),
      screenshotText: imageEvidence.screenshotText,
      customerImages: imageEvidence.customerImages.map((image) => [
        image.url_hash || "",
        image.ocr_text || "",
        image.player_ids || [],
        image.order_numbers || [],
        image.amounts || [],
      ]),
    });
  }

  async function requestSentSemantic(baseResult, history, snapshot) {
    if (!globalThis.chrome?.runtime?.id) {
      return null;
    }
    const useBpo = Boolean(globalThis.QA_DEPLOYMENT_CONFIG?.bpo?.enabled);
    if (!useBpo && !state.modelConfig?.enabled) {
      return null;
    }
    const customerMessages = history
      .filter((message) => message.role === "customer")
      .slice(-6);
    const imageEvidence = snapshot.images;
    const requestKey = sentSemanticRequestKey(
      baseResult,
      customerMessages,
      imageEvidence, snapshot,
    );
    const cached = state.semanticCache.get(requestKey);
    if (cached && cached.expiresAt > Date.now()) {
      return cached.response;
    }
    const activeGameIds = baseResult.game?.activeGameIds || [];
    const glossary = [
      ...new Set(
        activeGameIds.flatMap((gameId) => config.games[gameId]?.terms || []),
      ),
    ];
    const activeProject =
      activeGameIds.length === 1 ? activeGameIds[0] : null;
    try {
      const response = await chrome.runtime.sendMessage({
        type: useBpo ? "QA_BPO_ANALYZE" : "QA_SEMANTIC_ANALYZE",
        input: {
          platform: snapshot.platform === "qiyu" ? "qiyu" : "udesk",
          game: baseResult.game?.label || "未识别",
          project: activeProject,
          conversation_key: snapshot.key,
          contextMessages: history.slice(-12),
          draft: baseResult.text,
          glossary,
          screenshotText: imageEvidence.screenshotText,
          customerImages: imageEvidence.customerImages,
          profile: snapshot.profile,
        },
      });
      if (response?.ok && !response.degraded) {
        state.semanticCache.set(requestKey, {
          expiresAt: Date.now() + SEMANTIC_CACHE_TTL_MS,
          response,
        });
        while (state.semanticCache.size > SEMANTIC_CACHE_MAX) {
          state.semanticCache.delete(state.semanticCache.keys().next().value);
        }
      }
      return response;
    } catch {
      return null;
    }
  }

  async function reportSentMessage(sentText, history, snapshot) {
    const text = String(sentText || "").trim();
    if (!text || !globalThis.chrome?.runtime?.id) {
      return;
    }
    if (snapshot.key === currentStableConversationKey()) reportSuggestionAdoption(text);
    const baseResult = engine.analyze({
      text,
      platform: snapshot.platform,
      game: snapshot.game,
      previousMessages: history,
      previousReplies: history
        .filter((message) => message.role === "agent")
        .map((message) => message.text),
      manualState: snapshot.manual,
    });
    const semantic = await requestSentSemantic(baseResult, history, snapshot);
    const reportResult =
      semantic?.ok && semantic.issues?.length
        ? mergeSemanticResult(baseResult, semantic.issues)
        : baseResult;
    if (!reportResult?.issues?.length) {
      return;
    }
    const identity = snapshot.identity;
    const sanitize = globalThis.QAMessageText?.sanitizeMessageText;
    const normalizedText =
      typeof sanitize === "function"
        ? sanitize(text)
        : text.replace(/\s+/g, " ");
    const sentOccurrence =
      history.filter(
        (message) =>
          message.role === "agent" &&
          (typeof sanitize === "function"
            ? sanitize(message.text || "")
            : String(message.text || "").replace(/\s+/g, " ").trim()) ===
            normalizedText,
      ).length + 1;
    await chrome.runtime
      .sendMessage({
        type: "QA_MONITOR_EVENT",
        payload: {
          agent: identity.name || "未识别坐席",
          agent_id: identity.id,
          platform: snapshot.platform === "qiyu" ? "qiyu" : "udesk",
          extension_version:
            globalThis.chrome?.runtime?.getManifest?.().version || "",
          project: reportResult.game?.label || snapshot.project || "",
          conversation_key: snapshot.conversation_key,
          page_path: snapshot.path,
          message_state: "sent",
          sent_occurrence: sentOccurrence,
          draft: text,
          issues: reportResult.issues.map((issue) => ({
            id: issue.id,
            name: issue.name,
            category: issue.category,
            level: issue.level,
            action: issue.action,
            evidence: issue.evidence,
            message: issue.message,
            replacement: issue.replacement,
            source: issue.source,
          })),
        },
      })
      .catch(() => {});
  }

  function reportDraftQc(result, contextSignature = "") {
    clearTimeout(state.draftReportTimer);
    const issues = Array.isArray(result?.issues) ? result.issues : [];
    if (!issues.length || !globalThis.chrome?.runtime?.id) {
      return;
    }
    const draftKey = currentStableConversationKey();
    const snapshotText = String(result.text || "").trim();
    if (!snapshotText) {
      return;
    }
    state.draftReportTimer = setTimeout(() => {
      state.draftReportTimer = null;
      if (draftKey !== currentStableConversationKey() || state.compositionActive || !state.activeEditor) {
        return;
      }
      // Only report a draft that is still unchanged after the model result.
      // This removes typing fragments such as “命”“生” from QC statistics.
      if (readEditorText(state.activeEditor).trim() !== snapshotText) {
        return;
      }
      if (
        contextSignature &&
        contextSignature !== customerContextSignature()
      ) {
        return;
      }
      const identity = detectAgentIdentity();
      const reportKey = JSON.stringify({
        conversation: draftKey,
        agent: identity.id || identity.name || "",
        platform: state.site?.platform === "qiyu" ? "qiyu" : "udesk",
        draft: snapshotText,
        issues: issues.map((issue) => [issue.id, issue.evidence]),
      });
      const now = Date.now();
      if (
        reportKey === state.lastDraftReportKey &&
        now - state.lastDraftReportAt < DRAFT_REPORT_DEDUPE_MS
      ) {
        return;
      }
      state.lastDraftReportKey = reportKey;
      state.lastDraftReportAt = now;
      chrome.runtime
        .sendMessage({
          type: "QA_DRAFT_QC_EVENT",
          payload: {
            agent: identity.name || "未识别坐席",
            agent_id: identity.id,
            platform: state.site?.platform === "qiyu" ? "qiyu" : "udesk",
            extension_version:
              globalThis.chrome?.runtime?.getManifest?.().version || "",
            project: result.game?.label || state.pageProject || "",
            conversation_key: currentStableConversationKey(),
            page_path: location.pathname,
            message_state: "draft",
            context_signature: contextSignature,
            draft: snapshotText,
            issues: issues.map((issue) => ({
              id: issue.id,
              name: issue.name,
              category: issue.category,
              level: issue.level,
              action: issue.action,
              evidence: issue.evidence,
              message: issue.message,
              replacement: issue.replacement,
              source: issue.source,
            })),
          },
        })
        .catch(() => {});
    }, DRAFT_REPORT_STABLE_MS);
  }

  function comparisonText(value) {
    const sanitize = globalThis.QAMessageText?.sanitizeMessageText;
    const cleaned =
      typeof sanitize === "function"
        ? sanitize(String(value || ""))
        : String(value || "").replace(/\s+/g, " ").trim();
    return cleaned.replace(/[，。！？、；：,.!?;:~～\s]/g, "");
  }

  function levenshteinDistance(left, right) {
    const a = [...left];
    const b = [...right];
    if (!a.length) return b.length;
    if (!b.length) return a.length;
    let previous = Array.from({ length: b.length + 1 }, (_, index) => index);
    for (let i = 1; i <= a.length; i += 1) {
      const current = [i];
      for (let j = 1; j <= b.length; j += 1) {
        current[j] = Math.min(
          current[j - 1] + 1,
          previous[j] + 1,
          previous[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1),
        );
      }
      previous = current;
    }
    return previous[b.length];
  }

  function reportSuggestionAdoption(sentText) {
    const inserted = state.lastInsertedSuggestion;
    if (!inserted) {
      return;
    }
    if (
      Date.now() - inserted.insertedAt > 30 * 60 * 1000 ||
      inserted.conversationKey !== currentStableConversationKey()
    ) {
      state.lastInsertedSuggestion = null;
      return;
    }
    const suggestionText = comparisonText(inserted.text);
    const finalText = comparisonText(sentText);
    if (!suggestionText || !finalText) {
      return;
    }
    const distance = levenshteinDistance(suggestionText, finalText);
    const similarity = Math.max(
      0,
      Math.min(1, 1 - distance / Math.max(suggestionText.length, finalText.length)),
    );
    sendAgentMetric({
      type: "adoption",
      conversation_key:
        inserted.conversationKey || currentStableConversationKey(),
      similarity: Number(similarity.toFixed(3)),
      edit_distance: distance,
      accepted_without_edit: suggestionText === finalText,
      suggestion_excerpt: String(inserted.text || "").slice(0, 300),
      sent_excerpt: String(sentText || "").slice(0, 300),
    });
    state.lastInsertedSuggestion = null;
  }

  function enqueueSentMessageChecks(sentMessages, contextBefore) {
    const messages = (Array.isArray(sentMessages) ? sentMessages : [])
      .filter(
        (message) =>
          message?.role === "agent" && String(message.text || "").trim(),
      );
    if (!messages.length) {
      return;
    }
    const baseHistory = Array.isArray(contextBefore) ? [...contextBefore] : [];
    // Capture before asynchronous model work: the operator can switch chats at any time.
    const snapshot = {
      key: currentStableConversationKey(), conversation_key: customerContextKey(),
      identity: detectAgentIdentity(), platform: state.site?.platform || "ud",
      project: state.pageProject, game: resolveSelectedGame(), path: location.pathname,
      profile: collectPageProfile(), images: buildImageEvidencePayload(), manual: {...state.manualState},
    };
    state.sentCheckChain = state.sentCheckChain
      .then(async () => {
        const history = [...baseHistory];
        for (const message of messages) {
          await reportSentMessage(message.text, history, snapshot);
          history.push(message);
        }
      })
      .catch((error) => {
        console.warn("QA sent-message check failed:", error);
      });
  }

  function sendAgentMetric(payload) {
    if (!globalThis.chrome?.runtime?.id) {
      return;
    }
    const identity = detectAgentIdentity();
    chrome.runtime
      .sendMessage({
        type: "QA_AGENT_METRIC",
        payload: {
          platform: state.site?.platform === "qiyu" ? "qiyu" : "udesk",
          agent: identity.name || "未识别坐席",
          agent_id: identity.id,
          extension_version:
            globalThis.chrome?.runtime?.getManifest?.().version || "",
          observed_at: new Date().toISOString(),
          ...payload,
        },
      })
      .catch(() => {});
  }

  function stableTelemetryConversationKey(transcript, memoryId = "") {
    if (state.currentConversationIdentity) {
      const sessionScoped = /^session:/i.test(
        state.currentConversationIdentity,
      );
      const firstCustomer = (Array.isArray(transcript) ? transcript : []).find(
        (message) => message.role === "customer",
      );
      const identityScope = sessionScoped
        ? state.currentConversationIdentity
        : [
            state.currentConversationIdentity,
            String(firstCustomer?.text || "").slice(0, 160),
          ].join("|");
      return `hist-${hashText(
        `${location.host}|${identityScope}`,
      )}`;
    }
    const firstCustomer = transcript.find(
      (message) => message.role === "customer",
    );
    if (!firstCustomer) {
      return "";
    }
    const identity = detectAgentIdentity();
    return `hist-${hashText(
      [
        location.host,
        identity.id || identity.name || "",
        String(firstCustomer.text || "").slice(0, 400),
      ].join("|"),
    )}`;
  }

  function scopedConversationKey(transcript, memoryId = "") {
    const stable = stableTelemetryConversationKey(transcript, memoryId);
    if (
      !stable ||
      state.currentConversationIdentity ||
      !memoryId
    ) {
      return stable;
    }
    // Without a customer identity, two different anonymous windows can show
    // the same first message. Scope telemetry/cache keys to the in-memory
    // conversation so that identical anonymous chats never share analysis.
    return `local-${hashText(`${stable}|${memoryId}`)}`;
  }

  function currentStableConversationKey() {
    const memoryId = state.responseTracker?.memoryId || "";
    if (state.responseTracker?.memoryId && state.responseTracker.conversationKey) {
      return state.responseTracker.conversationKey;
    }
    return (
      stableTelemetryConversationKey(
        state.previousMessages || [],
        memoryId,
      ) ||
      customerContextKey()
    );
  }

  function trackConversationMetrics(memoryResult, transcript, appendedMessages) {
    const now = Date.now();
    const messages = Array.isArray(appendedMessages)
      ? appendedMessages
      : [];
    let tracker = state.responseTracker;
    if (!tracker || tracker.memoryId !== memoryResult.id) {
      const existingTracker = state.responseTrackers.get(memoryResult.id);
      if (existingTracker) {
        state.responseTracker = existingTracker;
        tracker = existingTracker;
      } else {
        const hasCustomer = transcript.some(
          (message) => message.role === "customer",
        );
        const lastMessage = transcript[transcript.length - 1];
        const alreadyWaitingAtBaseline =
          hasCustomer && lastMessage?.role === "customer";
        tracker = {
          memoryId: memoryResult.id,
          identity: state.currentConversationIdentity || "",
          conversationKey: hasCustomer
            ? scopedConversationKey(transcript, memoryResult.id)
            : "",
          // A customer already waiting when the extension first loads has an
          // unknown true arrival time. Count the conversation, but start
          // response timing only from a subsequent fully observed cycle.
          firstResponseRecorded:
            transcript.some((message) => message.role === "agent") ||
            alreadyWaitingAtBaseline,
          pendingSince: 0,
        };
        state.responseTracker = tracker;
        state.responseTrackers.set(tracker.memoryId, tracker);
        while (state.responseTrackers.size > 24) {
          state.responseTrackers.delete(
            state.responseTrackers.keys().next().value,
          );
        }
        if (tracker.conversationKey) {
          sendAgentMetric({
            type: "reception",
            conversation_key: tracker.conversationKey,
          });
        }
        // Existing messages are only a baseline; historical replies are not
        // counted as if they were sent in the current hour.
        return;
      }
    }

    const currentIdentity = state.currentConversationIdentity || "";
    if (tracker.identity !== currentIdentity) {
      tracker.identity = currentIdentity;
      const nextKey = transcript.some((message) => message.role === "customer")
        ? scopedConversationKey(transcript, tracker.memoryId)
        : "";
      if (nextKey && nextKey !== tracker.conversationKey) {
        tracker.conversationKey = nextKey;
      }
    }

    for (const message of messages) {
      if (message.role === "customer") {
        if (!tracker.conversationKey) {
          tracker.conversationKey = scopedConversationKey(
            transcript,
            tracker.memoryId,
          );
          if (tracker.conversationKey) {
            sendAgentMetric({
              type: "reception",
              conversation_key: tracker.conversationKey,
            });
          }
        }
        if (!tracker.pendingSince) {
          tracker.pendingSince = now;
        }
      } else if (message.role === "agent" && tracker.pendingSince) {
        const durationSec = Math.max(0, (now - tracker.pendingSince) / 1000);
        const isFirst = !tracker.firstResponseRecorded;
        tracker.firstResponseRecorded = true;
        tracker.pendingSince = 0;
        if (tracker.conversationKey) {
          sendAgentMetric({
            type: "response",
            conversation_key: tracker.conversationKey,
            duration_sec: durationSec,
            is_first: isFirst,
          });
        }
      }
    }
  }

  function startAgentHeartbeat() {
    const beat = () => sendAgentMetric({ type: "heartbeat" });
    setTimeout(beat, 2500);
    clearInterval(state.heartbeatTimer);
    state.heartbeatTimer = setInterval(beat, 5 * 60 * 1000);
  }

  function defaultSiteSettings() {
    const platform = inferPlatform(location.hostname);
    return {
      enabled: Boolean(globalThis.QASitePolicy?.isSupportedUrl(location.href)),
      platform,
      game: document.body?.dataset?.game || "auto",
      displayMode: "compact",
      selectorRevision: SELECTOR_REVISION,
      selectors: globalThis.QASitePolicy?.getDefaultSelectors(platform) || {},
    };
  }

  async function loadSiteSettings() {
    if (globalThis.chrome?.storage?.local && location.origin !== "null") {
      const key = `site:${location.origin}`;
      const stored = await chrome.storage.local.get(key);
      if (stored[key]) {
        const defaults = defaultSiteSettings();
        const previousRevision = Number(stored[key].selectorRevision || 0);
        return {
          ...defaults,
          ...stored[key],
          selectorRevision: SELECTOR_REVISION,
          selectors:
            previousRevision < SELECTOR_REVISION
              ? defaults.selectors
              : {
                  ...defaults.selectors,
                  ...(stored[key].selectors || {}),
                },
        };
      }
    }
    return defaultSiteSettings();
  }

  function elementText(element) {
    if (!(element instanceof HTMLElement)) {
      return "";
    }
    const value =
      element instanceof HTMLInputElement ||
      element instanceof HTMLTextAreaElement
        ? element.value
        : element.innerText || element.textContent;
    return String(value || "").replace(/\s+/g, " ").trim();
  }

  function messageElementText(element) {
    if (!(element instanceof HTMLElement)) {
      return "";
    }
    const parts = [];
    const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        if (!node.nodeValue || !node.nodeValue.trim()) {
          return NodeFilter.FILTER_REJECT;
        }
        const parent = node.parentElement;
        if (!parent) {
          return NodeFilter.FILTER_REJECT;
        }
        if (
          parent.closest(MESSAGE_META_SELECTOR) ||
          parent.closest(MESSAGE_NON_TEXT_SELECTOR)
        ) {
          return NodeFilter.FILTER_REJECT;
        }
        const style = getComputedStyle(parent);
        if (
          style.display === "none" ||
          style.visibility === "hidden" ||
          style.contentVisibility === "hidden" ||
          Number.parseFloat(style.opacity || "1") === 0
        ) {
          return NodeFilter.FILTER_REJECT;
        }
        const range = document.createRange();
        range.selectNodeContents(node);
        return range.getClientRects().length > 0
          ? NodeFilter.FILTER_ACCEPT
          : NodeFilter.FILTER_REJECT;
      },
    });
    while (walker.nextNode()) {
      parts.push(walker.currentNode.nodeValue);
    }
    const raw = parts.join(" ");
    const sanitizer = globalThis.QAMessageText?.sanitizeMessageText;
    return typeof sanitizer === "function"
      ? sanitizer(raw)
      : raw.replace(/\s+/g, " ").trim();
  }

  function hashText(value) {
    let hash = 2166136261;
    const text = String(value || "");
    for (let index = 0; index < text.length; index += 1) {
      hash ^= text.charCodeAt(index);
      hash = Math.imul(hash, 16777619);
    }
    return (hash >>> 0).toString(16);
  }

  function normalizeImageUrl(value) {
    const raw = String(value || "").trim();
    if (!raw || raw.startsWith("data:image/")) {
      return raw;
    }
    try {
      return new URL(raw, location.href).href;
    } catch {
      return "";
    }
  }

  function messageImageUrls(element) {
    const urls = [];
    const seen = new Set();
    const add = (value) => {
      const url = normalizeImageUrl(value);
      if (!url || seen.has(url)) {
        return;
      }
      seen.add(url);
      urls.push({
        url,
        url_hash: hashText(url),
      });
    };
    for (const image of element.querySelectorAll("img")) {
      if (
        image.closest(
          ".u-msg-icon-portrait, .avatar, [class*='avatar'], [class*='portrait'], [class*='emoticon'], [class*='emoji']",
        )
      ) {
        continue;
      }
      add(
        image.getAttribute("data-url") ||
          image.getAttribute("data-src") ||
          image.getAttribute("data-original") ||
          image.currentSrc ||
          image.getAttribute("src"),
      );
    }
    for (const node of element.querySelectorAll("[style*='background']")) {
      if (
        node.closest(
          ".u-msg-icon-portrait, .avatar, [class*='avatar'], [class*='portrait']",
        )
      ) {
        continue;
      }
      const style = getComputedStyle(node);
      const match = String(style.backgroundImage || "").match(
        /url\(["']?([^"')]+)["']?\)/i,
      );
      if (match) {
        add(match[1]);
      }
    }
    return urls;
  }

  function cleanUdMessageText(value, role = "") {
    const sanitized =
      globalThis.QAMessageText?.sanitizeMessageText(String(value || "")) ||
      String(value || "");
    const cleaned = sanitized
      .replace(/\b\d{1,2}:\d{2}:\d{2}\b/g, " ")
      .replace(/客户留言/g, " ")
      .replace(/客服留言/g, " ")
      .replace(/系统消息/g, " ")
      .replace(/\s+/g, " ")
      .trim();
    if (role !== "agent") {
      return cleaned;
    }
    // UD and some Qiyu builds render a standalone sender label "我" inside the
    // outgoing message row. It is UI chrome, not part of the agent's text.
    // Only remove it when it is a separate token (or the entire row), so a
    // genuine sentence such as "我来帮您处理" is preserved.
    return cleaned.replace(/^我(?:\s*[:：]\s*|\s+|$)/, "").trim();
  }

  function inferUdMessageRole(node, rootRect) {
    const candidate = node.querySelector(".msg-item") || node;
    const identity = [
      node.className,
      candidate.className,
      node.getAttribute("data-role"),
      candidate.getAttribute("data-role"),
      node.getAttribute("data-type"),
      candidate.getAttribute("data-type"),
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    if (
      node.matches(".msg-recv, [class*='receive'], [class*='recv'], [class*='customer']") ||
      node.querySelector(".msg-recv, [class*='receive'], [class*='recv']")
    ) {
      return "customer";
    }
    if (
      node.matches(".msg-send, [class*='send'], [class*='agent'], [class*='staff']") ||
      node.querySelector(".msg-send, [class*='send'], [class*='agent'], [class*='staff']")
    ) {
      return "agent";
    }
    if (/customer|receive|receiver|recv|inbound|left|buyer|other/.test(identity)) {
      return "customer";
    }
    if (/agent|service|send|sender|outbound|right|self|staff/.test(identity)) {
      return "agent";
    }
    const rect = candidate.getBoundingClientRect();
    if (rootRect.width > 0 && rect.width > 0) {
      const rootCenter = rootRect.left + rootRect.width / 2;
      const itemCenter = rect.left + rect.width / 2;
      if (itemCenter < rootCenter - 20) {
        return "customer";
      }
      if (itemCenter > rootCenter + 20) {
        return "agent";
      }
    }
    // Do not guess "customer" for an unknown DOM node. Guessing here used to
    // pull buttons, video player text and page chrome into the customer turn.
    return null;
  }

  function collectUdMessages(root) {
    const rootRect = root.getBoundingClientRect();
    const nodes = [...root.querySelectorAll('[id^="im-log-"]')].slice(
      -MAX_DOM_CONTEXT_MESSAGES,
    );
    const messages = [];
    for (const node of nodes) {
      if (!node.isConnected || node.getClientRects().length === 0) {
        continue;
      }
      const nodeStyle = getComputedStyle(node);
      if (
        nodeStyle.display === "none" ||
        nodeStyle.visibility === "hidden" ||
        Number.parseFloat(nodeStyle.opacity || "1") === 0
      ) {
        continue;
      }
      if (
        node.matches(".msg-info, [class*='msg-info']") ||
        node.querySelector(".msg-info, [class*='msg-info']")
      ) {
        continue;
      }
      const role = inferUdMessageRole(node, rootRect);
      if (!role) {
        continue;
      }
      const rawText = messageElementText(node);
      if (globalThis.QAMessageText?.isSystemGeneratedMessage?.(rawText)) {
        continue;
      }
      const text = cleanUdMessageText(rawText, role);
      const images = role === "customer" ? messageImageUrls(node) : [];
      if (!text && !images.length) {
        continue;
      }
      if (text && /^(客户留言|客服留言|系统消息|会话结束|访客进入)$/.test(text)) {
        continue;
      }
      messages.push({
        role,
        text: text.slice(0, 1200),
        ...(images.length ? { images } : {}),
      });
    }
    return messages;
  }

  function collectQiyuMessages(root) {
    const rootRect = root.getBoundingClientRect();
    const msgNodes = [
      ...root.querySelectorAll(
        ".msg:not(.msg-sys):not(.msg-sessionId):not(.msg-receiptkefuinfo)",
      ),
    ].filter((node) => !node.parentElement?.closest(".msg"));
    // Some newer Qiyu builds keep customer rows as ".msg" but render the
    // outgoing bubble without ".msg-main". Accept the outer row, and also
    // fall back to ".m-ct-message" rows when a build replaces ".msg".
    const altNodes = [
      ...root.querySelectorAll(
        ".m-ct-message:not(.msg-sys):not(.msg-sessionId):not(.msg-receiptkefuinfo)",
      ),
    ].filter(
      (node) =>
        !node.closest(".msg") &&
        !node.querySelector(".msg") &&
        !node.parentElement?.closest(".m-ct-message"),
    );
    const nodes = [...msgNodes, ...altNodes]
      .sort((left, right) =>
        left === right
          ? 0
          : left.compareDocumentPosition(right) &
              Node.DOCUMENT_POSITION_FOLLOWING
            ? -1
            : 1,
      )
      .slice(-MAX_DOM_CONTEXT_MESSAGES);
    const messages = [];
    for (const node of nodes) {
      if (!node.isConnected || node.getClientRects().length === 0) continue;
      const style = getComputedStyle(node);
      if (
        style.display === "none" ||
        style.visibility === "hidden" ||
        Number.parseFloat(style.opacity || "1") === 0
      ) {
        continue;
      }
      const role = inferUdMessageRole(node, rootRect);
      if (!role) continue;
      const textRoot = node.querySelector(".msg-main") || node;
      const rawText = messageElementText(textRoot);
      if (globalThis.QAMessageText?.isSystemGeneratedMessage?.(rawText)) {
        continue;
      }
      const text = cleanUdMessageText(rawText, role);
      const images = role === "customer" ? messageImageUrls(node) : [];
      if (!text && !images.length) continue;
      if (text && /^(客户留言|客服留言|系统消息|会话结束|访客进入)$/.test(text)) {
        continue;
      }
      messages.push({
        role,
        text: text.slice(0, 1200),
        ...(images.length ? { images } : {}),
      });
    }
    return messages;
  }

  function findConversationRoot(selector) {
    if (!selector) {
      return null;
    }
    const roots = [...document.querySelectorAll(selector)];
    return (
      roots.find((node) => {
        const rect = node.getBoundingClientRect();
        return rect.width > 0 && rect.height > 0;
      }) ||
      roots[0] ||
      null
    );
  }

  function resolveQiyuConversationRoot() {
    const visible = (node) => {
      if (!node || !node.isConnected) return false;
      const rect = node.getBoundingClientRect();
      return rect.width > 0 && rect.height > 0;
    };
    const inOverlay = (node) =>
      Boolean(
        node.closest(
          ".drawer, .ant-drawer, .ant-modal, [role='dialog'], " +
            "[class*='HistoryDrawer'], [class*='history-drawer'], " +
            "[class*='session-history']",
        ),
      );
    let messages = [...document.querySelectorAll(".m-ct-message")].filter(
      (node) => visible(node) && !inOverlay(node),
    );
    if (!messages.length) {
      messages = [...document.querySelectorAll(".msg")].filter(
        (node) => visible(node) && !inOverlay(node),
      );
    }
    if (!messages.length) {
      return null;
    }
    const first = messages[0];
    let root = first.parentElement || first;
    while (
      root &&
      root !== document.documentElement &&
      !messages.every((node) => root.contains(node))
    ) {
      root = root.parentElement;
    }
    if (!root || root === document.documentElement) {
      return document.body;
    }
    if (root.matches?.(".m-ct-message, .msg")) {
      root = root.parentElement || document.body;
    }
    return root;
  }

  function detectConversationIdentity(root) {
    if (!(root instanceof Element)) {
      return "";
    }
    const sessionIdentityAttrs = [
      "data-conversation-id",
      "data-session-id",
      "data-dialog-id",
      "data-chat-id",
    ];
    const customerIdentityAttrs = [
      "data-user-id",
      "data-customer-id",
      "data-contact-id",
      "data-visitor-id",
    ];
    let current = root;
    for (let depth = 0; current && current !== document.body && depth < 6; depth += 1) {
      for (const attr of sessionIdentityAttrs) {
        const value = String(current.getAttribute(attr) || "").trim();
        if (value) {
          return `session:attr:${value}`.slice(0, 200);
        }
      }
      for (const attr of customerIdentityAttrs) {
        const value = String(current.getAttribute(attr) || "").trim();
        if (value) {
          return `customer:attr:${value}`.slice(0, 200);
        }
      }
      current = current.parentElement;
    }
    for (const attr of sessionIdentityAttrs) {
      const node = root.querySelector(`[${attr}]`);
      const value = String(node?.getAttribute(attr) || "").trim();
      if (value) {
        return `session:attr:${value}`.slice(0, 200);
      }
    }
    for (const attr of customerIdentityAttrs) {
      const node = root.querySelector(`[${attr}]`);
      const value = String(node?.getAttribute(attr) || "").trim();
      if (value) {
        return `customer:attr:${value}`.slice(0, 200);
      }
    }

    const rootRect = root.getBoundingClientRect();
    const explicitSelectors = [
      '[class*="chat-title"]',
      '[class*="session-title"]',
      '[class*="dialog-title"]',
      '[class*="conversation-title"]',
      '[class*="chat-name"]',
      '[class*="session-name"]',
      '[class*="conversation-name"]',
      '[class*="customer-title"]',
      '[class*="contact-name"]',
      '[class*="customer-name"]',
      '[class*="visitor-name"]',
      '[class*="peer-name"]',
      '[class*="chat-user-name"]',
      '[class*="current-user"]',
    ];
    const ignoreNames = /^(在线|离线|忙碌|小休|挂起|客户留言|对话开始|会话记录|客户信息|发送|转接|结束会话)$/;
    const agentIdentity = detectAgentIdentity();
    const phoneIdentityPattern = /[（(]\d{5,}[）)]/;
    let best = { score: 0, value: "" };
    const consider = (element, baseScore, requirePhoneIdentity = false) => {
      if (!(element instanceof HTMLElement)) return;
      if (element.closest('.msg, .msg-main, .msg-item, [id^="im-log-"]')) return;
      if (
        element.closest(
          '.agent-info, .user-info-box, [class*="staff-name"], [class*="agent-name"]',
        )
      ) {
        return;
      }
      if (
        element === root ||
        element.contains(root)
      ) {
        return;
      }
      const rect = element.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 10) return;
      const overlapsX =
        rect.right > rootRect.left + 12 && rect.left < rootRect.right - 12;
      const nearAbove =
        rect.bottom <= rootRect.top + 80 && rect.top >= rootRect.top - 200;
      const nearTopInside =
        rect.top >= rootRect.top - 12 && rect.top <= rootRect.top + 90;
      if (!overlapsX || (!nearAbove && !nearTopInside)) return;
      const text = String(element.innerText || element.textContent || "")
        .replace(/\s+/g, " ")
        .trim();
      if (!text || text.length < 2 || text.length > 70 || ignoreNames.test(text)) {
        return;
      }
      if (agentIdentity.name && text === agentIdentity.name) return;
      if (requirePhoneIdentity && !phoneIdentityPattern.test(text)) return;
      if (element.querySelector("input, textarea, select, button")) return;
      let score = baseScore;
      if (phoneIdentityPattern.test(text)) score += 5;
      else if (text.length > 24) score -= 2;
      const distance = Math.max(0, rootRect.top - rect.bottom);
      score += Math.max(0, 4 - distance / 36);
      if (score > best.score) {
        best = { score, value: text };
      }
    };
    for (const selector of explicitSelectors) {
      for (const node of document.querySelectorAll(selector)) {
        consider(node, 6);
      }
    }
    const candidates = document.querySelectorAll(
      "h1, h2, h3, h4, strong, span, div, p, a",
    );
    for (const node of [...candidates].slice(0, 1400)) {
      if (node.children.length > 2) continue;
      // Generic page scan only accepts a phone/account-bearing title. Accepting
      // arbitrary short text previously mistook the agent name or page chrome
      // for the customer's identity and merged anonymous conversations.
      consider(node, 1, true);
    }
    return best.value ? `customer:${best.value}` : "";
  }

  function collectConfiguredContext() {
    const selectors = state.site?.selectors;
    if (!selectors?.customerMessage && !selectors?.agentMessage) {
      return [];
    }
    try {
      const selector = [selectors.customerMessage, selectors.agentMessage]
        .filter(Boolean)
        .join(",");
      if (!selector) {
        return [];
      }
      let root =
        findConversationRoot(selectors.conversation) || document;
      if (state.site?.platform === "qiyu") {
        root = resolveQiyuConversationRoot() || document;
      } else if (selectors.conversation) {
        const candidates = [...document.querySelectorAll(selectors.conversation)]
          .filter((node) => {
            const rect = node.getBoundingClientRect();
            return rect.width > 0 && rect.height > 0;
          })
          .map((node) => ({
            node,
            count: node.querySelectorAll(selector).length,
          }))
          .filter((item) => item.count > 0)
          .sort((left, right) => right.count - left.count);
        if (candidates.length) {
          root = candidates[0].node;
        }
      }
      const messages = [];
      if (state.site?.platform === "ud" && root.id === "logsWrapper") {
        messages.push(...collectUdMessages(root));
      } else if (state.site?.platform === "qiyu") {
        messages.push(...collectQiyuMessages(root));
      } else {
        const nodes = [...root.querySelectorAll(selector)].slice(
          -MAX_DOM_CONTEXT_MESSAGES,
        );
        for (const node of nodes) {
          if (!node.isConnected || node.getClientRects().length === 0) {
            continue;
          }
          const text = messageElementText(node);
          if (globalThis.QAMessageText?.isSystemGeneratedMessage?.(text)) {
            continue;
          }
          const isCustomer = Boolean(
            selectors.customerMessage && node.matches(selectors.customerMessage),
          );
          const images = isCustomer ? messageImageUrls(node) : [];
          if (!text && !images.length) {
            continue;
          }
          if (isCustomer) {
            messages.push({
              role: "customer",
              text: text.slice(0, 1200),
              images,
            });
          } else if (selectors.agentMessage && node.matches(selectors.agentMessage)) {
            messages.push({ role: "agent", text: text.slice(0, 1200) });
          }
        }
      }
      const previousTranscript = state.previousMessages;
      const rootChanged = Boolean(
        state.lastContextRoot && state.lastContextRoot !== root,
      );
      const conversationIdentity = detectConversationIdentity(root);
      state.currentConversationIdentity = conversationIdentity;
      const memoryResult = state.conversationMemory.observe(messages, {
        // Only an explicit session-scoped id proves continuity after the DOM
        // wrapper is replaced. A customer title/phone is not a session id.
        forceNew:
          rootChanged &&
          !/^session:/i.test(conversationIdentity || ""),
        identity: conversationIdentity,
      });
      state.lastContextRoot = root;
      if (
        state.site?.selectors?.conversation &&
        root instanceof Element &&
        root.isConnected
      ) {
        observeConversationContext(root);
      }
      const transcript = memoryResult.messages;
      let appendedMessages = [];
      if (!memoryResult.isNew) {
        const appended = globalThis.QAContextMemory.detectAppendedMessages(
          previousTranscript,
          transcript,
        );
        appendedMessages = appended.messages;
        const sentAgentMessages = appendedMessages.filter(
          (message) => message.role === "agent",
        );
        if (sentAgentMessages.length) {
          const suffix = transcript.slice(appended.overlap);
          const contextBeforeSent = [
            ...transcript.slice(0, appended.overlap),
            ...suffix.filter((message) => message.role !== "agent"),
          ];
          enqueueSentMessageChecks(sentAgentMessages, contextBeforeSent);
        }
      }
      trackConversationMetrics(
        memoryResult,
        transcript,
        memoryResult.isNew ? [] : appendedMessages,
      );
      state.previousMessages = transcript;
      state.previousReplies = transcript
        .filter((message) => message.role === "agent")
        .map((message) => message.text);
      state.customerImages = [];
      const imageSeen = new Set();
      for (const message of transcript.filter((item) => item.role === "customer")) {
        for (const image of message.images || []) {
          if (!imageSeen.has(image.url_hash)) {
            imageSeen.add(image.url_hash);
            state.customerImages.push(image);
          }
        }
      }
      state.customerImages = state.customerImages.slice(-3);
      if (selectors.projectField) {
        state.pageProject = elementText(document.querySelector(selectors.projectField));
      }
      state.pageProfile = collectPageProfile();
      return transcript;
    } catch (error) {
      console.warn("QA assistant context selector failed:", error);
      return [];
    }
  }

  function customerContextMessages() {
    return state.previousMessages
      .filter((message) => message.role === "customer")
      .slice(-6);
  }

  function customerImageOcrResults() {
    return state.customerImages
      .map((image) => ({
        ...image,
        ...(state.imageOcrCache.get(image.url_hash) || {
          status: "pending",
          text: "",
        }),
      }))
      .filter((image) => image.status !== "pending");
  }

  function customerContextSignature() {
    return JSON.stringify({
      identity: state.currentConversationIdentity || "",
      messages: customerContextMessages().map((message) => [
        message.role || "",
        message.text || "",
        (message.images || []).map((image) => image.url_hash || ""),
      ]),
      images: state.customerImages.map((image) => {
        const ocr = state.imageOcrCache.get(image.url_hash) || {};
        return [
          image.url_hash || "",
          ocr.status || "",
          ocr.text || "",
          ocr.playerIds || [],
          ocr.orderNumbers || [],
          ocr.amounts || [],
          ocr.detectedProjects || [],
        ];
      }),
    });
  }

  function customerContextKey() {
    const value = customerContextSignature();
    let hash = 2166136261;
    for (let index = 0; index < value.length; index += 1) {
      hash ^= value.charCodeAt(index);
      hash = Math.imul(hash, 16777619);
    }
    return `ctx-${(hash >>> 0).toString(16).padStart(8, "0")}`;
  }

  function renderCustomerContext() {
    if (!contextPreviewNode || !imageEvidenceNode) {
      return;
    }
    const messages = customerContextMessages();
    contextPreviewNode.replaceChildren();
    if (!messages.length) {
      contextPreviewNode.appendChild(
        createElement("span", "qa-context-message", "等待顾客消息..."),
      );
    } else {
      for (const message of messages) {
        const row = createElement("div", "qa-context-message");
        row.append(
          createElement("span", "qa-context-role", "顾客"),
          createElement(
            "span",
            "qa-context-text",
            message.text || `顾客发送了 ${message.images?.length || 0} 张图片`,
          ),
        );
        contextPreviewNode.appendChild(row);
      }
    }

    const lines = [];
    for (const image of state.customerImages) {
      const ocr = state.imageOcrCache.get(image.url_hash);
      if (!ocr) {
        lines.push("顾客图片：等待识别");
        continue;
      }
      if (ocr.status === "pending") {
        lines.push("顾客图片：识别中...");
      } else if (ocr.status !== "ready") {
        const reason = String(ocr.error || "").trim().slice(0, 80);
        lines.push(
          `顾客图片：识别失败${reason ? `（${reason}）` : ""}，请客服确认图片内容`,
        );
      } else {
        lines.push(
          [
            ocr.text ? `识别文字：${ocr.text.slice(0, 360)}` : "识别文字：无",
            ocr.playerIds?.length ? `UID/账号：${ocr.playerIds.join("、")}` : "",
            ocr.orderNumbers?.length ? `订单号：${ocr.orderNumbers.join("、")}` : "",
            ocr.amounts?.length ? `金额：${ocr.amounts.join("、")}` : "",
            ocr.detectedProjects?.length
              ? `项目线索：${ocr.detectedProjects.join("、")}`
              : "",
          ]
            .filter(Boolean)
            .join("\n"),
        );
      }
    }
    imageEvidenceNode.hidden = lines.length === 0;
    imageEvidenceNode.textContent = lines.join("\n\n");
    publishPageState();
  }

  async function runCustomerImageOcr(image) {
    if (state.imageOcrCache.has(image.url_hash)) {
      return state.imageOcrCache.get(image.url_hash);
    }
    if (state.imageOcrInFlight.has(image.url_hash)) {
      return state.imageOcrInFlight.get(image.url_hash);
    }
    if (!globalThis.chrome?.runtime?.id) {
      return null;
    }
    state.imageOcrCache.set(image.url_hash, { status: "pending" });
    renderCustomerContext();
    const materializedImageUrl = /^blob:/i.test(String(image.url || ""))
      ? await fetch(image.url)
          .then((response) => response.blob())
          .then(
            (blob) =>
              new Promise((resolve, reject) => {
                const reader = new FileReader();
                reader.onload = () => resolve(String(reader.result || ""));
                reader.onerror = () =>
                  reject(new Error("页面图片转换失败"));
                reader.readAsDataURL(blob);
              }),
          )
          .catch(() => image.url)
      : image.url;
    const task = chrome.runtime
      .sendMessage({
        type: "QA_VISION_OCR",
        input: {
          image_url: materializedImageUrl,
        },
      })
      .then((response) => {
        if (!response?.ok) {
          throw new Error(response?.error || "顾客图片识别失败");
        }
        const ocr = response.ocr || {};
        const result = {
          status: "ready",
          text: String(ocr.text || ""),
          playerIds: Array.isArray(ocr.player_ids) ? ocr.player_ids : [],
          orderNumbers: Array.isArray(ocr.order_numbers)
            ? ocr.order_numbers
            : [],
          amounts: Array.isArray(ocr.amounts) ? ocr.amounts : [],
          detectedProjects: Array.isArray(ocr.detected_projects)
            ? ocr.detected_projects
            : [],
        };
        state.imageOcrCache.set(image.url_hash, result);
        return result;
      })
      .catch((error) => {
        state.imageOcrCache.set(image.url_hash, {
          status: "error",
          text: "",
          error: String(error?.message || error),
        });
        return null;
      })
      .finally(() => {
        state.imageOcrInFlight.delete(image.url_hash);
        renderCustomerContext();
        analyzeSoon();
      });
    state.imageOcrInFlight.set(image.url_hash, task);
    return task;
  }

  function ensureCustomerImageOcr() {
    for (const image of state.customerImages.slice(-3)) {
      runCustomerImageOcr(image);
    }
    renderCustomerContext();
  }

  function refreshCustomerContext() {
    collectConfiguredContext();
    renderCustomerContext();
    ensureCustomerImageOcr();
    analyzeSoon();
  }

  function observeConversationContext(rootOverride = null) {
    const selectors = state.site?.selectors;
    const root =
      rootOverride ||
      (state.site?.platform === "qiyu"
        ? resolveQiyuConversationRoot()
        : null) ||
      findConversationRoot(selectors?.conversation) ||
      document.body;
    if (!root) {
      return;
    }
    if (
      state.contextObserver &&
      state.observedContextRoot === root &&
      root.isConnected
    ) {
      return;
    }
    state.contextObserver?.disconnect();
    state.observedContextRoot = root;
    state.contextObserver = new MutationObserver(() => {
      clearTimeout(state.contextTimer);
      state.contextTimer = setTimeout(refreshCustomerContext, 220);
    });
    state.contextObserver.observe(root, {
      childList: true,
      subtree: true,
      characterData: true,
      attributes: true,
      attributeFilter: ["src", "data-src", "data-url", "style"],
    });
  }

  function scheduleCustomerContextRefresh() {
    clearTimeout(state.contextTimer);
    state.contextTimer = setTimeout(refreshCustomerContext, 260);
  }

  function inferMessageRole(element, editorRect) {
    const identity = [
      element.className,
      element.getAttribute("data-role"),
      element.getAttribute("data-type"),
      element.getAttribute("aria-label"),
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    if (/(customer|receive|receiver|recv|inbound|left|user|buyer|other)/i.test(identity)) {
      return "customer";
    }
    if (/(agent|service|send|sender|outbound|right|self|staff)/i.test(identity)) {
      return "agent";
    }
    const rect = element.getBoundingClientRect();
    const centerX = editorRect.left + editorRect.width / 2;
    const elementCenterX = rect.left + rect.width / 2;
    if (elementCenterX < centerX - 40) {
      return "customer";
    }
    if (elementCenterX > centerX + 40) {
      return "agent";
    }
    return null;
  }

  function autoCollectConversationContext() {
    if (!state.activeEditor) {
      return;
    }
    const selectors = state.site?.selectors;
    if (selectors?.customerMessage || selectors?.agentMessage) {
      return;
    }
    const editorRect = state.activeEditor.getBoundingClientRect();
    if (!editorRect.width) {
      return;
    }
    const candidates = [
      ...document.querySelectorAll(
        '[class*="message"], [class*="msg"], [class*="bubble"], [data-role*="message"]',
      ),
    ].filter((element) => {
      if (!(element instanceof HTMLElement) || element === state.activeEditor) {
        return false;
      }
      const identity = [
        element.className,
        element.getAttribute("data-role"),
        element.getAttribute("data-type"),
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      if (/(time|date|meta|avatar|name|status|notice|toolbar)/i.test(identity)) {
        return false;
      }
      const text = messageElementText(element);
      const rect = element.getBoundingClientRect();
      return (
        text.length >= 1 &&
        text.length <= 1000 &&
        rect.width >= 40 &&
        rect.height >= 12 &&
        rect.top < editorRect.top + 30 &&
        rect.bottom > 0 &&
        rect.top < window.innerHeight
      );
    });

    const deepest = candidates.filter(
      (element) =>
        !candidates.some(
          (child) => child !== element && element.contains(child),
        ),
    );
    const messages = [];
    const seen = new Set();
    for (const element of deepest.slice(-16)) {
      const role = inferMessageRole(element, editorRect);
      const text = messageElementText(element).slice(0, 1200);
      if (role === "agent" && globalThis.QAMessageText?.isSystemGeneratedMessage?.(text)) {
        continue;
      }
      const key = `${role || "system"}:${text}`;
      if (!role || !text || seen.has(key)) {
        continue;
      }
      seen.add(key);
      messages.push({ role, text });
    }
    if (messages.length) {
      state.previousMessages = messages;
      state.previousReplies = messages
        .filter((message) => message.role === "agent")
        .map((message) => message.text);
    }

    state.autoDetectedGame = null;
    const pageText = document.body?.innerText || "";
    for (const [gameId, game] of Object.entries(config.games)) {
      if (pageText.includes(game.label)) {
        state.pageProject = game.label;
        state.autoDetectedGame = gameId;
        break;
      }
    }
  }

  function uniqueSelectorMatches(selector) {
    try {
      return document.querySelectorAll(selector).length;
    } catch {
      return 0;
    }
  }

  function stableClasses(element) {
    return [...element.classList].filter(
      (name) =>
        name.length <= 50 &&
        !/^(active|selected|hover|focus|open|current|show)$/i.test(name) &&
        !/[0-9a-f]{10,}/i.test(name),
    );
  }

  function buildUniqueSelector(element) {
    if (element.id && !/[0-9a-f]{10,}/i.test(element.id)) {
      const idSelector = `#${CSS.escape(element.id)}`;
      if (uniqueSelectorMatches(idSelector) === 1) {
        return idSelector;
      }
    }

    const path = [];
    let current = element;
    while (current && current !== document.documentElement && path.length < 7) {
      let segment = current.tagName.toLowerCase();
      const classes = stableClasses(current).slice(0, 2);
      if (classes.length) {
        segment += classes.map((name) => `.${CSS.escape(name)}`).join("");
      }
      const parent = current.parentElement;
      if (parent) {
        const sameTag = [...parent.children].filter(
          (child) => child.tagName === current.tagName,
        );
        if (sameTag.length > 1) {
          segment += `:nth-of-type(${sameTag.indexOf(current) + 1})`;
        }
      }
      path.unshift(segment);
      const candidate = path.join(" > ");
      if (uniqueSelectorMatches(candidate) === 1) {
        return candidate;
      }
      current = parent;
    }
    return path.join(" > ");
  }

  function buildRepeatedSelector(element) {
    for (const attribute of ["data-role", "data-type", "data-testid"]) {
      const value = element.getAttribute(attribute);
      if (!value || /[0-9a-f]{10,}/i.test(value)) {
        continue;
      }
      const selector = `${element.tagName.toLowerCase()}[${attribute}="${CSS.escape(value)}"]`;
      if (uniqueSelectorMatches(selector) > 1) {
        return selector;
      }
    }

    const tag = element.tagName.toLowerCase();
    const classes = stableClasses(element);
    for (let count = Math.min(3, classes.length); count >= 1; count -= 1) {
      const selector =
        tag + classes.slice(0, count).map((name) => `.${CSS.escape(name)}`).join("");
      if (uniqueSelectorMatches(selector) >= 2) {
        return selector;
      }
    }
    return buildUniqueSelector(element);
  }

  function normalizePickerTarget(element, role) {
    if (!(element instanceof HTMLElement)) {
      return null;
    }
    if (role === "customerMessage" || role === "agentMessage") {
      return (
        element.closest(
          '[class*="message"], [class*="msg"], [class*="bubble"], [data-role*="message"]',
        ) || element
      );
    }
    return element;
  }

  function startPagePicker(role) {
    if (!globalThis.chrome?.storage?.local) {
      return false;
    }
    const labels = {
      conversation: "会话区域",
      customerMessage: "买家消息",
      agentMessage: "客服消息",
      projectField: "项目/游戏字段",
    };
    const label = labels[role] || "页面元素";
    const pickerHost = document.createElement("div");
    pickerHost.style.cssText =
      "all:initial;position:fixed;inset:0;z-index:2147483647;pointer-events:none;";
    const pickerRoot = pickerHost.attachShadow({ mode: "open" });
    pickerRoot.innerHTML = `
      <style>
        .banner {
          position: fixed;
          top: 18px;
          left: 50%;
          transform: translateX(-50%);
          padding: 9px 14px;
          color: #fff;
          background: #172033;
          border-radius: 8px;
          box-shadow: 0 10px 30px rgba(0,0,0,.24);
          font: 12px/1.5 "Microsoft YaHei", sans-serif;
        }
        .outline {
          position: fixed;
          display: none;
          border: 2px solid #2563eb;
          background: rgba(37,99,235,.08);
          border-radius: 4px;
          pointer-events: none;
        }
      </style>
      <div class="banner">请点击一个“${label}”元素，按 Esc 取消</div>
      <div class="outline"></div>
    `;
    document.documentElement.appendChild(pickerHost);
    const outline = pickerRoot.querySelector(".outline");
    let currentTarget = null;

    const cleanup = () => {
      document.removeEventListener("mousemove", onMove, true);
      document.removeEventListener("click", onClick, true);
      document.removeEventListener("keydown", onKey, true);
      pickerHost.remove();
    };

    const onMove = (event) => {
      currentTarget = normalizePickerTarget(event.target, role);
      if (!currentTarget) {
        return;
      }
      const rect = currentTarget.getBoundingClientRect();
      outline.style.display = "block";
      outline.style.left = `${rect.left}px`;
      outline.style.top = `${rect.top}px`;
      outline.style.width = `${rect.width}px`;
      outline.style.height = `${rect.height}px`;
    };

    const onKey = (event) => {
      if (event.key === "Escape") {
        cleanup();
      }
    };

    const onClick = async (event) => {
      event.preventDefault();
      event.stopPropagation();
      event.stopImmediatePropagation();
      const target = normalizePickerTarget(event.target, role);
      cleanup();
      if (!target) {
        return;
      }
      const selector =
        role === "customerMessage" || role === "agentMessage"
          ? buildRepeatedSelector(target)
          : buildUniqueSelector(target);
      const key = `site:${location.origin}`;
      const stored = await chrome.storage.local.get(key);
      const settings = stored[key] || defaultSiteSettings();
      settings.selectors = {
        ...(settings.selectors || {}),
        [role]: selector,
      };
      settings.enabled = true;
      await chrome.storage.local.set({ [key]: settings });
      state.site = settings;
      collectConfiguredContext();
      analyzeSoon();

      const toast = document.createElement("div");
      toast.textContent = `${label}已配置：${selector}`;
      toast.style.cssText =
        "position:fixed;right:20px;bottom:20px;z-index:2147483647;max-width:420px;padding:9px 12px;color:#fff;background:#087a55;border-radius:8px;box-shadow:0 8px 24px rgba(0,0,0,.2);font:12px/1.5 'Microsoft YaHei',sans-serif;";
      document.documentElement.appendChild(toast);
      setTimeout(() => toast.remove(), 2600);
    };

    document.addEventListener("mousemove", onMove, true);
    document.addEventListener("click", onClick, true);
    document.addEventListener("keydown", onKey, true);
    return true;
  }

  function isEditable(element) {
    if (!(element instanceof HTMLElement)) {
      return null;
    }
    const textarea = element.closest("textarea");
    if (textarea instanceof HTMLTextAreaElement) {
      return textarea;
    }
    const editable = element.closest(
      '[contenteditable="true"], [contenteditable=""], [role="textbox"]',
    );
    if (
      editable instanceof HTMLElement &&
      editable.getAttribute("aria-disabled") !== "true"
    ) {
      return editable;
    }
    return null;
  }

  function readEditorText(editor) {
    if (!editor) {
      return "";
    }
    if (editor instanceof HTMLTextAreaElement || editor instanceof HTMLInputElement) {
      return editor.value;
    }
    return editor.innerText || editor.textContent || "";
  }

  function isDraftEditorTarget(element) {
    const editable = isEditable(element);
    const selector = state.site?.selectors?.editor;
    if (!editable || !selector) {
      return null;
    }
    try {
      const matched = editable.closest(selector);
      if (!(matched instanceof HTMLElement)) {
        return null;
      }
      return isEditable(matched) || matched;
    } catch {
      return null;
    }
  }

  function findDraftEditor() {
    const selector = state.site?.selectors?.editor;
    if (selector) {
      const configured = [...document.querySelectorAll(selector)].find(
        (node) => {
          const rect = node.getBoundingClientRect();
          return rect.width > 0 && rect.height > 0;
        },
      );
      if (configured) {
        return isEditable(configured) || configured;
      }
    }
    return document.querySelector(
      "#im-input-textarea, [data-test='editor'] [contenteditable='true'], .chat-editor [contenteditable='true']",
    );
  }

  function attachEditor(editor) {
    if (!(editor instanceof HTMLElement)) {
      return;
    }
    if (!editor.dataset.qaAssistantAttached) {
      editor.dataset.qaAssistantAttached = "true";
      editor.addEventListener("input", analyzeSoon);
      editor.addEventListener("compositionstart", () => {
        state.compositionActive = true;
      });
      editor.addEventListener("compositionend", () => {
        state.compositionActive = false;
        analyzeSoon();
      });
    }
  }

  function createElement(tag, className, text) {
    const node = document.createElement(tag);
    if (className) {
      node.className = className;
    }
    if (text !== undefined) {
      node.textContent = text;
    }
    return node;
  }

  const host = document.createElement("div");
  host.id = HOST_ID;
  const shadow = host.attachShadow({ mode: "open" });
  shadow.innerHTML = `
    <style>
      :host {
        all: initial;
      }
      * {
        box-sizing: border-box;
      }
      .qa-panel {
        position: fixed;
        top: 72px;
        right: 18px;
        z-index: 2147483647;
        width: 350px;
        max-width: calc(100vw - 36px);
        max-height: min(620px, calc(100vh - 36px));
        display: flex;
        flex-direction: column;
        color: #172033;
        background: #ffffff;
        border: 1px solid #d8dee9;
        border-radius: 12px;
        box-shadow: 0 14px 42px rgba(24, 39, 75, 0.22);
        font-family: "Microsoft YaHei", "PingFang SC", Arial, sans-serif;
        font-size: 13px;
        line-height: 1.5;
        overflow: hidden;
      }
      .qa-panel[data-level="A"] {
        border-color: #dc2626;
      }
      .qa-panel[data-level="B"] {
        border-color: #d97706;
      }
      .qa-panel[data-level="C"] {
        border-color: #ca8a04;
      }
      .qa-panel.qa-embedded {
        position: static;
        width: 100%;
        max-width: none;
        max-height: 760px;
        box-shadow: none;
      }
      .qa-header {
        display: flex;
        align-items: center;
        gap: 10px;
        padding: 12px 14px;
        color: #ffffff;
        background: #172033;
      }
      .qa-title {
        flex: 1;
        min-width: 0;
        font-size: 14px;
        font-weight: 700;
        cursor: pointer;
      }
      .qa-subtitle {
        display: block;
        margin-top: 2px;
        overflow: hidden;
        color: #c9d2e3;
        font-size: 11px;
        font-weight: 400;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .qa-icon-button {
        width: 28px;
        height: 28px;
        padding: 0;
        color: #ffffff;
        background: transparent;
        border: 1px solid rgba(255, 255, 255, 0.28);
        border-radius: 7px;
        cursor: pointer;
        font-size: 16px;
      }
      .qa-body {
        display: flex;
        min-height: 0;
        flex: 1;
        flex-direction: column;
      }
      .qa-panel[data-collapsed="true"] .qa-body {
        display: none;
      }
      .qa-panel[data-collapsed="true"] {
        width: 210px !important;
        max-height: none;
      }
      .qa-panel[data-collapsed="true"] .qa-header {
        padding: 9px 10px;
      }
      .qa-panel[data-collapsed="true"] .qa-title {
        font-size: 12px;
      }
      .qa-summary {
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 12px 14px;
        border-bottom: 1px solid #edf0f5;
      }
      .qa-summary-text {
        flex: 1;
        color: #4b5568;
      }
      .qa-counts {
        display: flex;
        gap: 5px;
      }
      .qa-count {
        min-width: 28px;
        padding: 2px 6px;
        text-align: center;
        border-radius: 999px;
        font-size: 11px;
        font-weight: 700;
      }
      .qa-count[data-level="A"] { color: #991b1b; background: #fee2e2; }
      .qa-count[data-level="B"] { color: #92400e; background: #fef3c7; }
      .qa-count[data-level="C"] { color: #854d0e; background: #fef9c3; }
      .qa-tools {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
        padding: 10px 14px;
        border-bottom: 1px solid #edf0f5;
      }
      .qa-live-context {
        margin: 10px 10px 0;
        padding: 10px 11px;
        border: 1px solid #dce6f5;
        border-radius: 8px;
      }
      .qa-live-context {
        background: #fffdf5;
        border-color: #eadfbd;
      }
      .qa-block-label {
        margin-bottom: 5px;
        color: #60708a;
        font-size: 10px;
        font-weight: 700;
        letter-spacing: 0.06em;
      }
      .qa-context-preview {
        display: grid;
        gap: 5px;
        color: #4d5b70;
        font-size: 11px;
        line-height: 1.55;
      }
      .qa-context-message {
        display: grid;
        grid-template-columns: 34px minmax(0, 1fr);
        gap: 6px;
      }
      .qa-context-role {
        color: #8a6a22;
        font-weight: 700;
      }
      .qa-context-text {
        overflow-wrap: anywhere;
      }
      .qa-image-evidence {
        margin-top: 8px;
        padding: 7px 8px;
        color: #57451a;
        background: #fff7d9;
        border-radius: 6px;
        font-size: 10px;
        line-height: 1.55;
        white-space: pre-wrap;
      }
      .qa-suggestion-text {
        color: #174c37;
        font-size: 12px;
        line-height: 1.65;
        white-space: pre-wrap;
      }
      .qa-insert-button {
        margin-top: 8px;
        padding: 4px 9px;
        color: #067647;
        background: #ffffff;
        border: 1px solid #8fd3b4;
        border-radius: 6px;
        cursor: pointer;
        font-family: inherit;
        font-size: 11px;
        font-weight: 700;
      }
      .qa-tool-button {
        min-height: 30px;
        padding: 4px 10px;
        color: #24324a;
        background: #f5f7fa;
        border: 1px solid #d8dee9;
        border-radius: 7px;
        cursor: pointer;
        font-family: inherit;
        font-size: 12px;
      }
      .qa-tool-button:hover {
        background: #e9edf4;
      }
      .qa-check {
        display: inline-flex;
        min-height: 30px;
        align-items: center;
        gap: 5px;
        color: #4b5568;
        cursor: pointer;
        font-size: 12px;
      }
      .qa-issues {
        min-height: 80px;
        overflow-y: auto;
        padding: 8px 10px 12px;
      }
      .qa-empty {
        padding: 24px 14px;
        color: #64748b;
        text-align: center;
      }
      .qa-issue {
        margin: 6px 0;
        padding: 9px 10px;
        background: #f8fafc;
        border: 1px solid #e2e8f0;
        border-left-width: 4px;
        border-radius: 8px;
      }
      .qa-issue[data-level="A"] { border-left-color: #dc2626; }
      .qa-issue[data-level="B"] { border-left-color: #d97706; }
      .qa-issue[data-level="C"] { border-left-color: #ca8a04; }
      .qa-issue-head {
        display: flex;
        align-items: center;
        gap: 7px;
        margin-bottom: 4px;
      }
      .qa-level {
        padding: 1px 5px;
        color: #ffffff;
        border-radius: 4px;
        font-size: 10px;
        font-weight: 700;
      }
      .qa-level[data-level="A"] { background: #dc2626; }
      .qa-level[data-level="B"] { background: #d97706; }
      .qa-level[data-level="C"] { background: #ca8a04; }
      .qa-issue-name {
        flex: 1;
        font-weight: 700;
      }
      .qa-replace-button {
        padding: 2px 8px;
        color: #175cd3;
        background: #eff8ff;
        border: 1px solid #b2ddff;
        border-radius: 6px;
        cursor: pointer;
        font-family: inherit;
        font-size: 11px;
      }
      .qa-issue-message {
        color: #334155;
      }
      .qa-evidence {
        margin-top: 5px;
        padding: 4px 6px;
        overflow-wrap: anywhere;
        color: #64748b;
        background: #eef2f7;
        border-radius: 5px;
        font-size: 11px;
      }
      .qa-footer {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        padding: 8px 14px;
        color: #718096;
        border-top: 1px solid #edf0f5;
        font-size: 10px;
      }
      .qa-model-status[data-status="checking"] { color: #2563eb; }
      .qa-model-status[data-status="ready"] { color: #087a55; }
      .qa-model-status[data-status="error"] { color: #b42318; }
      .qa-error {
        color: #b91c1c;
      }
      @media (max-width: 520px) {
        .qa-panel {
          right: 10px;
          bottom: 10px;
          width: calc(100vw - 20px);
        }
      }
      /* Keep this theme inside the shadow root of the host workbench. */
      .qa-panel {
        color-scheme: dark;
        color: #f5f7fb;
        background: #1c222d;
        border-color: #485569;
        accent-color: #ffc269;
        font-size: 14px;
        line-height: 1.65;
      }
      .qa-header { background: #151b24; color: #ffcd83; }
      .qa-title { font-size: 16px; }
      .qa-subtitle, .qa-footer { color: #bdcadc; font-size: 12px; }
      .qa-body { overflow: auto; }
      .qa-body > * { flex-shrink: 0; }
      .qa-summary, .qa-tools, .qa-footer { border-color: #394456; flex-wrap: wrap; }
      .qa-live-context, .qa-issue, .qa-image-evidence {
        background: #252f40;
        color: #f5f7fb;
        border-color: #3c495d;
      }
      .qa-summary-text, .qa-context-preview, .qa-check, .qa-empty,
      .qa-evidence, .qa-issue-message, .qa-block-label, .qa-context-role {
        color: #d3dfef; font-size: 13px; overflow-wrap: anywhere;
      }
      .qa-evidence { background: #151b24; padding: 8px; }
      .qa-issue-name { font-size: 14px; }
      .qa-counts [data-level=A], .qa-level[data-level=A] { background: #492931; color: #ffacaa; }
      .qa-counts [data-level=B], .qa-level[data-level=B] { background: #463423; color: #ffcd83; }
      .qa-counts [data-level=C], .qa-level[data-level=C] { background: #213c58; color: #a3d7ff; }
      .qa-issue[data-level=C] { border-left-color: #8ecaff; }
      .qa-tool-button, .qa-replace-button, .qa-insert-button {
        background: #ffc269; color: #261907; border: 0;
        padding: 7px 12px; font-size: 13px; font-weight: 700;
      }
      .qa-tool-button:hover, .qa-replace-button:hover { background: #ffdb9f; }
      .qa-model-status[data-status=ready], .qa-suggestion-text { color: #79e1c0; }
      .qa-model-status[data-status=checking] { color: #8ecaff; }
      .qa-model-status[data-status=error], .qa-error { color: #ffabab; }
    </style>
    <aside class="qa-panel" data-collapsed="true" data-level="">
      <header class="qa-header">
        <div class="qa-title">
          实时质检
          <span class="qa-subtitle">正在加载配置</span>
        </div>
        <button class="qa-icon-button" type="button" data-action="collapse" title="展开">+</button>
      </header>
      <div class="qa-body">
        <div class="qa-summary">
          <span class="qa-summary-text">正在读取顾客聊天上下文</span>
          <span class="qa-counts"></span>
        </div>
        <section class="qa-live-context">
          <div class="qa-block-label">顾客聊天上下文</div>
          <div class="qa-context-preview">
            <span>等待顾客消息...</span>
          </div>
          <div class="qa-image-evidence" hidden></div>
        </section>
        <div class="qa-tools">
          <button class="qa-tool-button" type="button" data-action="check">立即复检</button>
          <label class="qa-check">
            <input type="checkbox" data-action="reported" />
            投诉已报备
          </label>
        </div>
        <div class="qa-issues" aria-live="polite">
          <div class="qa-empty">尚未检测到需要提醒的内容</div>
        </div>
        <div class="qa-footer">
          <span>公司质检标准 v${config.version}</span>
          <span class="qa-model-status" data-status="disabled">质检状态：未连接</span>
        </div>
      </div>
    </aside>
  `;
  const embedTarget = window.QA_DEMO_EMBED_SELECTOR
    ? document.querySelector(window.QA_DEMO_EMBED_SELECTOR)
    : null;
  if (embedTarget) {
    state.embedded = true;
    embedTarget.appendChild(host);
  } else {
    document.documentElement.appendChild(host);
  }

  const panel = shadow.querySelector(".qa-panel");
  if (state.embedded) {
    state.collapsed = false;
    panel.dataset.collapsed = "false";
    panel.classList.add("qa-embedded");
  }
  const subtitle = shadow.querySelector(".qa-subtitle");
  const summaryText = shadow.querySelector(".qa-summary-text");
  const countsNode = shadow.querySelector(".qa-counts");
  const issuesNode = shadow.querySelector(".qa-issues");
  const collapseButton = shadow.querySelector('[data-action="collapse"]');
  if (state.embedded) {
    collapseButton.textContent = "−";
    collapseButton.title = "收起";
  }
  const reportedCheckbox = shadow.querySelector('[data-action="reported"]');
  const modelStatusNode = shadow.querySelector(".qa-model-status");
  const contextPreviewNode = shadow.querySelector(".qa-context-preview");
  const imageEvidenceNode = shadow.querySelector(".qa-image-evidence");

  function updateHeader() {
    if (!state.site) {
      subtitle.textContent = "读取配置中";
      return;
    }
    const platform = config.platforms[state.site.platform] || config.platforms.ud;
    const game = state.lastResult?.game;
    const gameLabel = game?.label || "自动词库";
    const counts = state.lastResult?.counts;
    if (state.collapsed && counts) {
      const summary = counts.A
        ? `A类红线 ${counts.A} · 请展开修正`
        : counts.B
          ? `待核实 ${counts.B} · 不代表违规`
          : counts.C
            ? `改进建议 ${counts.C}`
            : "已检查 · 未命中";
      subtitle.textContent = `${platform.label} · ${summary}`;
    } else {
      subtitle.textContent = `${platform.label} · ${platform.serviceTier} / ${gameLabel}`;
    }
  }

  function setModelStatus(label, status) {
    state.semanticStatus = status;
    state.semanticStatusLabel = label;
    modelStatusNode.textContent = `质检状态：${label}`;
    modelStatusNode.dataset.status = status;
    publishPageState();
  }

  function currentWait() {
    const tracker = state.responseTracker;
    if (!tracker?.pendingSince || tracker.identity !== state.currentConversationIdentity ||
        !state.lastContextRoot?.isConnected || !state.site?.enabled) return null;
    return { since: tracker.pendingSince, first: !tracker.firstResponseRecorded };
  }

  function publishPageState() {
    if (!globalThis.chrome?.runtime?.id) {
      return;
    }
    chrome.runtime.sendMessage({
      type: "QA_PAGE_STATE",
      payload: {
        result: state.lastResult,
        wait: currentWait(),
        conversationKey: currentStableConversationKey(),
        conversationIdentity: state.currentConversationIdentity,
        contextSignature: customerContextSignature(),
        agentIdentity: detectAgentIdentity(),
        pageProfile: state.pageProfile || collectPageProfile(),
        site: state.site,
        contextMessageCount: customerContextMessages().length,
        customerMessages: customerContextMessages(),
        customerImages: state.customerImages.map((image) => ({
          ...image,
          ...(state.imageOcrCache.get(image.url_hash) || {}),
        })),
        modelStatus: state.semanticStatus,
        modelStatusLabel: state.semanticStatusLabel,
        ruleStatus: state.qcStandardStatus,
        ruleRevision: state.qcStandardRevision,
      },
    }).catch(() => {});
  }

  function setEditorTextDirect(editor, text) {
    if (!editor) {
      return false;
    }
    if (editor instanceof HTMLTextAreaElement || editor instanceof HTMLInputElement) {
      editor.value = text;
    } else {
      editor.focus();
      const selection = window.getSelection();
      const range = document.createRange();
      range.selectNodeContents(editor);
      selection.removeAllRanges();
      selection.addRange(range);
      const inserted = document.execCommand("insertText", false, text);
      if (!inserted || readEditorText(editor).trim() !== text.trim()) {
        editor.innerText = text;
      }
    }
    editor.focus();
    editor.dispatchEvent(
      new InputEvent("input", {
        bubbles: true,
        inputType: "insertText",
        data: text,
      }),
    );
    return true;
  }

  async function loadModelConfig() {
    if (!globalThis.chrome?.storage?.local) {
      setModelStatus("演示未连接", "disabled");
      return;
    }
    const stored = await chrome.storage.local.get("model:global");
    state.modelConfig =
      globalThis.QA_DEPLOYMENT_CONFIG?.model ||
      stored["model:global"] ||
      null;
    const bpoEnabled = Boolean(globalThis.QA_DEPLOYMENT_CONFIG?.bpo?.enabled);
    setModelStatus(
      bpoEnabled || state.modelConfig?.enabled ? "已启用" : "未启用",
      bpoEnabled || state.modelConfig?.enabled ? "ready" : "disabled",
    );
  }

  function mergeSemanticResult(base, semanticIssues) {
    const governed = engine.applyStandardRules(semanticIssues);
    const seen = new Set(base.issues.map(issue => JSON.stringify([
      issue.standard_rule_id || issue.id, issue.evidence, issue.level,
    ])));
    const filtered = governed.filter((issue) => {
      const key = JSON.stringify([issue.standard_rule_id || issue.id, issue.evidence, issue.level]);
      if (issue.evidence && seen.has(key)) return false;
      seen.add(key);
      if (issue.id.includes("empathy") && base.issues.some((item) => item.id.startsWith("empathy:"))) {
        return false;
      }
      if (issue.id.includes("overpromise") && base.issues.some((item) => item.id.startsWith("overpromise:"))) {
        return false;
      }
      return true;
    });
    const issues = [...base.issues, ...filtered].sort((left, right) => {
      const rank = { A: 3, B: 2, C: 1 };
      return rank[right.level] - rank[left.level];
    });
    const highestLevel = issues[0]?.level || null;
    const deterministicBlock = base.issues.some((issue) => issue.action === "block");
    return {
      ...base,
      issues,
      counts: {
        A: issues.filter((issue) => issue.level === "A").length,
        B: issues.filter((issue) => issue.level === "B").length,
        C: issues.filter((issue) => issue.level === "C").length,
      },
      highestLevel,
      action: deterministicBlock
        ? "block"
        : highestLevel === "A" || highestLevel === "B"
          ? "confirm"
          : highestLevel === "C"
            ? "suggest"
            : "pass",
    };
  }

  function buildImageEvidencePayload() {
    const images = customerImageOcrResults();
    const screenshotText = images
      .map((image, index) => {
        const lines = [
          `顾客图片 ${index + 1}`,
          image.text ? `识别文字：${image.text}` : "",
          image.playerIds?.length ? `UID/账号：${image.playerIds.join("、")}` : "",
          image.orderNumbers?.length
            ? `订单号：${image.orderNumbers.join("、")}`
            : "",
          image.amounts?.length ? `金额：${image.amounts.join("、")}` : "",
          image.detectedProjects?.length
            ? `项目线索：${image.detectedProjects.join("、")}`
            : "",
        ];
        return lines.filter(Boolean).join("\n");
      })
      .join("\n\n");
    return {
      screenshotText,
      customerImages: images.map((image) => ({
        url_hash: image.url_hash,
        ocr_text: image.text || "",
        player_ids: image.playerIds || [],
        order_numbers: image.orderNumbers || [],
        amounts: image.amounts || [],
        detected_projects: image.detectedProjects || [],
      })),
    };
  }

  function scheduleSemantic(baseResult) {
    clearTimeout(state.semanticTimer);
    const token = ++state.semanticToken;
    const customerMessages = customerContextMessages();
    const imageEvidence = buildImageEvidencePayload();
    const requestContextSignature = customerContextSignature();
    const useBpo = Boolean(globalThis.QA_DEPLOYMENT_CONFIG?.bpo?.enabled);
    const requestKey = JSON.stringify({
      conversationKey: currentStableConversationKey(),
      project: baseResult.game?.activeGameIds || [],
      draft: baseResult.text || "",
      customerMessages: customerMessages.map((message) => [
        message.role || "",
        message.text || "",
      ]),
      screenshotText: imageEvidence.screenshotText,
      customerImages: imageEvidence.customerImages.map((image) => [
        image.url_hash || "",
        image.ocr_text || "",
        image.player_ids || [],
        image.order_numbers || [],
        image.amounts || [],
      ]),
    });
    if (
      (!useBpo && !state.modelConfig?.enabled) ||
      (!baseResult.text &&
        !customerMessages.length &&
        !imageEvidence.screenshotText) ||
      !globalThis.chrome?.runtime?.id
    ) {
      setModelStatus(
        useBpo || state.modelConfig?.enabled ? "等待接入" : "未启用",
        "disabled",
      );
      return;
    }

    setModelStatus("等待语义检查", "checking");
    state.semanticTimer = setTimeout(async function runSemanticRequest() {
      if (token !== state.semanticToken) {
        return;
      }
      const applyResponse = (response) => {
        if (token !== state.semanticToken) {
          return;
        }
        if (requestContextSignature !== customerContextSignature()) return;
        const currentText = readEditorText(state.activeEditor).trim();
        if (baseResult.text && currentText !== baseResult.text) {
          return;
        }
        if (!response?.ok) {
          reportDraftQc(baseResult, requestContextSignature);
          setModelStatus("已降级", "error");
          return;
        }
        const merged = baseResult.text
          ? mergeSemanticResult(baseResult, response.issues || [])
          : baseResult;
        merged.references = response.references || [];
        state.semanticStatus = response.degraded ? "error" : "ready";
        renderResult(merged);
        setModelStatus(response.degraded ? "部分检查不可用" : "已完成", state.semanticStatus);
        reportDraftQc(merged, requestContextSignature);
      };
      const cached = state.semanticCache.get(requestKey);
      if (cached && cached.expiresAt > Date.now()) {
        applyResponse(cached.response);
        return;
      }
      const pendingRequest = state.semanticInFlight.get(requestKey);
      if (pendingRequest) {
        setModelStatus("检查中", "checking");
        pendingRequest
          .then((response) => {
            if (token !== state.semanticToken || !response?.ok) return;
            applyResponse(response);
          })
          .catch(() => {
            if (token === state.semanticToken) {
              setModelStatus("已降级", "error");
            }
          });
        return;
      }
      const otherPending = state.semanticInFlight.values().next().value;
      if (otherPending) {
        // Keep at most one model request in flight per workbench tab. A fast
        // typist must not queue several obsolete requests behind a slow local
        // model; run only the latest token after the current request settles.
        setModelStatus("检查中", "checking");
        otherPending
          .finally(() => {
            if (token === state.semanticToken) {
              state.semanticTimer = setTimeout(runSemanticRequest, 0);
            }
          })
          .catch(() => {});
        return;
      }
      setModelStatus("检查中", "checking");
      let task = null;
      try {
        const activeGameIds = baseResult.game?.activeGameIds || [];
        const glossary = [
          ...new Set(
            activeGameIds.flatMap((gameId) => config.games[gameId]?.terms || []),
          ),
        ];
        const activeProject =
          baseResult.game?.activeGameIds?.length === 1
            ? baseResult.game.activeGameIds[0]
            : null;
        task = chrome.runtime.sendMessage({
          type: useBpo ? "QA_BPO_ANALYZE" : "QA_SEMANTIC_ANALYZE",
          input: {
            platform: state.site?.platform === "qiyu" ? "qiyu" : "udesk",
            game: baseResult.game?.label || "未识别",
            project: activeProject,
            conversation_key: currentStableConversationKey(),
            contextMessages: state.previousMessages.slice(-12),
            draft: baseResult.text,
            glossary,
            screenshotText: imageEvidence.screenshotText,
            customerImages: imageEvidence.customerImages,
            profile: collectPageProfile(),
          },
        });
        state.semanticInFlight.set(requestKey, task);
        const response = await task;
        if (response?.ok && !response.degraded) {
          state.semanticCache.set(requestKey, {
            expiresAt: Date.now() + SEMANTIC_CACHE_TTL_MS,
            response,
          });
          while (state.semanticCache.size > SEMANTIC_CACHE_MAX) {
            state.semanticCache.delete(state.semanticCache.keys().next().value);
          }
        }
        applyResponse(response);
      } catch {
        if (token === state.semanticToken) {
          reportDraftQc(baseResult, requestContextSignature);
          setModelStatus("已降级", "error");
        }
      } finally {
        if (state.semanticInFlight.get(requestKey) === task) {
          state.semanticInFlight.delete(requestKey);
        }
      }
    }, SEMANTIC_DEBOUNCE_MS);
  }

  function positionPanel() {
    if (state.embedded) {
      return;
    }
    if (state.collapsed) {
      panel.style.width = "210px";
      panel.style.left = "auto";
      panel.style.top = "auto";
      panel.style.right = "18px";
      panel.style.bottom = "18px";
      panel.style.maxHeight = "none";
      return;
    }
    panel.style.bottom = "auto";
    if (!state.activeEditor) {
      return;
    }
    const rect = state.activeEditor.getBoundingClientRect();
    const viewportWidth = window.innerWidth;
    const viewportHeight = window.innerHeight;
    const gap = 12;
    const minWidth = 280;
    const maxWidth = 350;
    const rightSpace = viewportWidth - rect.right - gap;
    const leftSpace = rect.left - gap;
    let width = maxWidth;
    let left = viewportWidth - maxWidth - gap;

    if (rightSpace >= minWidth) {
      width = Math.min(maxWidth, rightSpace - gap);
      left = rect.right + gap;
    } else if (leftSpace >= minWidth) {
      width = Math.min(maxWidth, leftSpace - gap);
      left = rect.left - width - gap;
    } else {
      width = Math.min(420, Math.max(300, rect.width - 32));
      left = rect.left + 16;
    }

    left = Math.max(gap, Math.min(left, viewportWidth - width - gap));
    const estimatedHeight = Math.min(panel.offsetHeight || 620, 620);
    const top = Math.max(
      gap,
      Math.min(
        rect.top - 80,
        viewportHeight - estimatedHeight - gap,
      ),
    );
    panel.style.width = `${width}px`;
    panel.style.left = `${left}px`;
    panel.style.top = `${top}px`;
    panel.style.right = "auto";
    panel.style.maxHeight = `${Math.max(320, viewportHeight - top - gap)}px`;
  }

  function renderEmpty(text) {
    issuesNode.replaceChildren(createElement("div", "qa-empty", text));
  }

  function renderResult(result) {
    state.lastResult = result;
    updateHeader();
    panel.dataset.level = result.highestLevel || "";
    if (result.highestLevel === "A" && !state.embedded) {
      const alertKey = [
        currentStableConversationKey(),
        result.text,
        ...result.issues
          .filter((issue) => issue.level === "A")
          .map((issue) => `${issue.id}:${issue.evidence}`),
      ].join("|");
      if (alertKey !== state.lastAutoAlertKey) {
        state.lastAutoAlertKey = alertKey;
        setCollapsed(false);
      }
    }
    publishPageState();
    window.dispatchEvent(
      new CustomEvent("qa-assistant:result", {
        detail: result,
      }),
    );

    countsNode.replaceChildren();
    for (const level of ["A", "B", "C"]) {
      const count = result.counts[level] || 0;
      if (count > 0) {
        const badge = createElement(
          "span",
          "qa-count",
          `${level} ${count}`,
        );
        badge.dataset.level = level;
        countsNode.appendChild(badge);
      }
    }

    if (!result.text) {
      const count = customerContextMessages().length;
      summaryText.textContent = count
        ? `已读取 ${count} 条顾客消息，等待客服回复`
        : "等待顾客消息或客服输入";
      renderEmpty(
        count
          ? "顾客问题已进入辅助分析，输入客服回复后会检查错别字和答复准确性"
          : "尚未检测到顾客聊天上下文",
      );
      return;
    }

    if (result.issues.length === 0) {
      summaryText.textContent = "已完成检查，当前未命中规则";
      renderEmpty("当前回复未发现需要修改的内容");
      return;
    }

    if (result.action === "block") {
      summaryText.textContent = "发现 A 类红线，请先修改再发送";
    } else if (result.action === "confirm") {
      summaryText.textContent = "发现待核实线索，系统不会直接定责";
    } else {
      summaryText.textContent = "发现表达改进建议，不影响发送";
    }

    issuesNode.replaceChildren();
    for (const issue of result.issues) {
      const item = createElement("section", "qa-issue");
      item.dataset.level = issue.level;

      const head = createElement("div", "qa-issue-head");
      const level = createElement("span", "qa-level", issue.level);
      level.dataset.level = issue.level;
      head.append(level, createElement("span", "qa-issue-name", issue.name));
      if (issue.replacement) {
        const replaceButton = createElement("button", "qa-replace-button", "替换");
        replaceButton.type = "button";
        replaceButton.dataset.action = "replace";
        replaceButton.dataset.source = issue.evidence;
        replaceButton.dataset.replacement = issue.replacement;
        head.appendChild(replaceButton);
      }
      item.appendChild(head);
      item.appendChild(createElement("div", "qa-issue-message", issue.message));
      if (issue.evidence) {
        item.appendChild(
          createElement("div", "qa-evidence", `命中：${issue.evidence}`),
        );
      }
      issuesNode.appendChild(item);
    }
  }

  function analyzeNow() {
    collectConfiguredContext();
    renderCustomerContext();
    if (!state.activeEditor) {
      state.activeEditor = findDraftEditor();
    }
    if (state.activeEditor) {
      attachEditor(state.activeEditor);
    } else {
      autoCollectConversationContext();
    }
    const result = engine.analyze({
      text: readEditorText(state.activeEditor),
      platform: state.site?.platform || "ud",
      game: resolveSelectedGame(),
      previousMessages: state.previousMessages,
      previousReplies: state.previousReplies,
      manualState: state.manualState,
    });
    state.semanticStatus = "checking";
    renderResult(result);
    scheduleSemantic(result);
    positionPanel();
    return result;
  }

  function replaceEditorText(editor, source, replacement) {
    if (!editor || !source) {
      return false;
    }
    if (editor instanceof HTMLTextAreaElement || editor instanceof HTMLInputElement) {
      const start = editor.value.indexOf(source);
      if (start < 0) {
        return false;
      }
      editor.focus();
      editor.setRangeText(replacement, start, start + source.length, "end");
      editor.dispatchEvent(new Event("input", { bubbles: true }));
      return true;
    }

    const walker = document.createTreeWalker(editor, NodeFilter.SHOW_TEXT);
    const nodes = [];
    let fullText = "";
    let node;
    while ((node = walker.nextNode())) {
      nodes.push({
        node,
        start: fullText.length,
        end: fullText.length + node.nodeValue.length,
      });
      fullText += node.nodeValue;
    }

    const sourceStart = fullText.indexOf(source);
    if (sourceStart < 0) {
      return false;
    }
    const sourceEnd = sourceStart + source.length;
    const startEntry = nodes.find(
      (entry) => sourceStart >= entry.start && sourceStart < entry.end,
    );
    const endEntry = nodes.find(
      (entry) => sourceEnd > entry.start && sourceEnd <= entry.end,
    );
    if (!startEntry || !endEntry) {
      return false;
    }

    const range = document.createRange();
    range.setStart(startEntry.node, sourceStart - startEntry.start);
    range.setEnd(endEntry.node, sourceEnd - endEntry.start);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    editor.focus();
    document.execCommand("insertText", false, replacement);
    editor.dispatchEvent(new Event("input", { bubbles: true }));
    return true;
  }

  function analyzeSoon() {
    if (state.compositionActive) {
      return;
    }
    clearTimeout(state.draftReportTimer);
    state.draftReportTimer = null;
    clearTimeout(state.debounceTimer);
    state.debounceTimer = setTimeout(analyzeNow, 360);
  }

  function handleFocus(event) {
    // UDesk/Qiyu contain many internal textareas (service summary, customer
    // note, problem description). Only the configured customer-facing chat
    // editor may become the QC draft.
    const editor = isDraftEditorTarget(event.target);
    if (!editor) {
      return;
    }
    state.activeEditor = editor;
    attachEditor(editor);
    positionPanel();
    analyzeSoon();
  }

  document.addEventListener("focusin", handleFocus, true);
  document.addEventListener("input", (event) => {
    const editor = isDraftEditorTarget(event.target);
    if (editor) {
      state.activeEditor = editor;
      analyzeSoon();
    }
  }, true);
  document.addEventListener("compositionstart", () => {
    state.compositionActive = true;
  }, true);
  document.addEventListener("compositionend", () => {
    state.compositionActive = false;
    analyzeSoon();
  }, true);
  window.addEventListener("resize", positionPanel, { passive: true });
  window.addEventListener("scroll", positionPanel, { passive: true, capture: true });

  function setCollapsed(collapsed) {
    state.collapsed = collapsed;
    panel.dataset.collapsed = String(collapsed);
    collapseButton.textContent = collapsed ? "+" : "−";
    collapseButton.title = collapsed ? "展开" : "收起";
    updateHeader();
    positionPanel();
  }

  collapseButton.addEventListener("click", (event) => {
    event.stopPropagation();
    setCollapsed(!state.collapsed);
  });

  shadow.querySelector(".qa-title").addEventListener("click", () => {
    if (!state.embedded) {
      setCollapsed(!state.collapsed);
    }
  });

  shadow.addEventListener("click", (event) => {
    const button = event.target.closest("[data-action]");
    if (!button) {
      return;
    }
    const action = button.dataset.action;
    if (action === "check") {
      analyzeNow();
    } else if (action === "insert-suggestion") {
      const suggestion = suggestionText.textContent.trim();
      if (suggestion && setEditorTextDirect(state.activeEditor, suggestion)) {
        analyzeSoon();
      }
    } else if (action === "replace") {
      if (
        replaceEditorText(
          state.activeEditor,
          button.dataset.source,
          button.dataset.replacement,
        )
      ) {
        analyzeSoon();
      }
    } else if (action === "mark-sent") {
      const text = readEditorText(state.activeEditor).trim();
      if (text) {
        enqueueSentMessageChecks(
          [{ role: "agent", text }],
          state.previousMessages,
        );
        state.previousReplies.push(text);
        analyzeNow();
      }
    } else if (action === "reset") {
      state.previousReplies = [];
      state.manualState.reportCompleted = false;
      reportedCheckbox.checked = false;
      analyzeNow();
    }
  });

  reportedCheckbox.addEventListener("change", () => {
    state.manualState.reportCompleted = reportedCheckbox.checked;
    analyzeNow();
  });

  async function refreshSiteSettings() {
    state.site = await loadSiteSettings();
    if (!state.site.enabled) {
      host.style.display = "none";
      return;
    }
    host.style.display =
      globalThis.QA_DEPLOYMENT_CONFIG?.hidePagePanel && !state.embedded
        ? "none"
        : "";
    if (!state.embedded) {
      setCollapsed(state.site.displayMode !== "panel");
    }
    updateHeader();
    observeConversationContext();
    refreshCustomerContext();
  }

  window.QA_ASSISTANT = {
    setSite({ platform, game }) {
      state.site = {
        ...(state.site || defaultSiteSettings()),
        enabled: true,
        ...(platform ? { platform } : {}),
        ...(game ? { game } : {}),
      };
      updateHeader();
      return analyzeNow();
    },
    setMessages(messages) {
      state.previousMessages = Array.isArray(messages) ? messages : [];
      return analyzeNow();
    },
    setPreviousReplies(replies) {
      state.previousReplies = Array.isArray(replies) ? replies : [];
      return analyzeNow();
    },
    setReported(reported) {
      state.manualState.reportCompleted = Boolean(reported);
      reportedCheckbox.checked = state.manualState.reportCompleted;
      return analyzeNow();
    },
    setEditorText(text, focusEditor = true, selector = "") {
      const editor = selector
        ? document.querySelector(selector)
        : state.activeEditor ||
          findDraftEditor();
      if (!editor) {
        return null;
      }
      state.activeEditor = editor;
      if (editor instanceof HTMLTextAreaElement || editor instanceof HTMLInputElement) {
        editor.value = String(text || "");
      } else {
        editor.innerText = String(text || "");
      }
      if (focusEditor) {
        editor.focus();
      }
      editor.dispatchEvent(new Event("input", { bubbles: true }));
      return analyzeNow();
    },
    markSent(text) {
      const value = String(text || readEditorText(state.activeEditor)).trim();
      if (value) {
        enqueueSentMessageChecks(
          [{ role: "agent", text: value }],
          state.previousMessages,
        );
        state.previousReplies.push(value);
      }
      return analyzeNow();
    },
    resetSession() {
      state.previousMessages = [];
      state.previousReplies = [];
      state.conversationMemory.resetActive();
      state.lastContextRoot = null;
      state.responseTracker = null;
      state.currentConversationIdentity = "";
      state.manualState.reportCompleted = false;
      reportedCheckbox.checked = false;
      return analyzeNow();
    },
    analyze() {
      return analyzeNow();
    },
    startPicker(role) {
      return startPagePicker(role);
    },
    getContext() {
      return {
        messages: [...state.previousMessages],
        pageProject: state.pageProject,
        autoDetectedGame: state.autoDetectedGame,
      };
    },
    getResult() {
      return state.lastResult;
    },
    getSite() {
      return state.site ? { ...state.site } : null;
    },
  };

  if (globalThis.chrome?.runtime?.onMessage) {
    chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
      if (message?.type === "QA_CONFIG_UPDATE") {
        refreshSiteSettings()
          .then(() => sendResponse({ ok: true }))
          .catch((error) =>
            sendResponse({ ok: false, error: String(error?.message || error) }),
          );
        return true;
      }
      if (message?.type === "QA_DISABLE") {
        host.style.display = "none";
      }
      if (message?.type === "QA_START_PICKER") {
        const started = startPagePicker(message.role);
        chrome.runtime.sendMessage({
          type: "QA_PICKER_STARTED",
          started,
        }).catch(() => {});
      }
      if (message?.type === "QA_GET_STATE") {
        sendResponse({
          ok: true,
          result: state.lastResult,
          wait: currentWait(),
          conversationKey: currentStableConversationKey(),
          conversationIdentity: state.currentConversationIdentity,
          conversationMemoryId: state.responseTracker?.memoryId || "",
          agentIdentity: detectAgentIdentity(),
          pageProfile: state.pageProfile || collectPageProfile(),
          contextSignature: customerContextSignature(),
          site: state.site,
          contextMessageCount: customerContextMessages().length,
          customerMessages: customerContextMessages(),
          customerImages: state.customerImages.map((image) => ({
            ...image,
            ...(state.imageOcrCache.get(image.url_hash) || {}),
          })),
          ruleStatus: state.qcStandardStatus,
          ruleRevision: state.qcStandardRevision,
          modelStatus: state.semanticStatus,
          modelStatusLabel: state.semanticStatusLabel,
        });
      }
      if (message?.type === "QA_ANALYZE_NOW") {
        const result = analyzeNow();
        sendResponse({ ok: Boolean(result), result });
      }
      if (message?.type === "QA_FIX_TYPO") {
        collectConfiguredContext();
        const result = state.lastResult;
        const issue = result?.issues?.find(item =>
          item.id === message.issueId && item.evidence === message.source && item.replacement);
        const valid = issue && state.activeEditor?.isConnected && message.key === currentStableConversationKey()
          && message.signature === customerContextSignature()
          && result.text === message.text && readEditorText(state.activeEditor).trim() === result.text
          && result.text.split(issue.evidence).length === 2;
        const ok = Boolean(valid && replaceEditorText(state.activeEditor, issue.evidence, issue.replacement));
        if (ok) analyzeNow();
        sendResponse({ok});
        return;
      }
      if (message?.type === "QA_INSERT_TEXT") {
        const insertedText = String(message.text || "");
        const inserted = setEditorTextDirect(
          state.activeEditor,
          insertedText,
        );
        sendResponse({ ok: inserted });
        if (inserted) {
          state.lastInsertedSuggestion = {
            text: insertedText,
            insertedAt: Date.now(),
            conversationKey: currentStableConversationKey(),
          };
          analyzeSoon();
        }
      }
    });
  }

  refreshQcStandard(true).catch(() => {});
  setInterval(() => {
    if (!document.hidden) {
      refreshQcStandard(true).catch(() => {});
    }
  }, QC_STANDARD_REFRESH_MS);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) {
      refreshQcStandard(true).catch(() => {});
    }
  });

  if (globalThis.chrome?.storage?.onChanged) {
    chrome.storage.onChanged.addListener((changes, areaName) => {
      if (areaName === "local" && changes["model:global"]) {
        state.modelConfig = changes["model:global"].newValue || null;
        setModelStatus(
          state.modelConfig?.enabled ? "已启用" : "未启用",
          state.modelConfig?.enabled ? "ready" : "disabled",
        );
        analyzeSoon();
      }
    });
  }

  Promise.all([refreshSiteSettings(), loadModelConfig()]).then(() => {
    startAgentHeartbeat();
  });
  setTimeout(() => {
    const active = isEditable(document.activeElement);
    if (active) {
      handleFocus({ target: active });
    } else {
      refreshCustomerContext();
    }
  }, 500);
})();
