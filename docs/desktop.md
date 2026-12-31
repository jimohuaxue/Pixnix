# 桌面版

[下载最新稳定版](https://github.com/jimohuaxue/Pixnix/releases/latest) · [查看构建记录](https://github.com/jimohuaxue/Pixnix/actions/workflows/desktop.yml)

| 系统 | 安装包 | 安装方式 |
| --- | --- | --- |
| Windows x64 | `Pixnix-windows-x64.exe` | 运行安装器，安装到当前用户目录 |
| Debian / Ubuntu x64 | `Pixnix-linux-x64.deb` | `sudo apt install ./Pixnix-linux-x64.deb` |
| Arch Linux x86_64 | `Pixnix-linux-x64.pkg.tar.zst` | `sudo pacman -U ./Pixnix-linux-x64.pkg.tar.zst` |
| Linux x64 | `Pixnix-linux-x64.AppImage` | 放在可写的固定目录，运行 `chmod +x Pixnix-linux-x64.AppImage` 后双击 |
| macOS Apple Silicon | `Pixnix-mac-arm64.pkg` | 用系统安装器安装，打开「应用程序 → Pixnix」 |
| macOS Intel | `Pixnix-mac-x64.pkg` | 同上，适用于 Intel Mac |

安装包自带 Chromium、Python 和 PDF 引擎，无需从终端启动 Web 服务。Linux 需要 GTK 桌面及 Chromium 沙箱支持；仅 AppImage 需要 AppImage 运行支持。DEB 和 Arch 包安装到 `/opt/pixnix`，从应用菜单或用 `pixnix` 启动，不提供 apt 或 pacman 软件源。Windows 和 Linux 包未签名；Mac 应用使用本地临时签名，安装包没有 Developer ID 签名或公证。系统可能阻止安装。不要关闭系统的安全保护，组织设备无法安装时可先使用 Web 版。

## 安装前检查 SHA-256

从同一条 [Release](https://github.com/jimohuaxue/Pixnix/releases) 下载所需的安装包和 `SHA256SUMS.txt`，保持原文件名，放进同一个空目录。先核对，再安装。

- Linux：在该目录执行 `sha256sum --check --strict --ignore-missing SHA256SUMS.txt`。确认自己下载的文件名后面显示 `OK` 或「成功」。下载了全部文件时去掉 `--ignore-missing`。
- macOS：运行 `shasum -a 256 Pixnix-mac-arm64.pkg`（Intel 请替换文件名）。Windows PowerShell：`Get-FileHash .\Pixnix-windows-x64.exe -Algorithm SHA256`。与清单同名行的 64 位十六进制值比对，忽略大小写。

校验值不一致时不要安装。SHA-256 能检测损坏和文件不匹配，不能替代独立的发布者签名。

## 数据与迁移

桌面应用单独启动回环服务，不连接已有的 Web 进程。文献库与程序分开保存，退出桌面应用会停止其服务，先保存草稿，等待后台任务完成。首次启动的默认目录：

- Windows：`%APPDATA%\Pixnix\library`
- macOS：`~/Library/Application Support/Pixnix/library`
- Linux：`$XDG_CONFIG_HOME/Pixnix/library`，通常为 `~/.config/Pixnix/library`

实际路径见「设置 → 高级」。从 Web 版迁移时，在原库导出 SQLite 备份，放入一个单独的空文件夹并命名为 `library.sqlite3`。在桌面版「设置 → 高级」检查并选择这个目录，确认后重启。不要直接复制正在使用的数据库，不要让两个版本同时写同一个库。密钥不会随备份迁移。

桌面版的检索、PDF 阅读、批注、题录和引用等与 Web 共用代码。Firefox 采集器与 Word 任务窗格仍使用原来的 Web 服务；DOCX 书目导出无需 Word。Typst 的隔离编译依赖 Linux 的沙箱工具，不在其他平台执行未隔离的编译。远程备份另需 rclone。

## 手动更新

进入「设置 → 常规 → 检查更新」。没有定时检查，也不会在打开应用时下载更新。仅查询本仓库的最新稳定版，不上传文献或模型设置。检查更新使用桌面进程的网络连接，不使用文献库的模型代理。

1. 核对目标版本和大小，确认后下载本机对应的安装包。
2. 下载器用 GitHub Release API 提供的长度和 SHA-256 核对文件，不信任发布说明中的链接。校验不通过时不安装。校验依赖 GitHub 和仓库权限，不替代操作系统的发布者签名。
3. 保存尚未提交的编辑。Windows、macOS 在确认后退出并打开安装器；AppImage 在确认后替换当前文件并重启。DEB 和 Arch 只下载同种格式，校验后显示文件位置；退出 Pixnix 后在该目录用上表的命令升级。应用不会自行提权或替换包管理器维护的文件。数据与程序分开保存。

## 构建与发布

在目标平台使用 Python 3.12、Node.js 22.13+ 和 npm。Mac 需安装 Xcode 命令行工具。构建用的 Python 与最终自带的解释器相互独立。

```bash
npm ci
npm run build
npm --prefix desktop ci
python desktop/prepare.py
npm --prefix desktop test
npm --prefix desktop run pack  # Windows、macOS 或仅构建 Linux AppImage
```

只在干净的源码目录构建。`desktop/runtime/`、`desktop/.build/` 和 `desktop/out/` 是生成目录，重新打包会替换这些内容。安装包位于 `desktop/out/`。构建使用固定版本的 [Python Build Standalone](https://github.com/astral-sh/python-build-standalone) 并校验下载摘要，依赖沿用仓库锁定版本；桌面版选择四个平台都有原生 wheel 的 PyMuPDF 1.28.2。Electron、Python 和各依赖的许可证随相应运行时分发。

Linux x86_64 同时生成 AppImage、DEB、Arch 包和 `SHA256SUMS.txt` 时，把最后一行换成 `npm --prefix desktop run pack:linux`。需要 Bash、curl、tar、sha256sum 和 desktop-file-utils，打包脚本会下载固定版本的 nFPM 并校验摘要。用 `python desktop/test/linux_packages.py` 解包并验证，需要 dpkg-deb、pacman、bsdtar、zstd、xvfb-run、xauth、httpx 和 PyMuPDF。

PR 自动运行检查。推送到 main 或手动运行「Desktop installers」会构建测试包，Actions 产物保留 7 天，下载需要登录。正式发布前在 `desktop/` 运行 `npm version patch --no-git-tag-version` 更新桌面版本和锁文件。推送匹配该版本的 `vX.Y.Z` 标签，或在 main 手动勾选 publish，才触发发布。六个安装包全部通过检查后，工作流汇总 SHA-256，在草稿中复核每个附件的大小和摘要，再公开 Release。不要重复使用已发布的版本号。
