// 反复"关掉消息面板→再打开"，每次抓页面画面数花屏块，看出花屏的频率。按钮位置每次按页面元素现找。
//   node hm_toggle.mjs <轮数> [每轮间隔毫秒] [标签]
import fs from 'node:fs';
import { execFileSync } from 'node:child_process';
const [roundsArg, gapArg, tag] = process.argv.slice(2);
const rounds = Number(roundsArg ?? 12), gap = Number(gapArg ?? 2500);
const dir = '/tmp/hm-shots/toggle'; fs.mkdirSync(dir, { recursive: true });
const list = await (await fetch('http://127.0.0.1:9333/json')).json();
const page = list.find((t) => t.type === 'page' && /^https?:/.test(t.url));
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((r, j) => { ws.addEventListener('open', r, { once: true }); ws.addEventListener('error', j, { once: true }); });
let n = 0; const pend = new Map();
ws.addEventListener('message', (ev) => { const m = JSON.parse(ev.data); if (m.id && pend.has(m.id)) { pend.get(m.id)(m); pend.delete(m.id); } });
const send = (method, params = {}) => new Promise((res) => { const id = ++n; pend.set(id, res); ws.send(JSON.stringify({ id, method, params })); });
const evalv = async (expression) => (await send('Runtime.evaluate', { expression, returnByValue: true })).result?.result?.value;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const click = async (x, y) => {
  for (const type of ['mouseMoved', 'mousePressed', 'mouseReleased']) await send('Input.dispatchMouseEvent', { type, x, y, button: 'left', clickCount: 1 });
};
const center = (sel) => evalv(`(() => { const e = document.querySelector(${JSON.stringify(sel)}); if (!e) return null; const r = e.getBoundingClientRect(); return [Math.round(r.left + r.width / 2), Math.round(r.top + r.height / 2)]; })()`);
const isOpen = () => evalv(`(() => { const e = document.querySelector('.imContainer'); if (!e) return false; const s = getComputedStyle(e); const r = e.getBoundingClientRect(); return s.visibility === 'visible' && s.display !== 'none' && r.width > 0 && s.opacity !== '0'; })()`);
const listRect = () => evalv(`(() => { const e = document.querySelector('.conversationConversationListwrapper'); if (!e) return null; const r = e.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)]; })()`);
const count = (file, box) => Number(execFileSync('/usr/bin/python3', ['-c', `import sys; sys.path.insert(0, '/tmp/hm-tools'); import hm_blocks; print(hm_blocks.count('${file}', (${box})))`], { env: { ...process.env, PYTHONUTF8: '1' } }).toString().trim());
const shot = async (file) => { const s = await send('Page.captureScreenshot', { format: 'png' }); if (s.result?.data) fs.writeFileSync(file, Buffer.from(s.result.data, 'base64')); return !!s.result?.data; };
const log = fs.createWriteStream(`${dir}/${tag ?? 'run'}.log`, { flags: 'a' });
let hits = 0;
for (let i = 0; i < rounds; i++) {
  const at = new Date().toISOString().slice(11, 19);
  let note = '';
  if (await isOpen()) {
    const c = await center('svg[class*="closeImPage"]') ?? [1487, 81];
    await click(c[0], c[1]); await sleep(900);
    if (await isOpen()) note += '关不掉 ';
  }
  const m = await evalv(`(() => { const e = [...document.querySelectorAll('li')].find((x) => /消息/.test(x.textContent) && x.getBoundingClientRect().top < 45); if (!e) return null; const r = e.getBoundingClientRect(); return [Math.round(r.left + r.width / 2), Math.round(r.top + r.height / 2)]; })()`) ?? [1402, 28];
  await click(m[0], m[1]);
  await sleep(gap);
  const open = await isOpen();
  const lr = await listRect();
  const f = `${dir}/${tag ?? 'run'}-${String(i).padStart(2, '0')}.png`;
  if (!(await shot(f))) { console.log(at, '第', i, '轮 抓图失败'); continue; }
  // 数块的区域＝列表层的范围（换成图素）
  const box = lr ? `${lr[0] * 2 + 4}, ${(lr[0] + lr[2]) * 2 - 4}, ${lr[1] * 2 + 4}, ${(lr[1] + lr[3]) * 2 - 4}` : '2354, 3022, 330, 1614';
  const c2 = open && lr ? count(f, box) : -1;
  if (c2 > 30) hits++; else if (i % 8 !== 0) fs.unlinkSync(f);
  const line = `${at} 第${String(i).padStart(2, '0')}轮 面板${open ? '开着' : '没开'} 列表${JSON.stringify(lr)} 花屏块 ${c2} ${note}${c2 > 30 ? '  ← 花了' : ''}`;
  log.write(line + '\n'); console.log(line);
}
console.log(`done 共 ${rounds} 轮，花屏 ${hits} 次`);
ws.close();
