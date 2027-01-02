<p align="center"><img src="docs/pixnix.svg" width="100%" alt="Pixnix · Local-first paper library"></p>

<p align="center"><strong>读论文，沿着引用找到下一篇。</strong></p>
<p align="center">本地文献库 · 双语 PDF 阅读 · 论文关系图 · 可选 AI</p>

## 桌面版下载

[Windows x64](https://github.com/jimohuaxue/Pixnix/releases/latest/download/Pixnix-windows-x64.exe) · [Mac Apple Silicon](https://github.com/jimohuaxue/Pixnix/releases/latest/download/Pixnix-mac-arm64.pkg) · [Mac Intel](https://github.com/jimohuaxue/Pixnix/releases/latest/download/Pixnix-mac-x64.pkg)

Linux x64：[Debian / Ubuntu · DEB](https://github.com/jimohuaxue/Pixnix/releases/latest/download/Pixnix-linux-x64.deb) · [Arch · PKG](https://github.com/jimohuaxue/Pixnix/releases/latest/download/Pixnix-linux-x64.pkg.tar.zst) · [AppImage](https://github.com/jimohuaxue/Pixnix/releases/latest/download/Pixnix-linux-x64.AppImage)

桌面版自带运行环境。Windows 和 Linux 未签名，macOS 未公证。安装前请核对 [SHA256SUMS.txt](https://github.com/jimohuaxue/Pixnix/releases/latest/download/SHA256SUMS.txt)。[所有版本](https://github.com/jimohuaxue/Pixnix/releases) · [自动构建](https://github.com/jimohuaxue/Pixnix/actions/workflows/desktop.yml)

在「设置 → 常规 → 检查更新」手动升级。首次使用桌面版会新建独立文献库。[安装与迁移](docs/desktop.md)

## 从源码启动 Web 版

Linux 上准备好 Git、[uv](https://docs.astral.sh/uv/)、Node.js 22.13+ 和 npm。

```bash
git clone https://github.com/jimohuaxue/Pixnix.git && cd Pixnix
./setup.sh
./start.sh
```

打开 [127.0.0.1:7331](http://127.0.0.1:7331/#/library)，拖入 PDF、BibTeX 或 RIS。小说和漫画可直接导入 EPUB、MOBI 或 CBZ。首次启动是空库，不需要注册或配置模型。

## 从一篇论文开始

- **读原文** · 对照译文，框选图表，给关键段落划线、写批注。全文检索能跳回原页。
- **看关系** · 打开「论文地图」，沿引用、同处被引或相似主题找相关工作。点击连线查看依据。
- **写综述** · 把原文存成证据卡，勾选多篇论文的片段一起提问，按来源编号回查。支持导出 Markdown、Excel 和 Word 书目。
- **整理文献** · 顶栏「AI 对话」支持围绕题录连续提问、调整分类和标签建议。发送前预览，勾选后应用，支持撤销。
- **阅读电子书** · 在独立封面书架管理小说和漫画。自选单栏、双页和正文宽度，按住 Ctrl 滚动滚轮调字号或缩放漫画。

![论文地图：用演示文献查看引用路径](docs/atlas.png)

## 数据与隐私

论文、译文和笔记默认保存在本机 `data/`。阅读、全文检索和论文地图都能离线使用。在线查题录、查开放全文分别使用 Crossref 和 OpenAlex。

想用 AI，在左下角配置一个 OpenAI 兼容 API。发送前可核对资料范围。密钥保存在本机，**不要分享 `data/` 或将服务暴露到公网**。

[使用指南](docs/guide.md) · [Word 引用](word/README.md) · [Firefox 采集器](docs/guide.md#导入与阅读) · [AGPL-3.0](LICENSE)
