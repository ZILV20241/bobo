(function initQAMessageText(root) {
  "use strict";

  // Video.js and similar players render accessibility/state text that is often
  // hidden visually but still returned by textContent or by detached innerText.
  // These markers are deliberately case-sensitive to avoid cutting normal chat.
  const PLAYER_MARKERS = [
    /Video\s+Player\s+is\s+loading\.?/,
    /Play\s+VideoLoaded:/,
    /This\s+is\s+a\s+modal\s+window\.?/,
    /Beginning\s+of\s+dialog\s+window\.?/,
    /Loaded:\s*\d+(?:\.\d+)?%/,
  ];

  function stripMediaPlayerText(value) {
    let text = String(value || "");
    let cutAt = -1;
    for (const pattern of PLAYER_MARKERS) {
      const match = pattern.exec(text);
      if (match && (cutAt < 0 || match.index < cutAt)) {
        cutAt = match.index;
      }
    }
    if (cutAt >= 0) {
      text = text.slice(0, cutAt);
    }
    return text;
  }

  function sanitizeMessageText(value) {
    return stripMediaPlayerText(
      String(value || "")
        .replace(/[\u200b-\u200d\u2060\ufeff]/gi, "")
        .replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/g, ""),
    )
      .replace(/\s+/g, " ")
      .trim();
  }

  function isSystemGeneratedMessage(value) {
    const compact = sanitizeMessageText(value).replace(/\s+/g, "");
    if (!compact) {
      return false;
    }
    return (
      /^系统(?:发送|消息|提示|通知|提醒|公告|由于|检测|将|已|[：:])/.test(compact) ||
      /系统将在.{0,4}分钟后关闭(?:该)?(?:对话|会话)/.test(compact) ||
      /客户超时未响应系统关闭对话/.test(compact) ||
      /^对话开始/.test(compact) ||
      /^(?:小助手|系统助手).{0,12}(?:您好|欢迎|请问)/.test(compact) ||
      /欢迎(?:咨询|使用|光临)/.test(compact)
    );
  }

  const api = {
    PLAYER_MARKERS,
    stripMediaPlayerText,
    sanitizeMessageText,
    isSystemGeneratedMessage,
  };
  root.QAMessageText = api;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
})(globalThis);
