// 时间接管脚本：在动画网页的任何代码之前注入。
// 网页里的时钟、定时器、逐帧回调、CSS 动画、SVG 动画和视频全部改由渲染工具推进，
// 于是每一帧都精确对应自己的时刻，电脑再慢也不会掉帧。
(() => {
  if (window.__vt) return
  const EPOCH = __EPOCH__, SEED = __SEED__
  const realTimeout = window.setTimeout.bind(window), RealDate = Date
  const sleep = ms => new Promise(r => realTimeout(r, ms))
  let V = 0

  /* 时钟 */
  const now = () => V
  Object.defineProperty(performance, 'now', { value: now, configurable: true, writable: true })
  try { Object.defineProperty(document.timeline, 'currentTime', { get: now, configurable: true }) } catch {}
  const dateNow = () => Math.floor(EPOCH + V)
  window.Date = new Proxy(RealDate, {
    construct: (t, a, n) => Reflect.construct(t, a.length ? a : [dateNow()], n),
    apply: () => new RealDate(dateNow()).toString(),
    get: (t, k, r) => k === 'now' ? dateNow : Reflect.get(t, k, t),
  })

  /* 固定的随机数序列：同一份源码每次渲染结果一致 */
  let seed = SEED >>> 0
  Math.random = () => {
    seed = seed + 0x6D2B79F5 | 0
    let t = Math.imul(seed ^ seed >>> 15, 1 | seed)
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t
    return ((t ^ t >>> 14) >>> 0) / 4294967296
  }

  /* 定时器与逐帧回调 */
  const fail = e => { (window.reportError || console.error)(e) }
  const call = (f, ...a) => { try { typeof f === 'function' ? f(...a) : (0, eval)(String(f)) } catch (e) { fail(e) } }
  let ids = 1, rafs = new Map()
  const timers = new Map()
  const add = (f, ms, every, args) => { ms = Math.max(0, +ms || 0); timers.set(ids, { at: V + ms, f, args, every: every ? Math.max(1, ms) : 0, n: ids }); return ids++ }
  window.setTimeout = (f, ms, ...a) => add(f, ms, false, a)
  window.setInterval = (f, ms, ...a) => add(f, ms, true, a)
  window.clearTimeout = window.clearInterval = id => { timers.delete(id) }
  window.requestAnimationFrame = f => { rafs.set(ids, f); return ids++ }
  window.cancelAnimationFrame = id => { rafs.delete(id) }
  window.requestIdleCallback = (f) => add(() => f({ didTimeout: false, timeRemaining: () => 10 }), 1, false, [])
  window.cancelIdleCallback = window.clearTimeout

  function runTimers(to) {
    for (let guard = 0; guard < 5000; guard++) {
      let best = null
      for (const [id, t] of timers) if (t.at <= to && (!best || t.at < best[1].at || t.at === best[1].at && t.n < best[1].n)) best = [id, t]
      if (!best) break
      const [id, t] = best
      V = Math.max(V, t.at)
      if (t.every) { t.at += t.every; t.n = ids++ } else timers.delete(id)
      call(t.f, ...t.args)
    }
    V = to
  }

  /* CSS 动画、过渡与 Web Animations */
  const AP = window.Animation && Animation.prototype
  const book = new WeakMap(), P = {}
  if (AP) {
    for (const k of ['pause', 'play', 'finish', 'cancel']) P[k] = AP[k]
    AP.pause = function () { const s = book.get(this); if (s) { s.base = local(s, this); s.held = true } return P.pause.call(this) }
    AP.play = function () {
      const s = book.get(this)
      if (!s) return P.play.call(this)
      if (s.done) { s.base = 0; s.done = false }
      else if (!s.held) return
      s.held = false; s.at = V
    }
    AP.cancel = function () { book.delete(this); return P.cancel.call(this) }
  }
  const local = (s, a) => s.held ? s.base : s.base + (V - s.at) * (a.playbackRate || 1)
  function cssPaused(a) {
    if (!(window.CSSAnimation && a instanceof CSSAnimation) || !a.effect?.target) return false
    const c = getComputedStyle(a.effect.target, a.effect.pseudoElement || null)
    const st = c.animationPlayState.split(','), i = Math.max(0, c.animationName.split(',').findIndex(n => n.trim() === a.animationName))
    return st[i % st.length].trim() === 'paused'
  }
  function syncAnimations() {
    if (!document.getAnimations) return
    for (const a of document.getAnimations()) {
      if (a.timeline && a.timeline !== document.timeline) continue      // 滚动驱动的动画不归时间管
      let s = book.get(a)
      if (!s) {
        const held = a.playState === 'paused' && !cssPaused(a)
        book.set(a, s = { at: V, base: held ? +a.currentTime || 0 : 0, held, css: false, done: false })
        P.pause.call(a)
      }
      if (s.done) continue
      const p = cssPaused(a)
      if (p !== s.css) { if (p) { s.base = local(s, a); s.held = true } else { s.held = false; s.at = V } s.css = p }
      const t = local(s, a), end = a.effect ? +a.effect.getComputedTiming().endTime : 0
      if (!s.held && isFinite(end) && t >= end && a.playbackRate > 0) { s.done = true; try { P.finish.call(a) } catch {} }
      else try { a.currentTime = t } catch {}
    }
  }

  /* SVG 自带动画 */
  function syncSvg() {
    if (!document.querySelector('animate,animateTransform,animateMotion,set')) return
    for (const s of document.querySelectorAll('svg')) if (!s.ownerSVGElement) try { s.pauseAnimations(); s.setCurrentTime(V / 1000) } catch {}
  }

  /* 网页内嵌视频：逐帧定位，等画面就绪 */
  const MP = HTMLMediaElement.prototype, nativePause = MP.pause, nativePaused = Object.getOwnPropertyDescriptor(MP, 'paused').get
  const media = new Map()
  MP.play = function () { if (!media.has(this)) media.set(this, { at: V, from: this.ended ? 0 : this.currentTime }); return Promise.resolve() }
  MP.pause = function () { media.delete(this); nativePause.call(this) }
  Object.defineProperty(MP, 'paused', { get() { return !media.has(this) }, configurable: true })
  async function syncMedia() {
    for (const e of document.querySelectorAll('video[autoplay],audio[autoplay]')) if (!e.__auto) { e.__auto = true; e.play() }
    const waits = []
    for (const [e, m] of media) {
      if (!nativePaused.call(e)) nativePause.call(e)
      const d = e.duration
      if (!isFinite(d) || !d) continue
      let t = m.from + (V - m.at) / 1000 * e.playbackRate
      if (t >= d) { if (e.loop) t %= d; else { media.delete(e); t = d; realTimeout(() => e.dispatchEvent(new Event('ended')), 0) } }
      if (Math.abs(e.currentTime - t) < 1e-4) continue
      if (e instanceof HTMLVideoElement) waits.push(Promise.race([new Promise(r => e.addEventListener('seeked', r, { once: true })), sleep(3000)]))
      e.currentTime = t
    }
    if (waits.length) await Promise.all(waits)
  }

  const macro = () => new Promise(r => { const c = new MessageChannel(); c.port1.onmessage = () => { c.port1.close(); r() }; c.port2.postMessage(0) })
  const kids = () => { const o = []; for (let i = 0; i < window.frames.length; i++) try { if (window.frames[i].__vt) o.push(window.frames[i].__vt) } catch {} return o }

  const vt = {
    // 推进到 ms 毫秒并画好这一刻的画面
    async step(ms) {
      runTimers(ms)
      const R = window === top && window.__render
      if (R && typeof R.seek === 'function') { try { await R.seek(ms / 1000) } catch (e) { fail(e) } }
      const batch = rafs; rafs = new Map()
      for (const f of batch.values()) call(f, V)
      await macro()
      syncAnimations(); syncSvg()
      await syncMedia()
      for (const k of kids()) await k.step(ms)
    },
    // 不截图，连续推进若干帧
    async run(from, to, fps) { for (let n = from; n < to; n++) await vt.step(n * 1000 / fps) },
    // 等待网页准备就绪；期间时间停在 0
    async boot(limit) {
      const t0 = RealDate.now(); let quiet = 0, seen = -1, ok = false, hook = null
      for (;;) {
        await vt.step0()
        const n = performance.getEntriesByType('resource').length + document.querySelectorAll('*').length
        const calm = document.readyState === 'complete' && document.fonts.status === 'loaded' && [...document.images].every(i => i.complete || i.loading === 'lazy')
        quiet = calm && n === seen ? quiet + 1 : 0; seen = n
        const R = window.__render
        if (R && !hook) { hook = {}; Promise.resolve(typeof R.ready === 'function' ? R.ready() : R.ready).then(() => { hook.ok = true }, e => { hook.ok = true; fail(e) }) }
        if (quiet >= 14 && (!R || hook.ok)) { ok = true; break }
        if (RealDate.now() - t0 > limit) break
        await sleep(35)
      }
      const R = window.__render
      if (R && typeof R.start === 'function') try { await R.start() } catch (e) { fail(e) }
      return ok
    },
    async step0() {
      runTimers(0)
      const batch = rafs; rafs = new Map()
      for (const f of batch.values()) call(f, 0)
      await macro(); syncAnimations(); syncSvg()
      for (const k of kids()) await k.step0()
    },
    // 供识别用：标题、时长、章节
    info() {
      const R = window.__render, num = v => { v = typeof v === 'function' ? v() : v; return isFinite(v) && v > 0 ? +v : null }
      const o = { title: document.title || '', hook: !!(R && typeof R.seek === 'function'), duration: R ? num(R.duration) : null, chapters: [], fps: R ? num(R.fps) : null, width: R ? num(R.width) : null, height: R ? num(R.height) : null, guessed: false }
      if (R && Array.isArray(R.chapters)) o.chapters = R.chapters.filter(c => c && isFinite(c.t)).slice(0, 60).map(c => ({ t: +c.t, name: String(c.name || '').slice(0, 40) }))
      if (!o.duration) {
        let end = 0
        for (const a of document.getAnimations?.() || []) { const e = a.effect ? +a.effect.getComputedTiming().endTime / 1000 : 0; if (isFinite(e)) end = Math.max(end, e) }
        const g = window.gsap?.globalTimeline?.totalDuration?.(); if (g && g < 7200) end = Math.max(end, g)
        for (const v of document.querySelectorAll('video')) if (isFinite(v.duration) && !v.loop) end = Math.max(end, v.duration)
        if (end >= .2) { o.duration = Math.round(end * 100) / 100; o.guessed = true }
      }
      return o
    },
  }
  Object.defineProperty(window, '__vt', { value: vt })
})()
