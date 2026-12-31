# 桌面版

[下载最新稳定版](https://github.com/jimohuaxue/Pixnix/releases/latest) · [查看构建记录](https://github.com/jimohuaxue/Pixnix/actions/workflows/desktop.yml)

| 系统 | 安装包 | 安装方式 |
| --- | --- | --- |
| Windows x64 | `Pixnix-windows-x64.exe` | 运行安装器，安装到当前用户目录 |
| Linux x64 | `Pixnix-linux-x64.AppImage` | 放在可写的固定目录，运行 `chmod +x Pixnix-linux-x64.AppImage` 后双击 |
| macOS Apple Silicon | `Pixnix-mac-arm64.pkg` | 用系统安装器安装，打开「应用程序 → Pixnix」 |
| macOS Intel | `Pixnix-mac-x64.pkg` | 同上，适用于 Intel Mac |

安装包自带 Chromium、Python 和 PDF 引擎，无需从终端启动 Web 服务。Linux 需要 GTK、桌面环境和 AppImage 运行支持。Windows 安装包没有 Authenticode 签名；Mac 应用使用本地临时签名，安装包没有 Developer ID 签名或公证。系统可能提示未知发布者或阻止安装。只从本仓库下载并核对 SHA-256；不要关闭系统的安全保护。组织设备无法安装时可先使用 Web 版。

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
3. 保存尚未提交的编辑，再确认安装。Windows、macOS 会退出应用并打开系统安装器，按提示完成安装。Linux 通过同目录临时文件替换当前 AppImage 并重启，请确保它所在的目录可写。更新不会把程序目录覆盖到资料库。

## 构建与发布

在目标平台使用 Python 3.12、Node.js 22.13+ 和 npm。Mac 需安装 Xcode 命令行工具。构建用的 Python 与最终自带的解释器相互独立。

```bash
npm ci
npm run build
npm --prefix desktop ci
python desktop/prepare.py
npm --prefix desktop test
npm --prefix desktop run pack
```

只在干净的源码目录构建。`desktop/runtime/`、`desktop/.build/` 和 `desktop/out/` 是生成目录，重新打包会替换这些内容。安装包位于 `desktop/out/`。构建使用固定版本的 [Python Build Standalone](https://github.com/astral-sh/python-build-standalone) 并校验下载摘要，依赖沿用仓库锁定版本；桌面版选择四个平台都有原生 wheel 的 PyMuPDF 1.28.2。Electron、Python 和各依赖的许可证随相应运行时分发。

维护者在 `desktop/` 运行 `npm version patch --no-git-tag-version` 更新桌面版本和锁文件。提交后在 Actions 选择 Desktop installers，默认只构建和测试；在 main 上勾选 publish 才会发布。也可以推送与桌面版本相同的 `vX.Y.Z` 标签触发发布。四个平台都通过安装及窗口验证后，工作流才会上传稳定版并核对附件摘要。已经发布的版本不要重复使用。
