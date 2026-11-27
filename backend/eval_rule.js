/* 规则引擎基线评测：在固定日期 2026-11-21 下跑 cases.json，给出可复现的准确率。
   用法：node eval_rule.js  （在 workbench_build/backend 目录下执行，或传 index.html 路径作为第 1 参数） */
const fs = require("fs");
const path = require("path");

const root = path.resolve(__dirname, "..");
const htmlPath = process.argv[2] || path.join(root, "frontend", "index.html");
const cases = JSON.parse(fs.readFileSync(path.join(__dirname, "cases.json"), "utf8"));

const RealDate = Date;
const FIXED = new RealDate(2026, 10, 21, 12, 0, 0);
function MockDate() {
  const a = arguments;
  if (a.length === 0) return FIXED;
  return new RealDate(...Array.from(a));
}
MockDate.prototype = RealDate.prototype;
MockDate.now = () => FIXED.getTime();
MockDate.parse = RealDate.parse;
MockDate.UTC = RealDate.UTC;
global.Date = MockDate;

const html = fs.readFileSync(htmlPath, "utf8");
const script = (html.match(/<script[^>]*>([\s\S]*?)<\/script>/g) || [])
  .map(b => b.replace(/^<script[^>]*>/, "").replace(/<\/script>$/, ""))
  .sort((a, b) => b.length - a.length)[0] || "";

function makeEl(id) {
  return {
    id, value: "", textContent: "", innerHTML: "", hidden: false, className: "",
    disabled: false, _children: [], _attrs: {},
    addEventListener() {}, focus() {}, click() {}, remove() {},
    appendChild(f) { this._children.push(f); },
    getAttribute(k) { return this._attrs[k] === undefined ? null : this._attrs[k]; },
    setAttribute(k, v) { this._attrs[k] = v; },
    removeAttribute(k) { delete this._attrs[k]; },
    querySelectorAll() { return []; },
    hasChildNodes() { return this._children.length > 0; }
  };
}
const els = new Map();
const byId = id => { if (!els.has(id)) els.set(id, makeEl(id)); return els.get(id); };
const document = {
  readyState: "complete", getElementById: byId, querySelectorAll: () => [],
  createElement: () => makeEl(""), addEventListener() {},
  createRange: () => ({ createContextualFragment: h => ({ _html: h }) }),
  body: { appendChild() {}, removeChild() {} }
};
const store = {};
const localStorage = {
  getItem: k => (k in store ? store[k] : null),
  setItem: (k, v) => { store[k] = String(v); },
  removeItem: k => { delete store[k]; }
};
const window = {
  __SMART_PAGE__: {
    database: {
      query: () => Promise.resolve({ results: [], hasMore: false, nextCursor: null }),
      addRecord: () => Promise.resolve({ id: "mock" }),
      updateRecord: () => Promise.resolve({ id: "mock" }),
      deleteRecord: () => Promise.resolve({})
    }
  },
  addEventListener() {}
};

let api;
try {
  api = new Function("window", "document", "localStorage", "console",
    script + "\nreturn {chatParse:chatParse, todayStr:todayStr};")(window, document, localStorage, console);
} catch (e) {
  console.error("加载前端脚本失败:", e.message);
  process.exit(2);
}

const eq = (a, b) => {
  if (a === b) return true;
  if (a === undefined || a === null || b === undefined || b === null) return false;
  if (typeof a === "number" && typeof b === "number") return Math.abs(a - b) < 0.01;
  return String(a).trim() === String(b).trim();
};

let kindOk = 0, fieldOk = 0, fieldTotal = 0, fullyOk = 0;
const byGroup = {};
const misses = [];
for (const c of cases) {
  const d = api.chatParse(c.text, null);
  const gotKind = d.kind || null;
  const kOk = gotKind === c.expected_kind;
  if (kOk) kindOk++;
  let fOk = 0, fTotal = 0;
  for (const [k, v] of Object.entries(c.expected_fields || {})) {
    fTotal++; fieldTotal++;
    if (eq(d.fields && d.fields[k], v)) { fOk++; fieldOk++; }
  }
  const ok = kOk && fOk === fTotal;
  if (ok) fullyOk++;
  const g = byGroup[c.group] || (byGroup[c.group] = { n: 0, kind: 0, full: 0 });
  g.n++; if (kOk) g.kind++; if (ok) g.full++;
  if (!ok) misses.push({ id: c.id, text: c.text, want: c.expected_kind, got: gotKind, wantF: c.expected_fields, gotF: d.fields });
}

console.log("规则引擎基线评测（固定日期 2026-11-21）");
console.log("样本数:", cases.length);
console.log("板块分类准确率:", (kindOk / cases.length * 100).toFixed(1) + "%", `(${kindOk}/${cases.length})`);
console.log("字段准确率:", (fieldOk / fieldTotal * 100).toFixed(1) + "%", `(${fieldOk}/${fieldTotal})`);
console.log("整条完全正确率:", (fullyOk / cases.length * 100).toFixed(1) + "%", `(${fullyOk}/${cases.length})`);
console.log("分组:");
for (const [g, v] of Object.entries(byGroup)) {
  console.log(`  ${g.padEnd(10)} n=${String(v.n).padStart(2)}  分类=${(v.kind / v.n * 100).toFixed(0)}%  全对=${(v.full / v.n * 100).toFixed(0)}%`);
}
console.log("\n失败样本（前 15 条）:");
for (const m of misses.slice(0, 15)) {
  console.log(`#${m.id} "${m.text}" 期望=${m.want} 实得=${m.got}`);
  console.log("   期望字段", JSON.stringify(m.wantF), "实得字段", JSON.stringify(m.gotF));
}
fs.writeFileSync(path.join(__dirname, "eval_rule_result.json"), JSON.stringify({ kindOk, fieldOk, fieldTotal, fullyOk, total: cases.length, misses }, null, 2));
const ruleResults = cases.map(c => {
  const d = api.chatParse(c.text, null);
  return { id: c.id, text: c.text, kind: d.kind || null, fields: d.fields || {}, low: !!d.low };
});
fs.writeFileSync(path.join(__dirname, "rule_results.json"), JSON.stringify(ruleResults, null, 2));
