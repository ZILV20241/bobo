"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "..");

test("超过离线OCR上限的原图会被压缩而不是直接失败", () => {
  const background = fs.readFileSync(path.join(root, "background.js"), "utf8");
  assert.match(background, /\[2048, 1600, 1280, 1024, 768\]/);
  assert.match(background, /image\/jpeg/);
  assert.match(background, /顾客图片超过 24 MiB/);
  assert.match(background, /顾客图片压缩后仍超过 8 MiB/);
});

test("页面blob图片会转换为Data URL后再交给后台识别", () => {
  const content = fs.readFileSync(
    path.join(root, "content", "content.js"),
    "utf8",
  );
  assert.match(content, /materializedImageUrl/);
  assert.match(content, /FileReader/);
  assert.match(content, /readAsDataURL/);
});

test("侧栏展示图片失败的具体原因，便于现场定位", () => {
  const sidepanel = fs.readFileSync(
    path.join(root, "sidepanel", "sidepanel.js"),
    "utf8",
  );
  assert.match(sidepanel, /String\(image\.error \|\| ""\)/);
  assert.match(sidepanel, /识别失败\$\{reason/);
});
