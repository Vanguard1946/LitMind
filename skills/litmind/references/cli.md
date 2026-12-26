# 备用 CLI

本页仅适用于源码开发环境。Windows 免安装版请从程序目录的 `docs/AI接入指引.md` 核对独立 MCP 接入。

搜索支持编号和位置组合，例如 `knowledge "L000012 PDF 4"`。原文版本待复核时，只有对照当前原文核实全部定位和结论后才在 update 中显式提交 `"confirm_review":true`。遇到 DOI 冲突请在网页核对合并预览。

从已配置的 LitMind 源码目录运行。用项目自己的虚拟环境，确保数据目录与网页相同。若不知道源码或个人库的位置，先定位用户的已有配置，不要在其他项目中随意新建空库。

```powershell
.\.venv\Scripts\python.exe -m cli search "研究方法"
.\.venv\Scripts\python.exe -m cli knowledge "样本"
.\.venv\Scripts\python.exe -m cli get L000001
.\.venv\Scripts\python.exe -m cli sources L000001
.\.venv\Scripts\python.exe -m cli update L000001 --input review.json
```

update 的 JSON 只提交最新 version 和要修改的字段，例如 `{"version":2,"meta":{"year":"2024"}}`。列表和讨论正文须先合并再提交。只有用户确认修改或删除旧知识点时才传顶层 `"replace_points":true`。协同精读的定向修订和笔记写入请使用 MCP 的 `save_close_reading`。不要用 CLI 覆盖用户的个人笔记。临时草稿留在私人数据目录，写入后用 get 验证。

`sources` 列出该篇 MD、配图和 PDF。仅直读列出的本地附件，打开配图前核实路径在当前文献目录内。不能查看图像时说明缺口。用 `import` 指定 PDF 或 MD 文件夹，补件加 `--attach-to L000001`。收件箱顶层条目新增或补件成功后会移入原文收藏。其他目录导入仅复制。检查 warning，勿自行删除残留文件。v0.3.0 的 `backup` 只保存数据库，不含附件。用 `check-attachments` 单独核对附件，`preview-backup 文件名.zip` 查看恢复影响。恢复由用户在网页确认。旧版备份标有 `INCOMPLETE` 时报告受影响编号，不能当作完整备份。可用 `verify-backup` 校验 ZIP 或刚解压的目录。
