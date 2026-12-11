// 비교 기준 지문 (v0.1.96 Step 3 P1·P8): 어떤 파일을 실제로 읽어 계산했는지 경로·해시·버전을 찍는다.
// 비교 도구가 '같은 엔진을 두 번 비교'하는 사고를 막기 위한 것. 계산은 건드리지 않는다.
//   node tools/fingerprint.js
const fs = require("fs"), path = require("path"), crypto = require("crypto");
const ROOT = path.join(__dirname, "..");
const sha = (p) => fs.existsSync(p) ? crypto.createHash("sha256").update(fs.readFileSync(p)).digest("hex").slice(0, 16) : "(없음)";
const files = ["web/stats.js", "web/scoring.js", "web/data.json", "rules.json", "web/app.js", "augocr.py", "desktop.py"];
console.log("작업 사본: " + ROOT);
console.log("git HEAD : " + (fs.existsSync(path.join(ROOT, ".git", "HEAD")) ? require("child_process").execSync("git rev-parse --short HEAD", { cwd: ROOT }).toString().trim() : "(없음)"));
for (const f of files) {
  const p = path.join(ROOT, f);
  console.log(`  ${f.padEnd(16)} ${sha(p)}  ${fs.existsSync(p) ? fs.statSync(p).size + "B" : ""}`);
}
global.Stats = global.Stats || require(path.join(ROOT, "web", "stats.js"));
const S = require(path.join(ROOT, "web", "scoring.js"));
const R = require("./rec_baseline.js");
const d = R.load();
const ver = (fs.readFileSync(path.join(ROOT, "desktop.py"), "utf8").match(/APP_VERSION = "([^"]+)"/) || [])[1];
const assume = crypto.createHash("sha1").update(JSON.stringify([global.Stats.DEFAULT_TARGET, global.Stats.ASSUMPTIONS])).digest("hex").slice(0, 10);
console.log("\n프로그램 판: " + ver);
console.log("데이터 패치: " + d.version + " · 만든 때 " + d.builtAt);
console.log("dataVersion: " + d.dataVersion);
console.log("가정값 지문(기준 상대·ASSUMPTIONS): " + assume);
console.log("챔피언 " + d.champions.filter((c) => c.spells).length + " · 증강 " + d.augments.length + " · 아이템 " + d.items.length);
console.log("\n실제로 require 한 파일 (모듈 캐시 기준):");
for (const k of Object.keys(require.cache)) if (/web[\\/](stats|scoring)\.js$/.test(k)) console.log("  " + k);
