# Facetmark

[English](README.md) · **简体中文** · [官网与文档](https://88lin.github.io/facetmark/index.zh.html) · [下载](https://github.com/88lin/facetmark/releases/latest) · [参与开发](CONTRIBUTING.md)

**把收藏时的那句话，变成下次能搜到的线索。** Facetmark 是一个本地优先的个人书签库。用浏览器扩展保存页面，在 Windows 桌面或网页工作台里搜索、对照原文、写笔记。导入、关键词检索和整理都可以不接模型。

[![CI](https://github.com/88lin/facetmark/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/88lin/facetmark/actions/workflows/ci.yml) · [MIT](LICENSE) · [更新记录](CHANGELOG.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/landing/assets/workbench-zh-dark.png">
  <img src="docs/landing/assets/workbench-zh-light.png" width="100%" alt="合成示例库中的文件夹、搜索结果和打开的阅读器">
</picture>

*图为[合成示例库](docs/landing/assets/workbench-provenance.md)。使用 [v2.6.0](https://github.com/88lin/facetmark/releases/tag/v2.6.0) 的工作台和配套扩展体验以下操作。*

## 先找回一条收藏

1. 在「新增收藏」或扩展里贴入或打开一篇文章。在「为什么收藏」写下 **下次排查夜间备份超时**。这句话会存进个人笔记。
2. 回到「我的收藏」，用关键词搜索 **夜间备份**。不记得站点、标题也能搜。若记得保存时间，可加上 `added:<7d` 缩小范围。
3. 打开预览核对笔记和已保存的正文。正文命中时可以从片段回到文中，点标题则在原网站打开。只保存了网址的条目，可以随后补存正文。
4. 选中已保存原文里的一段话，点击底部的 **摘入笔记**，在引文下写下自己的想法。草稿留在本机，点「保存笔记」后可用关键词找回。

常用操作见[收藏、阅读与同步](docs/library-management.md)和[查询语法](docs/query-language.md)。

## 选择一种安装方式

### Windows x64

从 [Releases](https://github.com/88lin/facetmark/releases/latest) 下载以 `windows-x64-setup.exe` 结尾的安装包。它包含离线 WebView2 运行时，无需另装 Python 或 Node。当前安装包未签名，Windows 可能提示未知发布者。可先用 PowerShell 的 `Get-FileHash` 与同版 `SHA256SUMS.txt` 核对。

### Python 3.10+ 与本机网页

在新的虚拟环境中安装 GitHub Release 的 wheel。`facetmark demo` 用内置示例离线演示命令行检索。

```sh
python -m pip install https://github.com/88lin/facetmark/releases/download/v2.6.0/facetmark-2.6.0-py3-none-any.whl
facetmark demo
```

将浏览器导出的 HTML 放到当前目录，替换下面的文件名。导入只读原文件，启动服务后打开 [本机工作台](http://127.0.0.1:8787/app)。

```sh
facetmark import bookmarks.html
facetmark serve
```

### Docker Compose

在本仓库根目录执行 `docker compose up -d --build`。打开同一个[本机工作台](http://127.0.0.1:8787/app)。[默认配置](compose.yml)只向本机发布端口，将书库保存在 `facetmark_data` 卷的 `/data`。同一端口同时只运行一个实例。

## 从浏览器保存

下载与服务匹配的 `facetmark-extension-*.zip`，解压，在 Chrome 或 Edge 的扩展管理页打开开发者模式，选择「加载已解压的扩展程序」。运行本机服务，在扩展设置里填写服务地址和配对令牌。

- 在弹窗中选择保存链接或连正文一起保存。登录后可见的页面可能包含私人内容，保存正文前请先检查页面。
- 在地址栏输入 <kbd>fm</kbd> 后按空格搜索，弹窗用 ↑ / ↓ 选择，Enter 打开。默认快捷键为 <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>K</kbd>，可能需要在浏览器里重新分配。
- 如果保存被排队，检查服务和配对状态，再看队列回执。旧服务无法接收收藏理由时，请同步更新服务和扩展。

## 资料、模型与备份

| 任务 | 做法 |
| --- | --- |
| 找到数据 | 由 `FACETMARK_DATA_DIR` 指定。默认在 Windows 的 `%LOCALAPPDATA%\facetmark` 或其他系统的 `$XDG_DATA_HOME/facetmark`，未设置 XDG 时为 `~/.local/share/facetmark`。用 `facetmark config path` 查看配置位置。 |
| 离线查找 | `facetmark search --quick "夜间备份"` 走本地词面检索。普通导入不会替你取回所有正文。 |
| 生成摘要或做语义检索 | [对话和向量连接](docs/model-access.md)可分开配置。先测试并保存连接，再处理少量条目。`facetmark index` 可能访问原站和模型服务。更换向量模型或维度后需要重新索引。也可配置[本机 Agent](docs/local-agents.md)。 |
| 迁移书库 | `facetmark export library.json --full` 可包含正文、笔记、摘要和范围内的对话，按敏感文件保管。在独立数据目录用 `facetmark import library.json` 试恢复。向量需要重建。共享文件夹只同步书签元数据，不能替代备份。 |

采集网页会访问原站。使用外部模型时，相应查询和页面材料会发给你选择的服务。应用不会主动把个人笔记加入摘要提示词或共享文件夹。导出、备份、主动粘贴到聊天中的文字仍需自行保护。详见[安全说明](SECURITY.md)。

## 接入其他工具

已安装 CLI 且客户端能找到可执行文件时，可在支持 MCP 的客户端添加 stdio 配置。

```json
{
  "mcpServers": {
    "facetmark": { "command": "facetmark", "args": ["mcp"] }
  }
}
```

客户端可以搜索、读取和更改书签。只连接你信任的客户端，并检查工具授权。另见 [MCP 与 HTTP 接口](https://88lin.github.io/facetmark/guide.zh.html#mcp)和 [Karakeep 集成](docs/karakeep.md)。

## 检索依据与参与

关键词是工作台的起点。默认语义检索使用内容向量，另列一跳关联结果，并对冷链接降权。[W1 实验](docs/gate-w1.md)在同一资料库的 479 条查询上测得内容向量的 Recall@5 为 0.643，四路融合为 0.635。数据集和配置都会影响结果。

[提交问题](https://github.com/88lin/facetmark/issues)时请使用可复现的合成数据，附版本、平台和操作步骤。安全问题请用[私密报告](https://github.com/88lin/facetmark/security/advisories/new)。开发和测试见[贡献指南](CONTRIBUTING.md)。
