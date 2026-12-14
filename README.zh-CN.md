<p align="center">
  <img src="docs/facetmark-cover-zh-CN.svg" width="100%" alt="facetmark — 本地优先的记忆书签检索与 MCP Agent 知识库">
</p>

<h1 align="center">Facetmark</h1>

<p align="center">
  <strong>记得一点内容，想不起标题？照样找回来 —— 本地优先的记忆书签引擎与 MCP Agent 知识库</strong>
</p>

<p align="center">
  <a href="README.md">English</a> ·
  <b>简体中文</b> ·
  <a href="https://88lin.github.io/facetmark/index.zh.html">🌐 在线文档官网</a> ·
  <a href="https://github.com/88lin/facetmark/releases">📦 下载安装包</a>
</p>

<p align="center">
  <a href="https://github.com/88lin/facetmark/actions/workflows/ci.yml"><img src="https://img.shields.io/badge/CI-passing-2563EB?style=for-the-badge&logo=githubactions&logoColor=white&labelColor=1D4ED8" alt="CI"></a>
  <a href="https://pypi.org/project/facetmark/"><img src="https://img.shields.io/pypi/v/facetmark?style=for-the-badge&color=5B3FD1&labelColor=462CB8" alt="PyPI"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.10%2B-0284C7?style=for-the-badge&logo=python&logoColor=white&labelColor=0369A1" alt="Python"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-0D9488?style=for-the-badge&logo=opensourceinitiative&logoColor=white&labelColor=0F766E" alt="License"></a>
</p>

> [!NOTE]
> **100% 本地优先、对浏览器只读、永不静默删除。** 全部数据保存在单个本地 SQLite 文件中；无 API Key 也能完成导入、关键词检索与会话整理。

---

## ✨ 核心亮点

| 能力模块 | 核心特性 |
| :--- | :--- |
| **🧠 四面记忆检索引擎** | 双 FTS5（中文分词 + 重叠三元组）+ **Contextual v2 内容向量**（融合目录/域名/类型上下文）+ 保存会话聚类 + 5 类关系图边扩展 + 时间衰减层。 |
| **🤖 13 工具 MCP Agent 中心** | 同时支持 `stdio` 与本机鉴权 HTTP，接入 Claude Desktop / Cursor / Codex；不仅能按记忆搜索与引用问答，还支持 Agent **批量整理文件夹与标签**（永不静默删除）。 |
| **🖥️ 四端统一 Porcelain & Obsidian 体验** | Tauri 2 Windows 桌面版 + React 19 工作台 + Manifest V3 浏览器扩展 + CLI；浅色光感柔彩瓷釉与深色黑曜镜面玻璃双主题，内置 **全局命令中心（`Ctrl+Shift+P`）**、**可折叠目录栏（`Ctrl+B`）**、**`J/K` 无缝连续预览**与**交互式 SVG 记忆关系星图**。 |
| **🌐 双通道代理抓取与 AI 摘要** | 服务端直抓 + 扩展协同读取登录墙/SPA；完整兼容 Clash/Mihomo/FlClash 双栈 Fake-IP（IPv4 + IPv6）与 DoH 自动回退；拦截 QuickSuite 等配置噪声；支持 OpenAI 兼容接口或免 Key 调用本机 **Codex / Claude Code / OpenCode** CLI。 |

---

## 🏗️ 架构一览

```mermaid
flowchart LR
    A["🌐 浏览器导入 / URL / 站点爬取 / 扩展"] --> B["📚 SQLite 书库"]
    B --> C["📄 双通道抓取 → 正文提取"]
    C --> D["🧠 AI 富集：标题 · 摘要 · 要点 · 实体"]
    D --> E["🔢 Contextual v2 向量 (sqlite-vec)"]
    B --> F["🗂️ 保存会话聚类 & 5 类关系图边"]
    E --> G["🔍 混合检索 + 图扩展 + 重排"]
    F --> G
    G --> H["🖥️ 桌面 / Web 工作台"]
    G --> I["🤖 13 工具 MCP Server (Agent)"]
```

---

## 📦 快速安装

