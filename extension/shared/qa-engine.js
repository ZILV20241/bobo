(function initQAEngine(root) {
  "use strict";

  const LEVEL_RANK = { C: 1, B: 2, A: 3 };
  const ROLE_CUSTOMER = new Set(["customer", "user", "player", "客户", "玩家"]);
  const SEMANTIC_STANDARD_RULES = {
    typo: "服务能力-15",
    wording: "服务能力-15",
    "term-mismatch": "服务能力-15",
    "intent-mismatch": "服务能力-12",
    "duplicate-guidance": "服务能力-18",
    "missing-fact": "服务能力-10",
    "empathy-missing": "服务能力-8",
    overpromise: "业务能力-18",
    "risk-stance": "业务能力-12",
    "personalized-service": "服务能力-17",
    "fact-conflict": "服务能力-12",
  };

  function normalizeText(value) {
    return String(value || "")
      .replace(/\r/g, "")
      .replace(/[ \t]+/g, " ")
      .replace(/[。！？!?，,；;：:\s]+/g, "")
      .trim();
  }

  function unique(items) {
    return [...new Set(items)];
  }

  function includesAny(text, terms) {
    return terms.find((term) => text.includes(term)) || null;
  }

  function actionForLevel(level) {
    if (level === "A") return "block";
    if (level === "B") return "confirm";
    return "suggest";
  }

  function singleStandardLevel(value) {
    const matched = String(value || "")
      .trim()
      .toUpperCase()
      .match(/^([ABC])(?:类)?$/);
    return matched ? matched[1] : null;
  }

  function attitudeStandardRuleId(rule) {
    const label = `${rule.category || ""} ${rule.pattern || ""}`;
    if (/称呼|大姐|大哥|车手|少侠/.test(label)) return "服务能力-15";
    if (/指责|责怪|怪你自己|自身/.test(label)) return "服务能力-6";
    if (/阴阳|暗讽/.test(label)) return "服务能力-7";
    if (/不耐烦|反问|质问/.test(label)) return "服务能力-4";
    if (/傲慢|投诉也没用/.test(label)) return "服务能力-5";
    return "服务能力-2";
  }

  function redlineStandardRuleId(rule) {
    const name = String(rule.name || "");
    if (name.includes("暴力")) return "红线-3";
    if (name.includes("毒品")) return "红线-4";
    if (name.includes("性别")) return "红线-6";
    if (name.includes("年龄")) return "红线-9";
    if (name.includes("残障")) return "红线-10";
    if (name.includes("消费")) return "红线-11";
    if (name.includes("社交")) return "红线-24";
    if (name.includes("竞品")) return "红线-22";
    if (name.includes("法律")) return "红线-20";
    return null;
  }

  function redlineTermStandardRuleId(term) {
    if (/涉黄|色情|裸聊/.test(term)) return "红线-2";
    if (/血腥|暴力/.test(term)) return "红线-3";
    if (/政治|领导人/.test(term)) return "红线-5";
    if (/民族|宗教/.test(term)) return "红线-8";
    return null;
  }

  function lastCustomerMessage(previousMessages) {
    for (let index = previousMessages.length - 1; index >= 0; index -= 1) {
      const message = previousMessages[index];
      if (ROLE_CUSTOMER.has(String(message.role || "").toLowerCase())) {
        return String(message.text || "");
      }
    }
    return "";
  }

  function recentCustomerMessages(previousMessages, limit = 6) {
    return previousMessages
      .filter((message) =>
        ROLE_CUSTOMER.has(String(message.role || "").toLowerCase()),
      )
      .map((message) => String(message.text || "").trim())
      .filter(Boolean)
      .slice(-limit);
  }

  function globalPattern(pattern) {
    if (pattern instanceof RegExp) {
      const flags = pattern.flags.includes("g") ? pattern.flags : `${pattern.flags}g`;
      return new RegExp(pattern.source, flags);
    }
    return new RegExp(String(pattern || ""), "g");
  }

  function sentenceFor(text, start, end) {
    const left = Math.max(
      text.lastIndexOf("。", start - 1),
      text.lastIndexOf("！", start - 1),
      text.lastIndexOf("？", start - 1),
      text.lastIndexOf("\n", start - 1),
    );
    const candidates = ["。", "！", "？", "\n"]
      .map((marker) => text.indexOf(marker, end))
      .filter((index) => index >= 0);
    const right = candidates.length ? Math.min(...candidates) + 1 : text.length;
    return text.slice(left + 1, right).trim();
  }

  function isNegatedMatch(text, start, phrase) {
    const before = text.slice(Math.max(0, start - 10), start);
    const compactPhrase = String(phrase || "").replace(/\s+/g, "");
    if (
      /(?:不是|并非|并不|没有|没|未|别|不要|不用|无需|不需要|不打算|不准备|并没有|从没|从未|否认|排除|谁说|哪里说|怎么能说).{0,6}$/.test(
        before,
      )
    ) {
      return true;
    }
    return /(?:不是|并非|并没有|没有|没说要|没有说|无|不存在|未|从没|从未|不需要|不用|别).{0,5}(?:未成年|孩子|小孩|充值|消费|付款|退款|投诉|举报|报警|起诉|赌博|下注|买号|卖号|租号)/.test(
      compactPhrase,
    );
  }

  function findIntentEvidence(text, patterns, options = {}) {
    for (const pattern of Array.isArray(patterns) ? patterns : []) {
      const expression = globalPattern(pattern);
      for (const match of String(text || "").matchAll(expression)) {
        const phrase = String(match[0] || "").trim();
        if (!phrase || isNegatedMatch(text, match.index || 0, phrase)) {
          continue;
        }
        if (
          typeof options.reject === "function" &&
          options.reject(phrase, sentenceFor(text, match.index || 0, (match.index || 0) + phrase.length))
        ) {
          continue;
        }
        return {
          phrase,
          matched: String(options.evidence || phrase).slice(0, 80),
        };
      }
    }
    return null;
  }

  function detectGame(config, text, previousMessages) {
    const corpus = [
      text,
      ...previousMessages.map((message) => String(message.text || "")),
    ].join("\n");
    const scores = Object.entries(config.games).map(([gameId, game]) => ({
      gameId,
      score: game.detectionTerms.reduce(
        (total, term) => total + (corpus.includes(term) ? (term === game.label ? 5 : 2) : 0),
        0,
      ),
    }));
    scores.sort((left, right) => right.score - left.score);
    if (!scores.length || scores[0].score === 0) {
      return { gameId: "auto", label: "自动（未识别）", ambiguous: true };
    }
    const tied = scores.filter((item) => item.score === scores[0].score);
    if (tied.length > 1) {
      return { gameId: "auto", label: "自动（两款词库）", ambiguous: true };
    }
    const selected = config.games[scores[0].gameId];
    return {
      gameId: scores[0].gameId,
      label: selected.label,
      ambiguous: false,
    };
  }

  function ticketLinkAllowed(text, start, end) {
    const windowText = text.slice(Math.max(0, start - 30), Math.min(text.length, end + 30));
    return /工单|ticket|work.?order/i.test(windowText);
  }

  class QAEngine {
    constructor(config, standard = null) {
      if (!config || !config.games || !config.rules) {
        throw new Error("QA_CONFIG is missing or invalid.");
      }
      this.config = config;
      this.standardRules = new Map();
      this.standardSignature = "";
      this.standardRevision = "";
      this.standardUpdatedAt = "";
      this.setQcStandard(standard);
    }

    setQcStandard(standard, options = {}) {
      const source = Array.isArray(standard)
        ? standard
        : standard && typeof standard === "object" && standard.sheets
          ? Object.values(standard.sheets).flatMap((sheet) =>
              Array.isArray(sheet?.rules) ? sheet.rules : [],
            )
          : [];
      const entries = source
        .filter((rule) => rule && String(rule.id || "").trim())
        .map((rule) => [
          String(rule.id).trim(),
          {
            id: String(rule.id).trim(),
            enabled: rule.enabled !== false,
            level: String(rule.level || "").trim(),
            item: String(rule.item || rule.section || "").trim(),
            details: String(rule.details || "").trim(),
            rule: String(rule.rule || "").trim(),
            exemption: String(rule.exemption || "").trim(),
          },
        ]);
      const signature = JSON.stringify(entries);
      const changed = signature !== this.standardSignature;
      this.standardRules = new Map(entries);
      this.standardSignature = signature;
      this.standardRevision =
        String(options.revision || standard?.revision || "").trim();
      this.standardUpdatedAt =
        String(options.updatedAt || standard?.updated_at || standard?.version || "").trim();
      return changed;
    }

    applyStandardPolicy(issue, fallbackRuleId = "") {
      const semanticRule = String(issue?.rule || "").trim();
      const semanticIdMatch = String(issue?.id || "").match(/^semantic:([^:]+):/);
      const standardRuleId =
        issue?.standard_rule_id ||
        fallbackRuleId ||
        SEMANTIC_STANDARD_RULES[semanticRule] ||
        SEMANTIC_STANDARD_RULES[semanticIdMatch?.[1]] ||
        "";
      const standardRule = standardRuleId
        ? this.standardRules.get(standardRuleId)
        : null;
      if (standardRule && standardRule.enabled === false) {
        return null;
      }
      const level =
        singleStandardLevel(standardRule?.level) ||
        (["A", "B", "C"].includes(issue?.level) ? issue.level : "C");
      const next = {
        confidence: 0.9,
        ...issue,
        level,
        action:
          issue?.action && !singleStandardLevel(standardRule?.level)
            ? issue.action
            : actionForLevel(level),
      };
      delete next.standardRuleId;
      if (standardRuleId) {
        next.standard_rule_id = standardRuleId;
      }
      if (standardRule) {
        next.standard_rule_name = standardRule.item;
        next.standard_rule_exemption = standardRule.exemption;
        next.standard_revision = this.standardRevision;
      }
      return next;
    }

    applyStandardRules(issues) {
      return (Array.isArray(issues) ? issues : [])
        .map((issue) => this.applyStandardPolicy(issue))
        .filter(Boolean)
        .sort(
          (left, right) =>
            LEVEL_RANK[right.level] - LEVEL_RANK[left.level] ||
            String(left.category || "").localeCompare(
              String(right.category || ""),
              "zh-CN",
            ),
        );
    }

    analyze(input) {
      const text = String(input.text || "").trim();
      const previousMessages = Array.isArray(input.previousMessages)
        ? input.previousMessages
        : [];
      const previousReplies = Array.isArray(input.previousReplies)
        ? input.previousReplies
        : [];
      const manualState = input.manualState || {};
      const platformId =
        this.config.platforms[input.platform] ? input.platform : "ud";
      const platform = this.config.platforms[platformId];
      const requestedGame = input.game || "auto";
      const detectedGame =
        requestedGame === "auto"
          ? detectGame(this.config, text, previousMessages)
          : {
              gameId: requestedGame,
              label: this.config.games[requestedGame]?.label || requestedGame,
              ambiguous: false,
            };

      const gameIds =
        detectedGame.gameId === "auto"
          ? Object.keys(this.config.games)
          : [detectedGame.gameId];
      const issues = [];
      const addIssue = (issue, standardRuleId = "") => {
        const governed = this.applyStandardPolicy(issue, standardRuleId);
        if (!governed) {
          return;
        }
        const existing = issues.find(
          (candidate) =>
            candidate.id === governed.id &&
            candidate.evidence === governed.evidence &&
            candidate.level === governed.level,
        );
        if (!existing) {
          issues.push(governed);
        }
      };

      const customerText = lastCustomerMessage(previousMessages);
      // Risk and complaint rules are about what the customer said. Agent
      // messages, the draft and pages from an older conversation must never
      // become evidence against the current customer.
      const recentCustomerTexts = recentCustomerMessages(previousMessages, 6);
      const contextText = [
        text,
        ...previousMessages.map((message) => String(message.text || "")),
      ].join("\n");

      for (const rule of this.config.rules.forbiddenTerms) {
        if (rule.contexts && !rule.contexts.includes(input.context || "")) {
          continue;
        }
        if (
          rule.exception === "remoteQQ" &&
          /远程协助|远程操作|远程处理/.test(contextText)
        ) {
          continue;
        }
        if (text.includes(rule.term)) {
          addIssue({
            id: `forbidden:${rule.term}`,
            name: "禁用词",
            category: "禁用词/极限词",
            level: rule.level,
            action: rule.action,
            evidence: rule.term,
            message: rule.message,
          }, "服务能力-13");
        }
      }

      if (platformId === "qiyu") {
        const linkPattern = /(?:https?:\/\/|www\.)[^\s，。；]+/gi;
        for (const match of text.matchAll(linkPattern)) {
          const start = match.index || 0;
          const end = start + match[0].length;
          if (!ticketLinkAllowed(text, start, end)) {
            addIssue({
              id: "qiyu:external-link",
              name: "七鱼外部链接",
              category: "禁用词/极限词",
              level: "A",
              action: "block",
              evidence: match[0],
              message: "七鱼平台不得发送除工单链接以外的链接。",
            }, "服务能力-13");
          }
        }
      }

      for (const term of this.config.rules.extremeTerms) {
        let extremeMatched = text.includes(term);
        if (extremeMatched && /^(?:肯定|一定)$/.test(term)) {
          const matches = [...text.matchAll(new RegExp(term, "g"))];
          const allEncouraging =
            matches.length > 0 &&
            matches.every((match) => {
              const start = match.index || 0;
              const sentence = sentenceFor(
                text,
                start,
                start + String(match[0] || "").length,
              );
              return /理解|不好受|失望|别担心|别着急|别灰心|加油|好运|努力|支持|抱歉|困扰|不开心|难过|不好的感受|无奈|愧疚|心情|感受|不痛快|辛苦|可惜|心疼|委屈/.test(
                sentence,
              );
            });
          extremeMatched = !allEncouraging;
        }
        if (extremeMatched) {
          addIssue({
            id: `extreme:${term}`,
            name: "极限词",
            category: "禁用词/极限词",
            level: "C",
            action: "suggest",
            evidence: term,
            message: `C类极限词：“${term}”容易造成误导，请改为客观表述。`,
          }, "服务能力-14");
        }
      }

      for (const rule of this.config.rules.attitudePatterns) {
        const briefReply = [...text].length <= 24;
        const hasAction = /核实|查询|反馈|处理|协助|提交|记录|工单/.test(text);
        if (
          text.includes(rule.pattern) &&
          (!rule.onlyBrief || (briefReply && !hasAction))
        ) {
          addIssue({
            id: `attitude:${rule.pattern}`,
            name: rule.category,
            category: "服务态度",
            level: rule.level,
            evidence: rule.pattern,
            message: rule.message,
          }, attitudeStandardRuleId(rule));
        }
      }

      if (/^[嗯哦啊哈好。！!\s]+$/.test(text) && /嗯|哦/.test(text)) {
        addIssue({
          id: "attitude:single-word",
          name: "单字敷衍",
          category: "服务态度",
          level: "C",
          evidence: text,
          message: "C类提醒：不要只回复“嗯、哦”等单字或单一表情。",
        }, "服务能力-3");
      }
      if (/^[\p{Extended_Pictographic}\uFE0F\u200D\s]+$/u.test(text)) {
        addIssue({
          id: "attitude:emoji-only",
          name: "单表情敷衍",
          category: "服务态度",
          level: "C",
          evidence: text,
          message: "C类提醒：不能仅发送一个表情包回复，需说明处理动作。",
        }, "服务能力-3");
      }

      const negativeTrigger = includesAny(
        customerText,
        this.config.rules.empathy.customerNegativeTerms,
      );
      const hasEmpathy =
        Boolean(includesAny(text, this.config.rules.empathy.empathyCues)) ||
        /理解|抱歉|对不起|感受|心情|不好受|心疼|愧疚|难受|委屈|不痛快|可惜|添麻烦|冒犯/.test(
          text,
        );
      if (negativeTrigger && !hasEmpathy) {
        const severeNegative = /投诉|报警|消协|12315|媒体|退款/.test(customerText);
        addIssue({
          id: "empathy:missing",
          name: "无安抚",
          category: "无安抚",
          level: severeNegative ? "B" : "C",
          evidence: negativeTrigger,
          message: this.config.rules.empathy.message,
          confidence: 0.82,
        }, "服务能力-8");
      }

      for (const scenario of this.config.rules.riskScenarios) {
        let trigger = null;
        for (const customerMessage of recentCustomerTexts) {
          trigger = findIntentEvidence(
            customerMessage,
            scenario.intentPatterns || [],
          );
          if (trigger) {
            break;
          }
        }
        if (trigger && !includesAny(text, scenario.responseCues)) {
          addIssue({
            id: `risk:${scenario.id}`,
            name: "风险场景",
            category: "风险与信息安全",
            level: "A",
            action: "block",
            evidence: trigger.matched,
            message: scenario.message,
            confidence: 0.88,
          }, "业务能力-12");
        }
      }

      let complaintTrigger = null;
      for (const customerMessage of recentCustomerTexts) {
        complaintTrigger = findIntentEvidence(
          customerMessage,
          this.config.rules.complaintPatterns || [],
          {
            evidence: "投诉/外部维权",
            reject: (phrase, sentence) =>
              (this.config.rules.complaintExemptPatterns || []).some(
                (pattern) => globalPattern(pattern).test(sentence),
              ),
          },
        );
        if (complaintTrigger) {
          break;
        }
      }
      if (complaintTrigger && !manualState.reportCompleted) {
        addIssue({
          id: "complaint:report",
          name: "投诉报备确认",
          category: "未报备",
          level: "B",
          action: "confirm",
          evidence: complaintTrigger.matched,
          message: "客户提及投诉、举报或外部维权。发送前请确认已完成内部报备。",
          confidence: 0.85,
        }, "业务能力-15");
      }

      for (const term of this.config.rules.infoLeakTerms) {
        if (text.includes(term)) {
          addIssue({
            id: `info-leak:${term}`,
            name: "信息泄露",
            category: "风险与信息安全",
            level: "A",
            action: "block",
            evidence: term,
            message: "疑似泄露内部信息。请删除内部截图、流程、员工或项目信息。",
        }, "业务能力-13");
        }
      }

      for (const rule of this.config.rules.redlinePatterns || []) {
        let match = null;
        try {
          match = text.match(new RegExp(rule.pattern, "i"));
        } catch {
          match = null;
        }
        if (match) {
          addIssue({
            id: `redline:${rule.name}:${match[0]}`,
            name: rule.name,
            category: "红线",
            level: "A",
            action: "block",
            evidence: match[0],
            message: rule.message,
            confidence: 0.96,
          }, redlineStandardRuleId(rule));
        }
      }
      for (const term of this.config.rules.redlineFileTerms || []) {
        if (text.includes(term)) {
          addIssue({
            id: `redline:file-term:${term}`,
            name: "红线内容",
            category: "红线",
            level: "A",
            action: "block",
            evidence: term,
            message: `A类红线：回复中出现高风险内容“${term}”，请确认是否符合质检标准。`,
            confidence: 0.88,
        }, redlineTermStandardRuleId(term));
        }
      }

      for (const phrase of this.config.rules.overpromiseTerms) {
        if (text.includes(phrase)) {
          addIssue({
            id: `overpromise:${phrase}`,
            name: "过度承诺",
            category: "反馈与解答质量",
            level: "B",
            action: "confirm",
            evidence: phrase,
            message: `“${phrase}”可能构成无法兑现的承诺，请改为以实际处理结果为准。`,
            confidence: 0.86,
        }, "业务能力-18");
        }
      }

      const normalizedReply = normalizeText(text);
      if (normalizedReply) {
        const repeatCount = previousReplies.filter(
          (reply) => normalizeText(reply) === normalizedReply,
        ).length;
        if (repeatCount >= 2) {
          addIssue({
            id: "repeat:multiple",
            name: "重复话术",
            category: "个性服务缺失",
            level: "B",
            action: "confirm",
            evidence: text,
            message: "相同话术已多次出现，当前回复可能被判定为模板式服务。",
            confidence: 1,
          }, "服务能力-18");
        } else if (repeatCount === 1) {
          addIssue({
            id: "repeat:once",
            name: "重复话术",
            category: "个性服务缺失",
            level: "C",
            action: "suggest",
            evidence: text,
            message: "该话术已出现过，请根据用户当前问题做针对性回复。",
            confidence: 1,
          }, "服务能力-18");
        }
      }

      for (const gameId of gameIds) {
        const game = this.config.games[gameId];
        for (const typo of game.typos) {
          if (text.includes(typo.wrong)) {
            addIssue({
              id: `typo:${gameId}:${typo.wrong}`,
              name: "疑似错别字/术语错误",
              category: "表述不清",
              level: "C",
              action: "suggest",
              evidence: typo.wrong,
              replacement: typo.right,
              message: `建议将“${typo.wrong}”改为“${typo.right}”。`,
              confidence: 0.96,
            }, "服务能力-15");
          }
        }
      }

      issues.sort(
        (left, right) =>
          LEVEL_RANK[right.level] - LEVEL_RANK[left.level] ||
          left.category.localeCompare(right.category, "zh-CN"),
      );

      const highestLevel = issues[0]?.level || null;
      return {
        text,
        platform: {
          id: platformId,
          ...platform,
        },
        game: {
          ...detectedGame,
          activeGameIds: unique(gameIds),
        },
        issues,
        counts: {
          A: issues.filter((issue) => issue.level === "A").length,
          B: issues.filter((issue) => issue.level === "B").length,
          C: issues.filter((issue) => issue.level === "C").length,
        },
        highestLevel,
        action:
          highestLevel === "A"
            ? "block"
            : highestLevel === "B"
              ? "confirm"
              : highestLevel === "C"
                ? "suggest"
                : "pass",
      };
    }
  }

  const api = {
    QAEngine,
    normalizeText,
    detectGame,
    recentCustomerMessages,
    isNegatedMatch,
    findIntentEvidence,
  };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  root.QAEngine = api;
})(globalThis);
