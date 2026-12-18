(function publishQAAgentIdentity() {
  "use strict";

  let attempts = 0;

  function readIdentity() {
    const host = location.hostname;
    const qiyuUser = globalThis.setting?.user || {};
    const udeskUser = globalThis.UDD?.user || {};

    if (/bokecs\.qiyukf\.com$/i.test(host)) {
      return {
        name: qiyuUser.realname || qiyuUser.nickname || qiyuUser.username || "",
        id: qiyuUser.id || qiyuUser.user_id || "",
      };
    }
    if (/boke\.udesk\.cn$/i.test(host)) {
      return {
        name: udeskUser.nick_name || udeskUser.real_name || udeskUser.username || "",
        id: udeskUser.id || udeskUser.user_id || "",
      };
    }
    return { name: "", id: "" };
  }

  function publish() {
    const identity = readIdentity();
    if (!identity.name && attempts < 20) {
      attempts += 1;
      setTimeout(publish, 500);
      return;
    }
    const root = document.documentElement;
    if (identity.name) {
      root.dataset.qaAgentName = String(identity.name).trim();
    }
    if (identity.id) {
      root.dataset.qaAgentId = String(identity.id).trim();
    }
  }

  if (document.documentElement) {
    publish();
  } else {
    document.addEventListener("DOMContentLoaded", publish, { once: true });
  }
})();
