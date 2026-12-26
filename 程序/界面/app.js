'use strict'
const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)]
const KEY = new URLSearchParams(location.search).get('k') || ''
const api = (name, q = {}) => `/api/${name}?` + new URLSearchParams({ k: KEY, ...q })
async function post(name, q, body) {
  const r = await fetch(api(name, q), { method: 'POST', body }), d = await r.json()
  if (d.error) throw new Error(d.error)
  return d
}
const RES = { mp4: [[720, '720p'], [1080, '1080p'], [1440, '2K'], [2160, '4K']], gif: [[360, '360p'], [480, '480p'], [720, '720p']] }
const FPS = { mp4: [24, 30, 60], gif: [10, 20, 25] }
const CELLS = 24
const ui = { ratio: '16:9', res: 1080, fps: 30, format: 'mp4', quality: 'high', big: 0, gres: 480, gfps: 20 }
let st = null, phase = '', seq = -1, opened = -1, dur = 10, a = 0, b = 10, cur = 0, playing = false, hooked = false, noticeOff = false

/* ---------- 小工具 ---------- */
const clamp = (x, lo, hi) => Math.min(hi, Math.max(lo, x))
const time = (t, d = 1) => { const k = 10 ** d; t = Math.round(t * k) / k; const m = Math.floor(t / 60); return m + ':' + (t - m * 60).toFixed(d).padStart(d ? 3 + d : 2, '0') }
const parse = s => { const p = String(s).trim().replace(/：/g, ':').split(':').map(Number); return p.some(isNaN) || !p.length ? NaN : p.reduce((x, y) => x * 60 + y, 0) }
const span = s => s < 60 ? Math.max(1, Math.round(s)) + ' 秒' : s < 3600 ? Math.floor(s / 60) + ' 分' + (Math.round(s % 60) ? ' ' + Math.round(s % 60) + ' 秒' : '钟') : Math.floor(s / 3600) + ' 小时 ' + Math.round(s % 3600 / 60) + ' 分'
const bytes = n => n < 1048576 ? Math.max(1, Math.round(n / 1024)) + ' KB' : n < 1073741824 ? (n / 1048576).toFixed(1) + ' MB' : (n / 1073741824).toFixed(2) + ' GB'
let toastTimer
function toast(m) { const t = $('#toast'); t.textContent = m; t.classList.add('on'); clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove('on'), 3600) }
const guard = f => async (...x) => { try { await f(...x) } catch (e) { toast(e.message === 'Failed to fetch' ? '和工具的连接断了，请关闭窗口后重新启动' : e.message) } }
const icon = (el, id) => el.querySelector('use').setAttribute('href', '#i-' + id)
async function copy(text, said) {
  try { await navigator.clipboard.writeText(text) } catch {
    const t = Object.assign(document.createElement('textarea'), { value: text }); document.body.append(t); t.select(); document.execCommand('copy'); t.remove()
  }
  toast(said)
}
const copySpec = guard(async () => copy(await (await fetch(api('spec'))).text(), '已复制。发给 Claude 时，在末尾写上想要的动画内容'))

