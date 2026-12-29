#!/usr/bin/env node
// Khronos glTF-Validator 外部校验（可选，CI 用；不进入 Python 管线）。
//
// 用法（任选其一）：
//   npm i -g gltf-validator && node tools/validate_glb.mjs
//   在仓库根：npm init -y && npm i gltf-validator && node tools/validate_glb.mjs
//   在 tools/gltfval：npm init -y && npm i gltf-validator && node ../validate_glb.mjs
//
// 默认校验 generated/glb 与 generated/legacy/glb；也可传目录参数。
// 退出码：0 = 无 error；1 = 有 error；2 = 运行失败。
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');

let validator;
for (const cand of [
  'gltf-validator',
  path.join(root, 'node_modules', 'gltf-validator'),
  path.join(root, 'tools', 'gltfval', 'node_modules', 'gltf-validator'),
  path.join(root, '.tools', 'node_modules', 'gltf-validator'),
]) {
  try {
    validator = require(cand);
    break;
  } catch (e) {
    /* 继续尝试下一个位置 */
  }
}
if (!validator) {
  console.error('缺少 gltf-validator：先在 .tools/ 里 npm i gltf-validator（见文件头用法）');
  process.exit(2);
}

const dirs = process.argv.length > 2
  ? process.argv.slice(2).map((d) => path.resolve(d))
  : [path.join(root, 'generated', 'glb'), path.join(root, 'generated', 'legacy', 'glb')];

(async () => {
  const files = [];
  for (const dir of dirs) {
    if (!fs.existsSync(dir)) continue;
    for (const f of fs.readdirSync(dir).filter((f) => f.endsWith('.glb')).sort()) {
      files.push(path.join(dir, f));
    }
  }
  if (!files.length) {
    console.error('没找到 GLB 文件：', dirs.join(', '));
    process.exit(2);
  }

  let bad = 0;
  let warnFiles = 0;
  for (const file of files) {
    const report = await validator.validateBytes(new Uint8Array(fs.readFileSync(file)));
    const errors = report.issues.numErrors;
    const warnings = report.issues.numWarnings;
    if (errors) {
      bad += 1;
      console.log(`ERROR ${path.basename(file)} errors=${errors} warnings=${warnings}`);
      for (const msg of report.issues.messages.filter((m) => m.severity === 0).slice(0, 5)) {
        console.log(`   [${msg.code}] ${msg.message} @ ${msg.pointer}`);
      }
    } else if (warnings) {
      warnFiles += 1;
    }
  }
  console.log(`validated ${files.length} files, errors=${bad}, files_with_warnings=${warnFiles}`);
  process.exit(bad ? 1 : 0);
})().catch((e) => {
  console.error(e);
  process.exit(2);
});
