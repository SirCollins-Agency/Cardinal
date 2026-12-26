/* Web UI localization checks: run with `node "for Android/tests/web_i18n.test.cjs"`.
   Fails when the English catalog misses a UI string, when a non-Chinese catalog lacks a
   key, or when an error path could show raw Chinese to a non-Chinese interface. */
"use strict";

const assert = require("assert");
const fs = require("fs");
const path = require("path");

const WEB = path.resolve(__dirname, "..", "web_companion");
const STATIC = path.join(WEB, "static");
const CJK = /[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]/;

function loadCatalog(file) {
  const window = {};
  new Function("window", fs.readFileSync(path.join(STATIC, file), "utf8"))(window);
  return Object.values(window).find((value) => value && typeof value === "object") || {};
}

function loadI18n({ languages = ["fr-FR"], preference = "auto", hant, ja, ko } = {}) {
  const window = {
    localStorage: {
      getItem() {
        return JSON.stringify({ language: preference });
      },
    },
    navigator: { languages, language: languages[0] },
    MobileI18nHant: hant,
    MobileI18nJa: ja,
    MobileI18nKo: ko,
  };
  const document = {
    documentElement: {},
    title: "",
    body: null,
    createTreeWalker() {
      return { nextNode() { return null; } };
    },
    querySelectorAll() {
      return [];
    },
  };
  const code = fs.readFileSync(path.join(STATIC, "i18n.js"), "utf8");
  new Function("window", "navigator", "document", code)(window, window.navigator, document);
  return window.MobileI18n;
}

function unescapeSingle(raw) {
  return raw.replace(/\\(['"\\])/g, "$1").replace(/\\n/g, "\n").replace(/\\t/g, "\t");
}

function sourceKeys(file) {
  let source = fs.readFileSync(file, "utf8");
  source = source.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/[^\n]*/g, "$1");
  const keys = [];
  const call = /\bt\(\s*(?:"((?:\\.|[^"\\])*)"|'((?:\\.|[^'\\])*)')/g;
  for (let match; (match = call.exec(source)); ) {
    const key = match[1] !== undefined ? JSON.parse(`"${match[1]}"`) : unescapeSingle(match[2]);
    if (CJK.test(key)) keys.push({ key, line: source.slice(0, match.index).split("\n").length });
  }
  return keys;
}

function markupStrings() {
  const html = fs.readFileSync(path.join(WEB, "index.html"), "utf8");
  const strings = [];
  for (const match of html.matchAll(/>([^<>]+)</g)) {
    const text = match[1].trim();
    if (CJK.test(text)) strings.push({ key: text, where: "index.html text" });
  }
  for (const match of html.matchAll(/\b(?:placeholder|title|aria-label|alt|data-prompt)="([^"]+)"/g)) {
    if (CJK.test(match[1])) strings.push({ key: match[1], where: "index.html attribute" });
  }
  return strings;
}

const i18n = loadI18n();
const en = i18n.catalogs.en;
const ja = loadCatalog("i18n-ja.js");
const ko = loadCatalog("i18n-ko.js");
const hant = loadCatalog("i18n-zh-hant.js");

// 1. Default language for a non-Chinese system locale must be English, never Chinese.
assert.strictEqual(i18n.language, "en");
const importLabel = i18n.t("导入 GGUF 模型");
assert.strictEqual(importLabel, "Import GGUF model");
assert.ok(!CJK.test(importLabel), "English lookup leaked Chinese");

// 2. Every CJK source key used by page scripts and static markup has an English entry.
const missing = [];
for (const file of fs.readdirSync(path.join(STATIC, "app")).filter((name) => name.endsWith(".js")).map((name) => path.join(STATIC, "app", name)).concat([path.join(STATIC, "management.js")])) {
  for (const entry of sourceKeys(file)) {
    if (!Object.prototype.hasOwnProperty.call(en, entry.key)) {
      missing.push(`${path.relative(WEB, file)}:${entry.line}: ${JSON.stringify(entry.key)}`);
    }
  }
}
for (const entry of markupStrings()) {
  if (!Object.prototype.hasOwnProperty.call(en, entry.key)) {
    missing.push(`${entry.where}: ${JSON.stringify(entry.key)}`);
  }
}
assert.deepStrictEqual(missing, [], `Missing English translations:\n${missing.join("\n")}`);

// 3. Every Chinese source string in the English catalog has Japanese, Korean and Traditional
//    Chinese entries, so missing non-English entries never fall back to Simplified Chinese.
for (const [name, catalog] of [["ja", ja], ["ko", ko], ["zh-Hant", hant]]) {
  const absent = Object.keys(en).filter((key) => CJK.test(key) && !Object.prototype.hasOwnProperty.call(catalog, key));
  assert.deepStrictEqual(absent, [], `${name} catalog is missing:\n${absent.join("\n")}`);
}

// 4. A missing non-English translation falls back to English, not Chinese.
const partialJa = loadI18n({ languages: ["ja-JP"], ja: { "导入 GGUF 模型": "GGUF モデルをインポート" }, hant, ko });
assert.strictEqual(partialJa.language, "ja");
assert.strictEqual(partialJa.t("导入 GGUF 模型"), "GGUF モデルをインポート");
const fallback = partialJa.t("新建工作区");
assert.strictEqual(fallback, "New workspace");

// 5. Unknown Chinese bridge/engine errors never reach a non-Chinese UI as Chinese text.
const unknownChinese = "一些尚未翻译的内部错误";
assert.strictEqual(i18n.localizeError(unknownChinese), "Action failed");
const fullHant = loadI18n({ languages: ["zh-TW"], hant, ja, ko });
assert.strictEqual(fullHant.language, "zh-Hant");
assert.strictEqual(fullHant.localizeError(unknownChinese), "操作失敗");
assert.strictEqual(fullHant.localizeError("模型安装记录校验失败"), "模型安裝記錄校驗失敗");
const partialHant = loadI18n({ languages: ["zh-TW"], hant: { "新建工作区": "新增工作區" }, ja, ko });
assert.strictEqual(partialHant.t("导入 GGUF 模型"), "Import GGUF model");

// 6. Known native errors and imported GGUF metadata have readable English labels.
assert.strictEqual(i18n.localizeError("模型文件不完整或不是有效的 GGUF 文件"), "The model file is incomplete or not a valid GGUF file");
assert.strictEqual(i18n.t("用户导入"), "Imported by user");
assert.strictEqual(i18n.t("请查看模型许可"), "See the model license");
assert.strictEqual(i18n.t("导入 GGUF"), "Imported GGUF");

console.log("web i18n checks passed");
