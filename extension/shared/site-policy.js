(function initQASitePolicy() {
  "use strict";

  const SITES = Object.freeze([
    Object.freeze({
      origin: "https://boke.udesk.cn",
      platform: "ud",
      label: "UD",
    }),
    Object.freeze({
      origin: "https://bokecs.qiyukf.com",
      platform: "qiyu",
      label: "七鱼",
    }),
  ]);

  const SITE_BY_ORIGIN = new Map(SITES.map((site) => [site.origin, site]));
  const LOGIN_PATHS = [
    /^\/login(?:\/|$)/i,
    /^\/users\/sign_in(?:\/|$)/i,
    /^\/sign_in(?:\/|$)/i,
  ];

  const DEFAULT_SELECTORS = Object.freeze({
    qiyu: Object.freeze({
      conversation:
        ".msg-list-wrapper, #SessionHistoryContent, .m-ct-message",
      customerMessage:
        ".msg.msg-left:not(.msg-sys):not(.msg-sessionId):not(.msg-receiptkefuinfo) .msg-main, .msg.msg-left:not(.msg-sys):not(.msg-sessionId):not(.msg-receiptkefuinfo):not(:has(.msg-main))",
      agentMessage:
        ".msg.msg-right:not(.msg-sys):not(.msg-sessionId):not(.msg-receiptkefuinfo) .msg-main, .msg.msg-right:not(.msg-sys):not(.msg-sessionId):not(.msg-receiptkefuinfo):not(:has(.msg-main)), .msg.msg-self:not(.msg-sys):not(.msg-sessionId):not(.msg-receiptkefuinfo):not(:has(.msg-main))",
      editor:
        "[data-test='editor'] [contenteditable='true'], .chat-editor [contenteditable='true'], .m-editor [contenteditable='true'], [class*='editor'] [contenteditable='true']",
      projectField: "",
    }),
    ud: Object.freeze({
      conversation: "#logsWrapper",
      customerMessage:
        "#logsWrapper [id^='im-log-'] .msg-item.msg-recv:not(.msg-info), #logsWrapper .msg-recv:not(.msg-info), .msg-item.msg-recv:not(.msg-info)",
      agentMessage:
        "#logsWrapper [id^='im-log-'] .msg-item:not(.msg-recv):not(.msg-info), #logsWrapper .msg-send:not(.msg-info), .msg-item:not(.msg-recv):not(.msg-info)",
      editor: "#im-input-textarea, .im-input-textarea textarea, .chat-input textarea",
      projectField: "",
    }),
  });

  function parseUrl(value) {
    try {
      return new URL(value instanceof URL ? value.href : String(value));
    } catch {
      return null;
    }
  }

  function isLoginUrl(value) {
    const parsed = parseUrl(value);
    if (!parsed) {
      return false;
    }
    return LOGIN_PATHS.some((pattern) => pattern.test(parsed.pathname));
  }

  function getSiteForUrl(value) {
    const parsed = parseUrl(value);
    if (!parsed) {
      return null;
    }
    return SITE_BY_ORIGIN.get(parsed.origin) || null;
  }

  function isSupportedUrl(value) {
    const site = getSiteForUrl(value);
    return Boolean(site) && !isLoginUrl(value);
  }

  function getPlatformForUrl(value) {
    return getSiteForUrl(value)?.platform || "";
  }

  function getDefaultSelectors(platform) {
    return { ...(DEFAULT_SELECTORS[platform] || DEFAULT_SELECTORS.ud) };
  }

  const api = {
    sites: SITES,
    isLoginUrl,
    isSupportedUrl,
    getSiteForUrl,
    getPlatformForUrl,
    getDefaultSelectors,
  };

  globalThis.QASitePolicy = api;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
})();
