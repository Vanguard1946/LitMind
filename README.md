<h1 align="center">
  <img src="docs/images/litmind.svg" alt="LitMind · 个人文献库" width="100%">
</h1>

<p align="center">
  <strong>阅读时标记证据，写作时找回原文。</strong><br>
  Windows x64 · 免安装 · v0.3.0-dev 预览版
</p>

<p align="center">
  <a href="#快速开始">快速开始</a> · <a href="#从知识点找回原文">界面演示</a> · <a href="#与-ai-一起读论文">AI 接入</a> · <a href="docs/使用手册.md">使用手册</a>
</p>

LitMind 是一款本地个人文献管理工具。每篇论文都有一张卡片，汇集原文、自译版、阅读笔记和讨论。你可以给一条结论标上页码和图号，也可以把一个尚未解决的问题关联到多篇论文。文献库保存在自己的电脑上，不接入 AI 也能使用。

![LitMind 文献列表，按学科和原文状态筛选，分开显示个人阅读进度和 AI 阅读状态](docs/images/library.png)

*截图来自临时演示库。文献、作者和研究内容均为虚构，首次建库时列表为空。*

## 快速开始

1. **获取免安装版**。在仓库的 Releases 页面查找 `LitMind-Portable-v0.3.0-dev-win-x64.zip`。如果还没有发布包，可以[从源码运行](#从源码运行)。
2. **完整解压**到可写目录，保留 `_internal` 文件夹，双击 **`LitMind.exe`**。免安装版无需 Python 或 Node.js。若提示缺少 WebView2，可从[微软官网](https://developer.microsoft.com/zh-cn/microsoft-edge/webview2/)获取运行时。
3. **选择文献库**。首次使用请选择程序目录以外的空文件夹，点「创建新库」。已有库请选择包含 `03_数据库` 的根目录，点「打开已有库」。升级旧库前，请先完整备份并关闭旧版程序及 MCP 服务。
4. **导入第一篇论文**。将 PDF 拖入窗口，或点「添加文献」导入带配图的 Markdown 文件夹。打开卡片，校对题录，填入学科和关键词后保存。

学科列表会自动汇总已保存的分类。每篇文献可归入一个学科，用多个关键词标记细分主题。已有文献也可以通过「批量处理 → 设置学科」统一分类。

## 从知识点找回原文

写综述时，你只记得一篇论文比较了树荫和日照下的温度。作者当时是怎么布置测点的？

在「知识点」里搜索 `树荫 测点`，按「研究方法」筛选，就能找到测点如何配对的记录。再搜这篇论文的编号 `L000008`，可以一起查看方法、结论和研究局限。

![在知识点中搜索 L000008，查看研究方法、结论、局限和原文位置](docs/images/knowledge.png)

点击记录下方的出处，LitMind 会打开文献卡片并突出显示对应知识点。点「查看原文」，翻到 **PDF 第 4 页的图 3**，就能核对测点布局。

搜索范围是已保存的题录、笔记和知识点等文字，暂不检索 PDF 或 Markdown 附件全文。

<details>
<summary>查看文献卡片中的知识点和出处</summary>

<p align="center">
  <img src="docs/images/evidence.png" width="650" alt="文献卡片中高亮显示研究方法，保留原文页码、图号和用途">
</p>
</details>

| 要做的事 | 在 LitMind 中操作 |
| --- | --- |
| 对照原文和自译版 | 在「原文与译文」中添加自己的译文，两版共用题录和笔记。 |
| 追踪一个跨文献的问题 | 在「科学问题」或「科研灵感」中关联多个文献编号，持续补充进展。 |
| 找回改写前的笔记 | 打开「版本历史」，比较差异后恢复。恢复操作会生成一个新版本。 |
| 分享阅读成果 | 单篇导出 Markdown，或批量导出 ZIP。默认排除私人笔记、讨论和随记，分享前仍请检查自由填写的内容。 |

## 与 AI 一起读论文

LitMind 没有内置模型。你可以通过 **MCP** 让自己的 AI 客户端检索文献、查看 PDF 原页和 Markdown 配图，再用 **Skill** 告诉它如何核对出处、整理知识点和保存讨论。

先在桌面版选好库，再按 [AI 接入指引](docs/AI接入指引.md) 配置 `LitMind-MCP.exe` 和 [LitMind Skill](skills/litmind/SKILL.md)。桌面窗口关闭后，独立 MCP 仍可使用。切换或恢复文献库后，请重新连接 MCP。

接入后可以分两次提问，把编号换成自己的文献编号。

> 一起精读 L000008 的图 3。作者为什么要设置两组测点？先讨论，暂不写入文献库。

> 把刚才确认的测点设计整理为知识点，标明页码和图号。把还没解决的疑问单独记为科学问题。

外部 AI 会按所用客户端和模型服务的设置处理读取的内容。接入前请确认哪些论文和笔记可以交给该服务。

## 数据位置及备份

程序与文献库分开存放。桌面版和独立 MCP 共用程序目录中的 `config/library.json`。分享软件时请使用原始 ZIP，避免把自己的配置、缓存和日志一起发出。

**数据库备份不含附件。**「备份与恢复」会把题录、知识点、私人笔记、讨论和历史记录等保存到 `05_备份`。备份 ZIP 未加密。PDF、Markdown、配图和译文请另行备份，恢复数据库无法找回已经删除的附件。

[查看备份与恢复步骤](docs/使用手册.md#数据位置及备份) · [了解恢复时的检查与限制](docs/v0.3.0-数据库备份与恢复.md)

## 从源码运行

以下命令在项目根目录的 PowerShell 中执行。已测试 Python 3.13、Node.js 24 和 pnpm 11。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend run build
.\.venv\Scripts\python.exe -m backend.launch
```

启动后会打开本地网页。在服务窗口按 `Ctrl+C` 停止。

[开发与测试](docs/使用手册.md#开发与测试) · [Windows 免安装版构建与验收](docs/v0.3.0-Windows桌面版.md) · [技术架构](docs/技术架构设计.md)
