// 性能对比用的压力页＋测量：页面里 1500 个不停做变换动画的方块（合成压力）＋每帧往画布上画 600 张小图（2D 加速）。
// 跑 8 秒，数帧率；同时读驱动的"每次提交耗时"和"显卡占用"，对比不同开关下的开销。
//   node hm_bench.mjs [跑多少毫秒] [标签]
import fs from 'node:fs';
import { execFileSync } from 'node:child_process';

const ms = Number(process.argv[2] ?? 8000), tag = process.argv[3] ?? 'bench', mode = process.argv[4] ?? 'layers';
const KEY = `${process.env.HOME}/.ssh/id_ed25519_pad6spro`;
const pad = (cmd) => execFileSync('ssh', ['-i', KEY, '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', process.env.PAD_SSH, cmd], { encoding: 'utf8', timeout: 20000 }).trim();
const sleep = (ms2) => new Promise((r) => setTimeout(r, ms2));
const html = `<!doctype html><html><head><meta charset="utf-8"><style>html,body{margin:0;background:#111;overflow:hidden}
@keyframes a0{to{transform:translateX(320px) rotate(360deg)}}@keyframes a1{to{transform:translateY(220px) scale(1.6)}}
@keyframes a2{to{transform:translate(160px,130px) rotate(-360deg)}}@keyframes a3{to{transform:translate(-200px,90px) scale(.6)}}</style></head><body>
<div id="stage" style="position:fixed;inset:0"></div>
<canvas id="c" width="1524" height="820" style="position:fixed;left:0;top:0"></canvas>
<script>
const N = ${mode === 'layers' ? 1500 : 40}, DRAWS = ${mode === 'layers' ? 0 : 600}, st = document.getElementById('stage');
for (let i = 0; i < N; i++) { const d = document.createElement('div');
  d.style.cssText = 'position:absolute;width:' + (24 + i % 64) + 'px;height:' + (24 + i % 48) + 'px;left:' + ((i * 37) % 1500) + 'px;top:' + ((i * 53) % 800) + 'px;background:hsl(' + (i % 360) + ',70%,55%);border-radius:8px;box-shadow:0 2px 6px rgba(0,0,0,.45);will-change:transform;animation:a' + (i % 4) + ' ' + (1 + i % 5) + 's linear infinite';
  st.appendChild(d); }
const c = document.getElementById('c').getContext('2d'); const off = document.createElement('canvas'); off.width = 64; off.height = 64;
const o = off.getContext('2d'); o.fillStyle = '#08f'; o.fillRect(0, 0, 64, 64); o.fillStyle = '#fd0'; o.beginPath(); o.arc(32, 32, 20, 0, 7); o.fill();
window.__run = (ms) => new Promise((resolve) => { let frames = 0; const t0 = performance.now();
  const tick = () => { const t = performance.now(); for (let k = 0; k < DRAWS; k++) c.drawImage(off, (k * 97 + frames * 3) % 1150, (k * 31 + frames) % 640);
    frames++; if (t - t0 < ms) requestAnimationFrame(tick); else resolve({ fps: Math.round(frames * 10000 / (t - t0)) / 10, frames }); };
  requestAnimationFrame(tick); });
</script></body></html>`;

const list = await (await fetch('http://127.0.0.1:9333/json')).json();
const page = list.find((t) => t.type === 'page' && /^(https?|data|chrome):/.test(t.url));
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((r, j) => { ws.addEventListener('open', r, { once: true }); ws.addEventListener('error', j, { once: true }); });
let n = 0; const pend = new Map();
ws.addEventListener('message', (ev) => { const m = JSON.parse(ev.data); if (m.id && pend.has(m.id)) { pend.get(m.id)(m); pend.delete(m.id); } });
const send = (method, params = {}) => new Promise((res) => { const id = ++n; pend.set(id, res); ws.send(JSON.stringify({ id, method, params })); });
const evalv = async (expression) => (await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true })).result?.result?.value;

await send('Page.bringToFront');
await send('Page.navigate', { url: 'data:text/html;charset=utf-8,' + encodeURIComponent(html) });
await sleep(4000);
const vis = await evalv('document.visibilityState + " " + document.querySelectorAll("#stage div").length');
const diag = () => {
  const d = pad('sysctl -n kern.unixnu_disp_diag');
  const sub = d.match(/\[submit us\] n=(\d+) validate=\d+ audit=\d+ publish=\d+ log=\d+ ring=\d+ total=(\d+)/);
  const dc = d.match(/\[gpu dcvs\] level=(\d+) changes=\d+ failed=\d+ busy=(\d+)%/);
  return { n: Number(sub?.[1]), total: Number(sub?.[2]), level: Number(dc?.[1]), busy: Number(dc?.[2]) };
};
const a = diag();
const r = await evalv(`window.__run(${ms})`);
const b = diag();
ws.close();
const dn = b.n - a.n, dt = b.total - a.total;
const out = { tag, mode, page: vis, fps: r?.fps, frames: r?.frames, submits: dn, submitUsPerSubmit: dn ? Math.round(dt * 10 / dn) / 10 : null, submitTotalUsPerSec: Math.round(dt / (ms / 1000)), gpuLevel: b.level, gpuBusy: b.busy };
fs.appendFileSync('/tmp/hm-shots/bench.jsonl', JSON.stringify(out) + '\n');
console.log(JSON.stringify(out));