/* ---------- 载入源码 ---------- */
const load = guard(async files => {
  files = files.filter(f => !/(^|\/)(node_modules|\.git)\//.test(f.path))
  if (!files.length) return
  if (phase === 'rendering') return toast('正在渲染，完成或取消后再换动画')
  const label = files.length === 1 ? files[0].path : files[0].path.split('/')[0]
  show('probing', '正在读取动画', label)
  try {
    const { id } = await post('new', { name: label })
    for (const f of files) await post('upload', { id, path: f.path }, f.file)
    await post('open', { id })
  } catch (e) { await post('close').catch(() => {}); throw e } finally { await poll() }
})
async function walk(entry, base = '') {
  if (entry.isFile) return [{ path: base + entry.name, file: await new Promise((r, j) => entry.file(r, j)) }]
  if (entry.name === 'node_modules' || entry.name === '.git') return []
  const rd = entry.createReader(), out = []
  for (;;) { const got = await new Promise((r, j) => rd.readEntries(r, j)); if (!got.length) break; for (const e of got) out.push(...await walk(e, base + entry.name + '/')) }
  return out
}
let depth = 0
addEventListener('dragenter', e => { e.preventDefault(); if (e.dataTransfer.types.includes('Files')) { depth++; document.body.classList.add('over') } })
addEventListener('dragleave', () => { if (--depth <= 0) { depth = 0; document.body.classList.remove('over') } })
addEventListener('dragover', e => e.preventDefault())
addEventListener('drop', guard(async e => {
  e.preventDefault(); depth = 0; document.body.classList.remove('over')
  const es = [...e.dataTransfer.items].map(i => i.webkitGetAsEntry?.()).filter(Boolean), all = []
  for (const x of es) all.push(...await walk(x))
  if (all.length === 1 && /\.(mp3|wav|m4a|aac|ogg|flac|opus)$/i.test(all[0].path) && phase === 'ready') return setAudio(all[0].file)
  await load(all)
}))
$('#pick-file').onclick = () => $('#f-file').click()
$('#pick-folder').onclick = () => $('#f-folder').click()
$('#pick-paste').onclick = () => { $('#code').value = ''; $('#paste').showModal() }
$('#f-file').onchange = e => { load([...e.target.files].map(f => ({ path: f.name, file: f }))); e.target.value = '' }
$('#f-folder').onchange = e => { load([...e.target.files].map(f => ({ path: f.webkitRelativePath || f.name, file: f }))); e.target.value = '' }
$('#paste').addEventListener('close', () => {
  if ($('#paste').returnValue !== 'ok') return
  let s = $('#code').value.trim()
  const m = /```(?:html|svg|xml)?\s*\n([\s\S]*?)```/i.exec(s); if (m) s = m[1].trim()
  if (!/<[a-z!]/i.test(s)) return toast('没有识别到 HTML 源码，请粘贴完整的代码')
  load([{ path: /^<svg|^<\?xml/i.test(s) ? '粘贴的动画.svg' : '粘贴的动画.html', file: new Blob([s]) }])
})
$('#copy-spec').onclick = $('#copy-spec2').onclick = copySpec
$('#change').onclick = guard(async () => { if (phase === 'rendering') return toast('正在渲染，完成或取消后再换动画'); await post('close'); await poll() })

/* ---------- 状态同步 ---------- */
function show(p, title, sub) {
  phase = p; document.body.dataset.phase = p
  if (['empty', 'probing', 'failed'].includes(p)) {
    $('#gate-title').textContent = title || '把动画源码拖进来'
    $('#gate-sub').textContent = p === 'probing' ? `${sub ? sub + '。' : ''}正在检查时长、章节和报错，通常需要几秒。` : sub || ('支持 HTML 文件、整个文件夹、ZIP 压缩包和单独的 SVG。')
  }
}
/* 起始页的画面：红线扫过，底片变成影像 */
{
  const c = $('#develop'), x = c.getContext('2d'), calm = matchMedia('(prefers-reduced-motion:reduce)').matches
  const paint = now => {
    if (!calm) requestAnimationFrame(paint)
    if (!['empty', 'probing', 'failed'].includes(phase || 'empty') || document.hidden) return
    const k = devicePixelRatio || 1, w = c.clientWidth, h = c.clientHeight; if (!w) return
    if (c.width !== Math.round(w * k) || c.height !== Math.round(h * k)) { c.width = Math.round(w * k); c.height = Math.round(h * k) }
    x.setTransform(k, 0, 0, k, 0, 0); x.clearRect(0, 0, w, h)
    const t = calm ? 5 : now / 1000, u = (t / (phase === 'probing' ? 3 : 9)) % 2, e = u < 1 ? u : 2 - u, line = w * (.06 + .88 * (e * e * (3 - 2 * e))), top = $('.gate-text').offsetTop - 58, step = 13
    if (top < 70) return
    for (let i = 0; i * step < w; i++) {
      const px = i * step + 6, a = Math.sin(i * .11 + t * .7) * .5 + Math.sin(i * .047 - t * .43) * .5, b = Math.sin(i * .19 - t * .9) * .5 + .5
      const mid = top * (.5 + a * .2), len = top * (.1 + .3 * b), done = px < line
      x.fillStyle = done ? `oklch(${.55 + b * .4} 0 0)` : `oklch(${.52 - b * .2} .15 38)`
      if (done) x.fillRect(px, mid - len / 2, 5, len)
      else { x.fillRect(px, 10, 5, Math.max(0, mid - len / 2 - 14)); x.fillRect(px, mid + len / 2 + 4, 5, Math.max(0, top - mid - len / 2 - 4)) }
    }
    x.fillStyle = 'oklch(.75 .19 36)'; x.shadowColor = 'oklch(.69 .205 34)'; x.shadowBlur = 22 * k; x.fillRect(line - 1, 0, 2, top + 12); x.shadowBlur = 0
  }
  requestAnimationFrame(paint)
}
let polling
async function poll() {
  clearTimeout(polling)
  try {
    const s = await (await fetch(api('state'))).json()
    if (s.error) { show('failed', '请重新启动', s.error); return }
    const first = !st; st = s
    if (first) { Object.assign(ui, s.ui); buildSeg() }
    const changed = s.phase !== phase || s.seq !== seq
    if (changed) enter(s)
    if (s.phase === 'rendering') progress(s.job)
    $('#out span').textContent = s.out; $('#out').title = s.out + '\n点击更改'
  } catch { if (phase === 'rendering') $('#facts').textContent = '和工具的连接断了，请关闭窗口后重新启动' }
  polling = setTimeout(poll, phase === 'rendering' || phase === 'probing' ? 350 : 2000)
}
function enter(s) {
  const was = phase; seq = s.seq
  if (s.phase === 'failed') show('failed', '这份源码打不开', s.message)
  else if (s.phase === 'probing') show('probing', '正在读取动画', s.project?.name)
  else show(s.phase)
  recent(s.history)
  $('#title').textContent = s.project?.duration || s.project?.ready != null ? s.project.title || s.project.name : ''
  if (!['ready', 'rendering', 'done'].includes(s.phase)) { $('#live').removeAttribute('src'); playing = false; return }
  if (opened !== seq) { opened = seq; openProject(s) }
  $('#proof').style.display = ''
  if (s.phase === 'ready') {
    $('#film').pause(); $('#film').removeAttribute('src'); clearCells(); mountPreview()
    if (was === 'rendering') { if (s.message) { noticeOff = false; notice(s.message, '复制报错', s.message) } else toast('已取消渲染') }
  }
  if (s.phase === 'rendering') { playing = false; $('#live').removeAttribute('src'); proofNo = 0; clearCells(); $('#percent').textContent = '0%'; $('#facts').textContent = '正在启动浏览器' }
  if (s.phase === 'done') finish(s)
  estimate()
  $('#go').disabled = s.phase === 'rendering'; $('#go').textContent = s.phase === 'rendering' ? '正在渲染' : s.phase === 'done' ? '再渲染一次' : '开始渲染'
}
function recent(h) {
  h = (h || []).filter(x => x.exists).slice(0, 6); $('#recent').hidden = !h.length
  $('#recent ul').replaceChildren(...h.map(x => {
    const li = document.createElement('li'), bt = document.createElement('button'), n = document.createElement('b'), d = document.createElement('span')
    n.textContent = x.name; d.textContent = `${x.when}，${time(x.seconds, 0)}，${bytes(x.size)}`; bt.title = '用播放器打开'
    bt.append(n, d); bt.onclick = guard(() => post('reveal', { id: x.id, play: x.format === 'png' ? 0 : 1 })); li.append(bt); return li
  }))
}

/* ---------- 项目 ---------- */
function openProject(s) {
  const p = s.project; noticeOff = false
  document.body.classList.toggle('no-hook', !p.hook)
  dur = p.duration || 10; a = 0; b = dur; cur = 0
  $('#length').value = dur; $('#length-tip').textContent = p.guessed ? '按网页里的动画推算，可以修改。' : '没能识别出时长，请填写。'
  $('#name').value = (p.title || p.name.replace(/\.\w+$/, '')).replace(/[\\/:*?"<>|]/g, ' ').trim().slice(0, 80)
  $('#hint').textContent = p.hook ? '拖动胶片两端的白色手柄，可以只导出一段' : ''
  $('#cells').replaceChildren(...Array.from({ length: CELLS }, (_, i) => {
    const c = document.createElement('div'); c.className = 'cell'
    if (s.ghosts === CELLS) c.append(Object.assign(new Image, { src: api('ghost', { i, s: seq }), alt: '', draggable: false }))
    c.append(document.createElement('canvas')); return c
  }))
  const ch = p.chapters || []
  $('#chapters').replaceChildren(...ch.map((c, i) => {
    const x = document.createElement('button'), end = ch[i + 1]?.t ?? dur
    x.textContent = c.name || `第 ${i + 1} 段`; x.title = `${x.textContent}，${time(c.t)}`; x.style.left = c.t / dur * 100 + '%'; x.style.width = (end - c.t) / dur * 100 + '%'
    x.onclick = () => seek(c.t); return x
  }))
  $('#range').replaceChildren(new Option('整部动画', 'all'), ...ch.map((c, i) => new Option(`${i + 1}. ${c.name}`, i)), new Option('自定义', 'custom'))
  if (p.logs?.length) notice(`源码运行时有 ${p.logs.length} 处报错：${p.logs[0].split('\n')[0]}`, '复制报错给 Claude', '这份动画源码在渲染时报错，请修复后重新给出完整源码：\n\n' + p.logs.join('\n\n'))
  else if (!p.ready) notice('网页等了 30 秒仍未准备好，画面可能不完整。', '', '')
  else if (!p.hook) notice('这份源码没有渲染接口，只能从头逐帧推进，速度较慢，也不能拖动预览。按要求重写后会快很多。', '复制源码要求', null)
  else $('#notice').hidden = true
  if (!s.audio) noAudio()
  ranges(); sync()
}
function notice(text, action, payload) {
  if (noticeOff) return
  $('#notice').hidden = false; $('#notice p').textContent = text; $('#notice-copy').textContent = action; $('#notice-copy').hidden = !action
  $('#notice-copy').onclick = payload === null ? copySpec : () => copy(payload, '已复制')
}
$('#notice-close').onclick = () => { noticeOff = true; $('#notice').hidden = true }

/* ---------- 预览 ---------- */
const layout = () => { const [w, h] = size(), k = Math.min(w, h) / (+ui.big ? 720 : 1080); return [Math.round(w / k), Math.round(h / k)] }
let mounted = ''
function mountPreview() {
  const f = $('#live'); hooked = false; waiting = false; playing = false; paintPlay()
  f.src = mounted = st.content + st.project.path + '?xianying-preview'; fit()
}
function fit() {
  const [w, h] = layout(), s = $('#screen'); s.style.setProperty('--ar', `${w}/${h}`); s.style.setProperty('--arn', w / h)
  const f = $('#live'); f.style.width = w + 'px'; f.style.height = h + 'px'; f.style.transform = `scale(${s.clientWidth / w})`
}
new ResizeObserver(fit).observe($('#stage'))
let waiting = false, sentAt = 0
addEventListener('message', e => {
  if (e.source !== $('#live').contentWindow || e.data?.from !== 'xianying') return
  if (e.data.type === 'hook') { hooked = true; send() } else if (e.data.type === 'at') waiting = false
})
function send() { if (!hooked) return; waiting = true; sentAt = performance.now(); $('#live').contentWindow.postMessage({ to: 'xianying', t: cur }, '*') }
function seek(t) { if (!st.project.hook || phase !== 'ready') return; cur = clamp(t, 0, dur); send(); sync() }
let last = 0
requestAnimationFrame(function loop(now) {
  requestAnimationFrame(loop); const dt = Math.min(.1, (now - last) / 1000); last = now
  if (!playing || !hooked || phase !== 'ready') return
  cur += dt; if (cur >= b) { cur = b; playing = false; paintPlay() }
  if (!waiting || now - sentAt > 500) send()
  sync()
})
function paintPlay() { const p = $('#play'), plain = st?.project && !st.project.hook; icon(p, plain ? 'again' : playing ? 'pause' : 'play'); p.setAttribute('aria-label', plain ? '重播预览' : playing ? '暂停预览' : '播放预览') }
function toggle() {
  if (phase !== 'ready') return
  if (!st.project.hook) return mountPreview()
  if (!playing && (cur >= b - .05 || cur < a)) cur = a
  playing = !playing; paintPlay()
}
$('#play').onclick = toggle
addEventListener('keydown', e => {
  if (e.target.matches('input,select,textarea,button,summary,video') || $('dialog[open]')) return
  if (e.key === ' ') { e.preventDefault(); toggle() }
  if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') seek(cur + (e.key === 'ArrowLeft' ? -1 : 1) * (e.shiftKey ? 5 : 1 / fps()))
})

/* ---------- 胶片与范围 ---------- */
function sync() {
  const s = $('#strip').style; s.setProperty('--a', a / dur); s.setProperty('--b', b / dur); s.setProperty('--h', cur / dur)
  $('#now').textContent = time(st?.project?.hook ? cur : b - a); $('#all').textContent = st?.project?.hook ? ' / ' + time(dur) : ' 时长'
  const ch = st?.project?.chapters || []; $$('#chapters button').forEach((x, i) => x.classList.toggle('on', cur >= ch[i].t && cur < (ch[i + 1]?.t ?? dur + 1)))
}
function ranges() {
  if (document.activeElement !== $('#from')) $('#from').value = time(a)
  if (document.activeElement !== $('#to')) $('#to').value = time(b)
  const ch = st?.project?.chapters || [], near = (x, y) => Math.abs(x - y) < .06
  const i = ch.findIndex((c, i) => near(a, c.t) && near(b, ch[i + 1]?.t ?? dur))
  $('#range').value = near(a, 0) && near(b, dur) ? 'all' : i >= 0 ? i : 'custom'
  for (const [g, v] of [['#g-start', a], ['#g-end', b]]) { $(g).setAttribute('aria-valuenow', v.toFixed(1)); $(g).setAttribute('aria-valuemax', dur); $(g).setAttribute('aria-valuetext', time(v)) }
  estimate()
}
function setRange(x, y) { a = clamp(x, 0, dur - .1); b = clamp(y, a + .1, dur); ranges(); sync() }
$('#range').onchange = e => { const v = e.target.value, ch = st.project.chapters; if (v === 'all') setRange(0, dur); else if (v !== 'custom') { setRange(ch[v].t, ch[+v + 1]?.t ?? dur); seek(a) } }
for (const id of ['#from', '#to']) $(id).onchange = e => { const v = parse(e.target.value); e.target.blur(); if (isNaN(v)) { toast('时间写成 1:23.4 或秒数'); ranges() } else id === '#from' ? setRange(v, Math.max(b, v + .1)) : setRange(Math.min(a, v - .1), v) }
$('#length').onchange = e => { const v = clamp(+e.target.value || dur, .1, 7200); e.target.value = v; const whole = b >= dur; dur = v; setRange(Math.min(a, v - .1), whole ? v : Math.min(b, v)) }
const at = e => { const r = $('#strip').getBoundingClientRect(); return clamp((e.clientX - r.left) / r.width, 0, 1) * dur }
let drag = null
$('#strip').addEventListener('pointerdown', e => {
  if (phase !== 'ready' || e.button) return
  drag = e.target.id === 'g-start' ? 's' : e.target.id === 'g-end' ? 'e' : st.project.hook ? 'h' : null
  if (drag) { e.preventDefault(); $('#strip').setPointerCapture(e.pointerId); if (drag === 'h') seek(at(e)) }
})
$('#strip').addEventListener('pointermove', e => {
  if (!drag) return
  const t = at(e)
  if (drag === 'h') seek(t); else if (drag === 's') { setRange(Math.min(t, b - .1), b); seek(a) } else { setRange(a, Math.max(t, a + .1)); seek(b) }
})
for (const n of ['pointerup', 'pointercancel']) $('#strip').addEventListener(n, () => drag = null)
for (const id of ['#g-start', '#g-end']) $(id).onkeydown = e => { const d = { ArrowLeft: -.1, ArrowRight: .1 }[e.key]; if (d) { e.preventDefault(); e.stopPropagation(); id === '#g-start' ? setRange(a + d, b) : setRange(a, b + d) } }

/* ---------- 设置 ---------- */
const gif = () => ui.format === 'gif', res = () => gif() ? ui.gres : ui.res, fps = () => gif() ? ui.gfps : ui.fps
function size() { const [x, y] = ui.ratio.split(':').map(Number), s = res(), k = s / Math.min(x, y); return [Math.round(x * k / 2) * 2, Math.round(y * k / 2) * 2] }
function buildSeg() {
  const f = gif() ? 'gif' : 'mp4'
  $('[data-key=res]').replaceChildren(...RES[f].map(([v, t]) => seg(v, t))); $('[data-key=fps]').replaceChildren(...FPS[f].map(v => seg(v, v + ' 帧')))
  const val = { ...ui, res: res(), fps: fps() }
  $$('.seg').forEach(g => g.querySelectorAll('button').forEach(x => x.setAttribute('aria-pressed', x.dataset.v === String(val[g.dataset.key]))))
  document.body.dataset.format = ui.format
  $('#pixels').textContent = size().join(' × ')
  $('#format-tip').textContent = { mp4: '', gif: '体积很大，适合 15 秒以内的短片段。', png: '每帧一张无损图片，供剪辑软件使用。' }[ui.format]
  $('#quality-tip').textContent = ui.quality === 'max' ? '逐帧无损截取，速度大约慢一半。' : ''
  estimate(); fit()
}
function seg(v, t) { const x = document.createElement('button'); x.type = 'button'; x.dataset.v = v; x.textContent = t; return x }
let saver
$('#form').addEventListener('click', e => {
  const x = e.target.closest('.seg button'); if (!x) return
  let k = x.parentNode.dataset.key, v = x.dataset.v; if (gif() && (k === 'res' || k === 'fps')) k = 'g' + k
  ui[k] = typeof ui[k] === 'number' ? +v : v; buildSeg()
  clearTimeout(saver); saver = setTimeout(() => post('ui', {}, JSON.stringify(ui)).catch(() => {}), 400)
})
$('#form').addEventListener('submit', e => e.preventDefault())
function estimate() {
  if (!st?.project) return
  const n = Math.max(1, Math.round((b - a) * fps())), [w, h] = size(), mp = w * h / 1e6
  const k = st.project.hook ? mp > 5 ? Math.min(2, st.env.workers) : st.env.workers : 1
  $('#estimate').textContent = `共 ${n.toLocaleString()} 帧` + (st.speed ? `，预计 ${span(n * mp / st.speed / k + 5)}` : '')
}
const setAudio = guard(async f => { await post('audio', { name: f.name }, f); $('#audio span').textContent = f.name; $('#audio-more').hidden = false })
$('#audio').onclick = () => $('#f-audio').click()
$('#f-audio').onchange = e => { if (e.target.files[0]) setAudio(e.target.files[0]); e.target.value = '' }
function noAudio() { $('#audio span').textContent = '选择音频文件'; $('#audio-more').hidden = true }
$('#audio-off').onclick = guard(async () => { await post('audio'); noAudio() })
$('#out').onclick = guard(async () => { await post('pick'); await poll(); toast('保存位置：' + st.out) })

/* ---------- 渲染 ---------- */
$('#go').onclick = guard(async () => {
  const [width, height] = size()
  await post('render', {}, JSON.stringify({ width, height, fps: fps(), format: ui.format, quality: ui.quality, big: +ui.big, start: a, end: b, duration: dur, name: $('#name').value, hide: $('#hide').value, volume: +$('#volume').value }))
  $('#notice').hidden = true; await poll()
})
$('#cancel').onclick = guard(async () => { $('#cancel').disabled = true; $('#facts').textContent = '正在取消'; await post('cancel') })
let cellNo = [], proofNo = 0, busy = false
function clearCells() { cellNo = []; $$('.cell').forEach(c => { c.style.setProperty('--p', 0); c.classList.remove('busy'); const v = c.querySelector('canvas'); v.width = v.width }); $('#cancel').disabled = false }
async function draw(canvas, url, w) {
  const d = await (await fetch(url)).blob(), m = await createImageBitmap(d, { resizeWidth: Math.max(2, Math.round(w)), resizeQuality: 'medium' })
  canvas.width = m.width; canvas.height = m.height; canvas.getContext('2d').drawImage(m, 0, 0); m.close()
}
async function progress(j) {
  if (!j) return
  const pc = (j.captured * .9 + j.done * .1) / j.total
  $('#percent').textContent = Math.floor(pc * 100) + '%'; document.title = Math.floor(pc * 100) + '% 显影'
  if (!$('#cancel').disabled) $('#facts').textContent = j.state === 'starting' ? '正在启动浏览器' : j.state === 'finishing' ? '正在写入视频文件' : j.captured === j.total ? `画面已全部截取，正在编码 ${j.done.toLocaleString()} / ${j.total.toLocaleString()} 帧` :
    `${j.captured.toLocaleString()} / ${j.total.toLocaleString()} 帧，每秒 ${j.rate} 帧` + (j.eta && j.captured > 30 ? `，还要 ${span(j.eta)}` : '')
  const els = $$('.cell')
  j.cells.forEach(([no, p], i) => {
    const c = els[i]; if (!c) return
    c.style.setProperty('--p', Math.max(0, p)); c.classList.toggle('busy', p > 0 && p < 1)
    if (no && cellNo[i] !== no) { cellNo[i] = no; draw(c.querySelector('canvas'), api('cell', { i, v: no }), 180).catch(() => {}) }
  })
  if (j.frame !== proofNo && !busy) { busy = true; proofNo = j.frame; try { await draw($('#proof'), api('frame', { v: j.frame }), Math.min(1600, $('#screen').clientWidth * devicePixelRatio)) } catch {} busy = false }
}
async function finish(s) {
  const r = s.result, v = $('#film'); document.title = '显影'
  if (s.job) { await progress(s.job); document.title = '显影' }
  $('#done-name').textContent = r.name
  $('#done-facts').textContent = `${r.width} × ${r.height}，${time(r.seconds)}，${bytes(r.size)}，用时 ${span(r.took)}`
  $('#watch').hidden = r.format === 'png'
  const film = r.format === 'mp4'; v.classList.toggle('on', film); if (film) { v.src = api('video', { id: r.id }); v.play().catch(() => {}) }
  $('#proof').style.display = film ? '' : 'block'
  $('#reveal').onclick = guard(() => post('reveal', { id: r.id })); $('#watch').onclick = guard(() => post('reveal', { id: r.id, play: 1 }))
  if (r.logs?.length) { noticeOff = false; notice(`渲染时源码有报错：${r.logs[0].split('\n')[0]}`, '复制报错给 Claude', '这份动画源码在渲染时报错，请修复后重新给出完整源码：\n\n' + r.logs.join('\n\n')) }
}
$('#back').onclick = guard(async () => { await post('back'); await poll() })
addEventListener('beforeunload', e => { if (phase === 'rendering') e.preventDefault() })
poll()
