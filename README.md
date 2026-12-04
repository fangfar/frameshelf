# FrameShelf（画格）

在 Windows x64 上，把 `FrameShelf.exe` 放到可写文件夹，双击即可在默认浏览器打开工作台。已有图库时，把 EXE 放在与 `素材库`、`工作台数据` 同级的位置。照片和记录保存在 EXE 旁边。关闭浏览器后工作台仍在后台运行，再次双击会打开正在运行的工作台。要完全退出 EXE 版，可在任务管理器中结束 `FrameShelf.exe`。

从源码运行需要 Python 3.12 或更高版本及 Pillow。安装 Pillow 后双击 `参考工作台.pyw`，或在项目根目录运行 `python 参考工作台.pyw`。

在 Windows x64 上自行打包时，在干净的 Python 3.12 虚拟环境中运行 `python -m pip install pyinstaller pillow playwright`，再在项目根目录运行 `python -m PyInstaller FrameShelf.spec`。构建会下载并校验固定版本的 yt-dlp，输出 `dist/FrameShelf.exe`。EXE 内含 Python、图片处理库和视频解析工具。部分视频功能仍用到电脑上的 Chrome、FFmpeg 或 JavaScript 运行环境，见下文。

首次启动会创建空图库目录。把自己的原图放进 `底片/` 或 `待审查原图/`。已分类的参考图可以放进 `素材库/` 对应的类别目录，刷新工作台即可查看。已有图库时可以继续使用原来的目录和记录。

Android 应用首次安装显示空图库，可导入工作台导出的手机素材包，或连接已配对的电脑同步。构建和使用方法见 [绘图组合](mobile/README.md)。

## 解析视频并保存到底片

在电脑工作台顶部点「解析视频」，粘贴公开作品链接或带链接的分享文案。勾选所需文件后点「下载到底片」，再点「查看本次文件」可打开作品目录。

- 抖音支持视频、封面和图文照片。解析动态加载的作品时需要电脑上安装 Google Chrome。从源码运行还需要安装 Playwright，可运行 `python -m pip install playwright`。
- B站、小红书、YouTube、TikTok 和 Vimeo 支持公开视频和可获取的封面。从源码运行时，用 `python -m pip install -U "yt-dlp[default]"` 安装解析器。部分视频需要将 FFmpeg 加入 PATH 以合并音频和画面。YouTube 可能需要 PATH 中的 Node.js 22+ 或 Deno。 [yt-dlp](https://github.com/yt-dlp/yt-dlp)

同一作品保存在 `底片/平台/作者/作品编号/`。底片的视频卡片优先显示已保存的封面，其次显示视频画面。点卡片即可播放。同一文件重复下载会显示「已存在」，下载失败的项目会保留勾选，方便重试。

## 本地与云端协作

本地和云端统一从 GitHub 的 main 开工。改动前执行 git fetch origin，检查本地未提交改动，再快进到 origin/main。提交前逐项检查暂存文件和新增工具内容，推送前再次拉取并核对远端。远端有新提交时先整合和验证，再推送，保留双方改动。

仓库只收工具源码、构建配置、测试和公开使用说明。素材、导出包、图库数据、审核记录、私人笔记、密钥、个人路径和内部历史留在各自本机。测试用临时数据。
