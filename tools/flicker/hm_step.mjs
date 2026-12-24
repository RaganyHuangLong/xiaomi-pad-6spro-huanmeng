// 在测试 Chrome 的页面里执行一步操作（一段 JS），等一下，抓页面自己交出的画面（PNG），再数花屏块。
//   node hm_step.mjs <名字> '<JS 表达式>' [等多少毫秒]
import fs from 'node:fs';
import { execFileSync } from 'node:child_process';
const [name, js, waitArg] = process.argv.slice(2);
const out = `/tmp/hm-shots/live/step-${name}.png`;
const list = await (await fetch('http://127.0.0.1:9333/json')).json();
const page = list.find((t) => t.type === 'page' && /^https?:/.test(t.url));
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((r, j) => { ws.addEventListener('open', r, { once: true }); ws.addEventListener('error', j, { once: true }); });
let n = 0; const pend = new Map();
ws.addEventListener('message', (ev) => { const m = JSON.parse(ev.data); if (m.id && pend.has(m.id)) { pend.get(m.id)(m); pend.delete(m.id); } });
const send = (method, params = {}) => new Promise((res) => { const id = ++n; pend.set(id, res); ws.send(JSON.stringify({ id, method, params })); });
if (js && js !== '-') {
  const r = await send('Runtime.evaluate', { expression: js, returnByValue: true, awaitPromise: true });
  console.log('操作返回：', JSON.stringify(r.result?.result?.value ?? r.result?.exceptionDetails?.text ?? r.error).slice(0, 200));
}
await new Promise((r) => setTimeout(r, Number(waitArg ?? 2500)));
const shot = await send('Page.captureScreenshot', { format: 'png' });
ws.close();
if (!shot.result?.data) { console.log('抓图失败', JSON.stringify(shot.error)); process.exit(1); }
fs.writeFileSync(out, Buffer.from(shot.result.data, 'base64'));
const box = process.argv[5] ? process.argv[5] : '2354, 3022, 330, 1614';
const blocks = execFileSync('/usr/bin/python3', ['-c', `import sys; sys.path.insert(0, '/tmp/hm-tools'); import hm_blocks; print(hm_blocks.count('${out}', (${box})))`], { env: { ...process.env, PYTHONUTF8: '1' } }).toString().trim();
console.log(`步骤 ${name}：花屏块 ${blocks} 个（基线约 1450）  画面 ${out}`);