### 1. Windows 桌面版（推荐）
从 [GitHub Releases](https://github.com/88lin/facetmark/releases) 下载最新 `facetmark-*-windows-x64-setup.exe`（无需安装 Python、Node 或 Rust，动态页面自动复用系统 Edge/Chrome，安装包已瘦身约 124 MB）。

### 2. Python / CLI / 本地 Web 服务
```bash
pip install facetmark             # 或 uv pip install facetmark
facetmark demo                    # 不联网、不要 Key，离线跑一遍完整演示

facetmark import bookmarks.html   # 导入 Chrome/Edge/Firefox/Safari 书签（只读不写回）
facetmark index                   # 抓取正文 → AI 摘要 → 向量索引 → 会话与图谱
facetmark serve                   # 启动本地工作台：http://127.0.0.1:8787/app
```

### 3. Docker Compose
```bash
docker compose up -d              # 非 root 容器，默认仅绑定 127.0.0.1:8787，数据卷 /data
```

### 4. 浏览器扩展（Manifest V3）
在 [GitHub Releases](https://github.com/88lin/facetmark/releases) 下载 `facetmark-extension-*.zip` 解压加载：支持 `Ctrl+Shift+K` 弹窗两段式检索（`↑/↓` 选结果）、地址栏 `fm` 快捷搜索、右键一键保存与后台队列抓取登录墙页面。

---

## 🤖 接入 MCP Agent（13 个工具 + 3 种资源）

在桌面端「设置 → MCP」开启本机 HTTP 服务并一键复制配置，或在 Claude Desktop / Cursor 中直接配置 `stdio`：

```json
{
  "mcpServers": {
    "facetmark": {
      "command": "facetmark",
      "args": ["mcp"]
    }
  }
}
```

| 分类 | MCP 工具 | 能力说明 |
| :--- | :--- | :--- |
| **记忆检索与问答** | `search_bookmarks` / `get_bookmark` / `synthesize` / `suggest_from_context` / `check_link_health` / `save_bookmark` | 支持模糊记忆查询与结构化语法、带引用综合回答、上下文零模型推荐、链接健康检测、新增书签。 |
| **保存会话与图谱** | `list_sessions` / `get_session` / `find_related` | 按当时一起保存的批次找回书签，沿 `session` / `semantic` / `supersession` / `same_domain` / `anchor_sibling` 边探索关联。 |
| **Agent 批量整理** | `list_taxonomy` / `update_bookmark` / `organize_bookmarks` / `manage_taxonomy` | 查看目录与标签分布，安全批量移动文件夹、增删标签、重命名/合并分类；**绝不静默删除任何书签**。 |

---

## ⌨️ 高效键盘流与查询语法

- **全局快捷键**：`Ctrl+K` 聚焦搜索 · `Ctrl+Shift+P` 打开快捷命令中心 · `Ctrl+B` 收起/展开目录栏 · `J / K` 无缝连续切换上一条/下一条书签预览 · `Esc` 关闭浮层。
- **结构化查询语法**：支持 `domain:github.com`、`folder:数据库`、`tag:AI`、`after:30d`、`added:2026-01..2026-06`、`-pinterest`、`"精确短语"`、`sort:date` 等组合，与自然语言混合使用。

---

## 📊 诚实的离线评测（W1–W4）

Facetmark 内置完整的离线消融评测框架（`facetmark eval`），每个默认开关都由预注册实验决定——**输掉的机制默认关闭并公开数据**：
- 单一内容向量（0.643 Recall@5）在 479 条真实查询上显著优于平权四面 RRF 融合（−5.4pp）；
- 一跳图扩展（+2.09pp，10 胜 0 负）与重排（Recall@1 +4.80pp）经实测保留开启；
- 完整实验协议与逐项数据见 [在线实测页](https://88lin.github.io/facetmark/measured.zh.html) 与 [ROADMAP.md](ROADMAP.md)。

---

## 📚 延伸文档

- [在线官网与完整使用指南](https://88lin.github.io/facetmark/index.zh.html) · [视觉设计规范 (DESIGN.md)](DESIGN.md) · [更新日志 (CHANGELOG.md)](CHANGELOG.md)
- [模型接入对照](docs/model-access.md) · [本机 Agent 接入](docs/local-agents.md) · [Karakeep 搜索桥接](docs/karakeep.md)

---

## 📄 License & Star History

基于 [MIT License](LICENSE) 开源。

<p align="center">
  <a href="https://star-history.com/#88lin/facetmark&Date">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=88lin/facetmark&type=Date&theme=dark" />
      <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=88lin/facetmark&type=Date" />
      <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=88lin/facetmark&type=Date" />
    </picture>
  </a>
</p>
