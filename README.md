# 显影 · Xianying

把网页动画做成可以直接插入 PPT 的视频。将 HTML 或 SVG 拖进显影，选好时间段和清晰度，程序会在本机逐帧绘制画面，再交给 FFmpeg 编码。导出时可以切到其他窗口，无需录屏。

**[下载 Windows 64 位安装包](https://github.com/jackelinvaldin/Xianying/releases/latest/download/Xianying-Setup-x64.exe)** · [版本说明与校验值](https://github.com/jackelinvaldin/Xianying/releases/latest) · [使用说明](使用说明.md) · [我的资源](https://www.xiaolan520hi.xyz/resources)

![显影预览《星海航行》，下方时间轴按章节标记，右侧为视频导出设置](docs/xianying.jpg)

## 第一次导出

1. 在 Windows 10 或 11 上安装显影，保留 Edge 或 Chrome。安装版自带 Python 运行环境和 FFmpeg，无需管理员权限。
2. 下载 [《星海航行》示例](https://github.com/jackelinvaldin/Xianying/releases/latest/download/Stellar-Voyage.html)，把 HTML 文件拖进窗口。也可以打开自己的 SVG、项目文件夹或 ZIP，或直接粘贴 HTML 源码。
3. 在“导出范围”里选第二章“穿越山谷”，或拖动底部胶片两端的白色手柄。选择 MP4、1080p、30 帧，点击“开始渲染”。
4. 成片默认保存在系统“视频”目录下的“显影”文件夹。可以在右侧“保存到”更换目录。

## 选哪种格式

| 用途 | 格式 | 建议 |
| --- | --- | --- |
| 课件、答辩、讲解视频 | MP4 | 1080p、30 帧，画质选“高”。可单独加入配音并调节音量 |
| 大屏展示 | MP4 | 选择 4K，建议先截取一小段检查文字和构图 |
| 聊天或文档里的短动画 | GIF | 480p、20 帧，建议控制在 15 秒内 |
| 后期合成 | PNG 序列 | 每帧保存为一张无损图片，可导入剪辑软件 |

可选横屏、竖屏、正方形和 4∶3。MP4 与 PNG 序列最高支持 4K、60 帧，GIF 最高支持 720p、25 帧。工具不采集网页原声，只有 MP4 支持添加外部音轨。

## 让动画支持拖动预览和分章导出

普通网页动画可以从头逐帧推进。如果能编辑源码，建议提供 `window.__render`，用秒数直接计算每一帧。这样就能跳到任意时刻、按章节截取，并行渲染不同片段。

```js
window.__render = {
  duration: 12,
  chapters: [
    { t: 0, name: '启航' },
    { t: 4, name: '穿越山谷' },
    { t: 8, name: '飞向星环' }
  ],
  ready: document.fonts.ready,
  start() { playing = false; cancelAnimationFrame(frame) },
  seek(t) { draw(t) }
}
```

[完整的单文件示例](examples/星海航行.html) 展示了自动播放和逐帧绘制如何共用一个 `draw(t)`。如果用 Claude 生成动画，可以先在显影中点击“复制源码要求”，再补充想要的画面。也可直接查看[源码要求](给%20Claude%20的源码要求.md)。

请只打开可信的项目。HTML 中的脚本会在浏览器里执行，外部素材可能发起网络请求。若要离线渲染，请把依赖的图片、字体和脚本随项目一起保存。Web Worker 内部的计时可能与画面不同步。

## 从源码运行

推荐使用 64 位 Python 3.12（含 Tk）和 Edge 或 Chrome。下载并解压源码后，在仓库根目录运行以下命令。

```powershell
python -m pip install imageio-ffmpeg
python -B 程序/main.py
```

也可双击 `启动渲染工具.bat`。如果已在 PATH 中配置 FFmpeg，或已将 `ffmpeg.exe` 放进 `程序` 目录，可以跳过安装依赖。源码版将结果保存到 `成片`，在 `数据` 里保存设置、近期项目副本和窗口缓存。

### 构建 Windows 安装包

安装 Inno Setup 6，确认其 `Languages` 目录中有 `ChineseSimplified.isl`。如果安装位置不在默认目录或 PATH 中，将环境变量 `INNO_SETUP_DIR` 设为 `ISCC.exe` 所在目录。

```powershell
python -m pip install pyinstaller imageio-ffmpeg
python 打包/build.py
```

生成的安装程序位于 `安装包` 目录。编码器和打包工具的来源见[第三方组件说明](打包/第三方组件说明.txt)。
