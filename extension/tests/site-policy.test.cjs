const test = require("node:test");
const assert = require("node:assert/strict");

const policy = require("../shared/site-policy.js");
const manifest = require("../manifest.json");

test("只支持 UD 和七鱼两个工作台域名", () => {
  assert.equal(
    policy.getPlatformForUrl("https://boke.udesk.cn/entry/im"),
    "ud",
  );
  assert.equal(
    policy.getPlatformForUrl("https://bokecs.qiyukf.com/chat/"),
    "qiyu",
  );
  assert.equal(policy.isSupportedUrl("https://example.com/chat/"), false);
  assert.equal(policy.isSupportedUrl("https://boke.udesk.cn.example.com/"), false);
  assert.equal(policy.isSupportedUrl("https://chat.bokecs.qiyukf.com/"), false);
});

test("登录页不展示插件", () => {
  assert.equal(
    policy.isSupportedUrl("https://boke.udesk.cn/users/sign_in"),
    false,
  );
  assert.equal(
    policy.isSupportedUrl(
      "https://bokecs.qiyukf.com/login?target=/chat/session/",
    ),
    false,
  );
});

test("默认选择器覆盖已观察到的 UD 与七鱼页面结构", () => {
  const ud = policy.getDefaultSelectors("ud");
  assert.match(ud.conversation, /#logsWrapper/);
  assert.match(ud.customerMessage, /im-log/);
  assert.match(ud.customerMessage, /msg-recv/);
  assert.match(ud.agentMessage, /msg-item/);

  const qiyu = policy.getDefaultSelectors("qiyu");
  assert.match(qiyu.conversation, /msg-list-wrapper/);
  assert.match(qiyu.customerMessage, /msg-left/);
  assert.match(qiyu.agentMessage, /msg-right/);
  assert.match(qiyu.customerMessage, /msg-main/);
  assert.match(qiyu.agentMessage, /:not\(:has\(\.msg-main\)\)/);
});

test("manifest 只声明两个业务域名且没有全站可选权限", () => {
  assert.deepEqual(manifest.content_scripts[0].matches, [
    "https://boke.udesk.cn/*",
    "https://bokecs.qiyukf.com/*",
  ]);
  assert.equal(manifest.host_permissions.includes("https://*/*"), false);
  assert.ok(manifest.host_permissions.includes("https://*.udesk.cn/*"));
  assert.ok(manifest.host_permissions.includes("https://*.qiyukf.net/*"));
  assert.equal(manifest.optional_host_permissions, undefined);
});
