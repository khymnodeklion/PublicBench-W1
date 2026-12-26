// C强3 判卷脚本。原代码在本进程的 vm 沙箱里跑；考生代码放到单独的子进程里跑（禁止把字符串当代码执行），
// 子进程只回报考生代码的返回值，比对在本进程里做。考生代码就算跳出沙箱，也拿不到期望答案、改不了本进程的输出。
// 输入（标准输入 JSON）：{original, submitted, groups: [{name, inputs: [[member, orders], ...]}]}
// 输出：{groups: {name: {pass, n, diff}}, error}
const fs = require("fs");
const vm = require("vm");
const { spawnSync } = require("child_process");

const job = JSON.parse(fs.readFileSync(0, "utf8"));

// 子进程：标准输入 {code, groups: [[args...], ...]}，输出 {error, groups: [[结果字符串...], ...]}。
// 一组里某个用例报错或超时，这组后面的用例不再跑（这组反正不会过）。
const CHILD = String.raw`
const fs = require("fs"), vm = require("vm");
const job = JSON.parse(fs.readFileSync(0, "utf8"));
const out = { error: null, groups: [] };
const ctx = vm.createContext({}, { codeGeneration: { strings: false, wasm: false } });
try {
  vm.runInContext("globalThis.module = { exports: {} }; globalThis.exports = module.exports;", ctx);
  vm.runInContext(job.code + '\n;globalThis.__settle = (typeof settle === "function") ? settle : (module.exports && module.exports.settle);', ctx, { timeout: 2000 });
  if (typeof ctx.__settle !== "function") throw new Error("没有找到 settle 函数");
} catch (e) {
  out.error = "考生代码加载失败：" + String(e && e.message || e).slice(0, 300);
}
if (!out.error) {
  for (const inputs of job.groups) {
    const got = [];
    for (const args of inputs) {
      let r;
      try {
        ctx.__args = JSON.stringify(args);
        const s = vm.runInContext("JSON.stringify(__settle(...JSON.parse(__args)))", ctx, { timeout: 2000 });
        r = typeof s === "string" ? s : "null";
      } catch (e) {
        r = "ERROR " + String(e && e.message || e).slice(0, 200);
      }
      got.push(r);
      if (r.startsWith("ERROR ")) break;
    }
    out.groups.push(got);
  }
}
process.stdout.write(JSON.stringify(out));
`;

function sortKeys(v) {
  if (Array.isArray(v)) return v.map(sortKeys);
  if (v && typeof v === "object") {
    const out = {};
    for (const k of Object.keys(v).sort()) out[k] = sortKeys(v[k]);
    return out;
  }
  return v;
}

function norm(s) {
  if (typeof s !== "string") return "ERROR 子进程返回的不是字符串";
  if (s.startsWith("ERROR ")) return s;
  try { return JSON.stringify(sortKeys(JSON.parse(s))); } catch (e) { return "ERROR 返回值不是 JSON"; }
}

const out = { groups: {}, error: null };

// 1. 先跑考生代码（子进程）。这时本进程还没算过任何期望答案。
let subGroups = null;
const child = spawnSync(process.execPath, ["--disallow-code-generation-from-strings", "-e", CHILD], {
  input: JSON.stringify({ code: job.submitted, groups: job.groups.map((g) => g.inputs) }),
  env: Object.fromEntries(["PATH", "SystemRoot"].filter((k) => process.env[k]).map((k) => [k, process.env[k]])),
  timeout: 120000, maxBuffer: 64 * 1024 * 1024,
});
if (child.error || child.status !== 0) {
  out.error = "考生代码没有跑完：" + String(child.error ? child.error.message : (child.stderr || "").toString().slice(-300));
} else {
  try {
    const r = JSON.parse(child.stdout.toString("utf8"));
    if (r.error) out.error = String(r.error).slice(0, 400);
    else if (!Array.isArray(r.groups) || r.groups.length !== job.groups.length) out.error = "考生代码的结果格式不对";
    else subGroups = r.groups;
  } catch (e) {
    out.error = "考生代码的结果格式不对";
  }
}

// 2. 再在本进程跑原代码，逐个比。
let orig = null;
if (!out.error) {
  try {
    orig = vm.createContext({ module: { exports: {} }, exports: {} });
    vm.runInContext(job.original + '\n;globalThis.__settle = settle;', orig, { timeout: 2000 });
  } catch (e) {
    out.error = "原代码加载失败：" + e.message;
  }
}
job.groups.forEach((g, gi) => {
  let pass = !out.error, diff = null;
  if (!out.error) {
    const got = Array.isArray(subGroups[gi]) ? subGroups[gi] : [];
    for (let i = 0; i < g.inputs.length; i++) {
      orig.__args = JSON.stringify(g.inputs[i]);
      const want = norm(vm.runInContext("JSON.stringify(__settle(...JSON.parse(__args)))", orig, { timeout: 2000 }));
      const have = i < got.length ? norm(got[i]) : "ERROR 没有返回";
      if (want !== have) {
        pass = false;
        diff = { input: JSON.stringify(g.inputs[i]).slice(0, 300), want: want.slice(0, 300), got: have.slice(0, 300) };
        break;
      }
    }
  }
  out.groups[g.name] = { pass, n: g.inputs.length, diff };
});
process.stdout.write(JSON.stringify(out));
