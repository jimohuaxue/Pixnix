# Pixnix 使用指南

## 导入与阅读

- 拖入 PDF，或从「添加文献」导入 BibTeX、RIS。先有题录时，用收件箱预览 PDF 再确认关联。不同版本分别保留批注和译文。
- Firefox 140+：在 `about:debugging#/runtime/this-firefox` 临时载入 `firefox/manifest.json`。在论文网页按 `Alt+Shift+P`，核对字段再保存。采集器使用本机默认端口 7331。
- 「编辑题录 → AI 辅助匹配」也能手动使用。优先按 DOI 核对，其次用题名。查 Crossref 和发送给模型分别确认。AI 只选候选，不直接改库。勾选字段后，点「填入勾选字段」再保存。
- 刊名缩写可在本机匹配。期刊识别图由程序生成，不是出版商封面。可上传自己的封面。部分期刊附带有年份和出处的影响因子快照，并非论文发表当年的评分。
- 阅读时按住鼠标中键拖动 PDF。点已有高亮可取消划线；`Ctrl+Z` 撤销，`Ctrl+Shift+Z` 重做。

## 查证与引用

在论文地图点击连线，查看直接引用或同一处被引用的依据。虚线表示文本主题相似，不能证明两篇论文有引用关系。没有正文的条目可以画图，但不能作为全文问答的证据。

联合问答只使用你勾选的片段。按 `[S1]` 等编号返回原文，核对结论再保存笔记。图像和公式识别需要所选 API 支持图片输入。模型可能误读符号或数值。

文献列表可以直接生成 DOCX 书目。需要在 Word 里插入引用时，参见 [Word 任务窗格](../word/README.md)。Typst 笔记的本机预览和导出需要 `typst`、`bwrap`、`prlimit`、中文字体和可用的用户命名空间。

## 保存与备份

服务只监听回环地址。修改端口可运行 `PIXNIX_PORT=7400 ./start.sh`。默认库在 `data/library.sqlite3`，也可用 `PIXNIX_HOME` 指定独立目录。关闭终端前用 `Ctrl+C` 停止服务。

用「备份文献库」导出 SQLite 快照。快照包含论文和批注，未加密，不包含模型连接密钥。恢复时先在空目录验证，别覆盖正在使用的库。远程备份需安装 rclone，可在 Linux x86_64 运行 `./setup-backup.sh`。

AI 功能共用所选 API。论文问答可能发送题名、相关段落、问题与近期对话；选词翻译会附带部分上下文。模型密钥以明文保存在本机私有文件中。在线查找、外部模型与网盘备份各自访问对应服务，使用前请确认资料允许外发。

## 开发

运行 `./setup.sh` 后，前端用 `npm run check` 和 `npm run build`，后端用 `.venv/bin/ruff check pixnix tests`。浏览器测试读取构建后的 `dist/`。

```bash
.venv/bin/python -m playwright install chromium
.venv/bin/python -m pytest -q
```

可用 `PIXNIX_CHROME` 指定 Chromium 可执行文件。部分集成测试需要额外的本机工具或可选样本。测试请用独立目录，不要指向自己的资料库。

## 许可

Pixnix 原创代码和图示采用 [GNU AGPL v3.0](../LICENSE)（AGPL-3.0-only）。第三方组件保留各自的许可。PDF 处理使用 [PyMuPDF](https://github.com/pymupdf/PyMuPDF) 和 [PDF.js](https://github.com/mozilla/pdf.js)，排版使用 [KaTeX](https://katex.org/)。[CSL 样式](https://github.com/citation-style-language/styles) 来自 `citeproc-py-styles`，各样式的作者、来源和许可见其 XML 元数据。出版物名称、期刊指标及来源链接仅供核对，权利归相应权利人。示意图使用虚构文献。
