请把动画写成一个可以逐帧渲染成视频的单文件 HTML，直接给出完整源码。

硬性要求：
1. 只要一个 .html 文件。样式、脚本、图片（用 data URI）、字体全部写在里面，不联网也能运行。
2. 画面铺满整个窗口，按 1920×1080 设计，用 innerWidth / innerHeight 自适应；画布要乘以 devicePixelRatio，这样导出 4K 时依然清晰。
3. 画面只由时间 t（秒）决定：同一个 t 永远画出同一帧。不要逐帧累加状态，不要依赖实际耗时。随机效果用固定种子的伪随机函数。
4. 必须提供渲染接口 window.__render，字段如下：

window.__render = {
  duration: 60,                                   // 总时长，秒
  chapters: [{ t: 0, name: '开场' }],              // 可选，章节起点，秒
  ready: Promise.resolve(),                       // 字体、图片、预计算都完成后兑现
  start() { document.body.classList.add('rec') }, // 开始渲染时调用一次：隐藏播放按钮和进度条，停掉自动播放
  seek(t) { draw(t) },                            // 立刻画出第 t 秒的画面，可以跳到任意时刻
}

5. 平时直接用浏览器打开时也要能自动播放：用 requestAnimationFrame 按经过的时间调用同一个 draw(t)。调用 start() 之后，自动播放必须停止。
6. 字幕和讲解文字直接画在画面里，字号按 1920×1080 投影能看清来定，正文不小于 28 像素。
7. 切换和淡入淡出也按 t 计算，尽量不用 CSS transition 和 setTimeout。
8. 不要写网页内的声音，配音会在渲染时另外加入。
9. 不要省略代码，不要留占位内容。

我要的动画内容是：
