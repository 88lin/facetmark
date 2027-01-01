<p align="center">
  <img src="docs/facetmark-cover-zh-CN.svg" width="100%" alt="facetmark — 本地优先的记忆书签检索引擎与 MCP Agent 知识库">
</p>

<h1 align="center">🔖 Facetmark</h1>

<p align="center">
  <strong>记得一点内容，想不起标题？照样找回来 —— 本地优先的四面记忆书签引擎与 MCP Agent 知识库</strong>
</p>

<p align="center">
  <a href="README.md">English</a> ·
  <b>简体中文</b> ·
  <a href="https://88lin.github.io/facetmark/index.zh.html">🌐 官网与文档</a> ·
  <a href="https://github.com/88lin/facetmark/releases">📦 下载安装包</a> ·
  <a href="#-快速开始">🚀 快速开始</a> ·
  <a href="#-mcp-agent-协作中心13-个工具--3-种资源">🤖 MCP 接入</a> ·
  <a href="#-诚实的离线评测w1w4">📊 实测数据</a>
</p>

<p align="center">
  <a href="https://github.com/88lin/facetmark/actions/workflows/ci.yml"><img src="https://img.shields.io/badge/CI-passing-2563EB?style=for-the-badge&logo=githubactions&logoColor=white&labelColor=1D4ED8" alt="CI"></a>
  <a href="https://github.com/88lin/facetmark/releases/latest"><img src="https://img.shields.io/github/v/release/88lin/facetmark?style=for-the-badge&color=5B3FD1&labelColor=462CB8" alt="GitHub Release"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.10%2B-0284C7?style=for-the-badge&logo=python&logoColor=white&labelColor=0369A1" alt="Python"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-0D9488?style=for-the-badge&logo=opensourceinitiative&logoColor=white&labelColor=0F766E" alt="License"></a>
  <a href="tests/"><img src="https://img.shields.io/badge/Tests-1700%2B-0284C7?style=for-the-badge&logoColor=white&labelColor=0369A1" alt="Tests"></a>
</p>

> [!NOTE]
> **100% 本地优先、对浏览器只读、永不静默删除。** 全部数据保存在单个本机 SQLite 文件中；不配置任何 AI Key 也能导入、关键词检索、管理文件夹/标签与整理保存会话。

![Facetmark 工作台预览（合成演示书库）](docs/landing/assets/workbench-zh-light.png)

---

## ✨ 为什么做 Facetmark？

浏览器书签搜索只能匹配**标题**。八个月前你随手存过一篇讲 Postgres 索引的文章，你记得**内容大意**和**大概是什么时候排查故障时存的**，唯独忘了标题——传统书签工具完全找不回来。

Facetmark 为数万条个人书签建立**本地四面检索引擎 + 记忆图谱 + MCP Agent 协作能力**：

| 能力模块 | 核心特性 |
| :--- | :--- |
| **🧠 四面记忆检索引擎** | 双 FTS5（`jieba` 中文分词 + 重叠三元组）+ **Contextual v2 内容向量**（融合目录/域名/类型/用途前缀）+ 保存会话聚类 + 5 类关系图边 1-Hop 扩展 + 冷数据衰减（永不删行）。 |
| **🤖 13 工具 MCP Agent 中心** | 同时支持 `stdio` 与本机鉴权 HTTP，接入 Claude Desktop / Cursor / Codex；不仅能按记忆搜索与引用问答，还支持 Agent **批量整理文件夹与标签**（永不静默删除）。 |
| **🖥️ 四端统一 Porcelain & Obsidian 体验** | Tauri 2 Windows 桌面版 + React 19 工作台 + Manifest V3 浏览器扩展 + CLI；浅色光感柔彩瓷釉与深色黑曜玻璃双主题，内置 **全局命令中心（`Ctrl+Shift+P`）**、**可折叠目录栏（`Ctrl+B`）**、**`J / K` 无缝连续预览**、**交互式 SVG 记忆关系星图**与纯本机阅读笔记。 |
| **🌐 双通道代理抓取与灵活 AI 接入** | 服务端直抓 + 扩展队列协同读取登录墙/SPA；完整兼容 **Clash/Mihomo/FlClash 双栈 Fake-IP（IPv4 + IPv6）** 与 DoH 自动回退；双端拦截 QuickSuite 启动配置噪声；支持任意 OpenAI 兼容端点、本地 `sentence-transformers`，或免 Key 调用本机 **Codex / Claude Code / OpenCode** CLI（含思考档位配置）。 |

---

## ⚙️ 系统架构

```mermaid
flowchart LR
    A1["🌐 浏览器导入 (只读)"] --> B["📚 SQLite 书库"]
    A2["🔗 批量 URL / 站点爬取 / Karakeep"] --> B
    A3["🧩 Chromium 扩展一键保存"] --> B
    B --> C["📄 双通道抓取 → 正文提取"]
    C --> D["🧠 AI 富集：标题 · 摘要 · 要点 · 实体"]
    D --> E["🔢 Contextual v2 向量 (sqlite-vec)"]
    B --> F["🗂️ 保存会话聚类 & 5 类关系图边"]
    E --> G["🔍 混合检索 + 图扩展 + 重排 + 衰减"]
    F --> G
    G --> H["🖥️ 桌面 / Web 工作台 & AI 多轮对话"]
    G --> I["🤖 13 工具 MCP Server (Claude/Cursor/Codex)"]
```

> 每一阶段都是**幂等**且带**指纹**的：`facetmark index` 只重跑正文哈希或嵌入文本发生变化的记录，支持断点暂停、恢复与精确失败项重试。

---

## 🚀 快速开始

### 方式一：Windows 桌面安装包（推荐，零依赖）
从 [GitHub Releases](https://github.com/88lin/facetmark/releases) 下载最新 `facetmark-*-windows-x64-setup.exe` 安装即可（无需 Python / Node / Rust；动态公开页自动复用系统 Edge/Chrome；当前安装包约 412 MB，因为内置了约 281 MB 的 WebView2 离线运行时以支持断网安装）。安装包未签名，Windows 可能提示 SmartScreen。

### 方式二：Python CLI 与本地 Web 工作台
Python wheel 目前通过 [GitHub Releases](https://github.com/88lin/facetmark/releases) 分发（尚未发布到 PyPI，`pip install facetmark` 会直接 404）。请从最新 Release 下载 `facetmark-<version>-py3-none-any.whl` 后安装该文件：
```bash
pip install ./facetmark-<version>-py3-none-any.whl

# 1. 不联网、不要 Key，先离线跑一遍完整演示
facetmark demo

# 2. 导入浏览器书签（支持 Chrome/Edge/Brave/Firefox/Safari HTML & JSON，只读不写回）
facetmark import bookmarks.html   # 或不带路径：facetmark import（自动发现本机 Chromium 配置）

# 3. 建立完整索引（抓取正文 → AI 摘要 → Contextual 向量 → 保存会话 → 关系图边）
facetmark index

# 4. 启动本地工作台（自动回环配对）
facetmark serve                   # 打开 http://127.0.0.1:8787/app
```

### 方式三：Docker Compose（默认仅监听本机回环）
```bash
docker compose up -d              # 非 root (65532:65532)、只读根文件系统、数据卷 /data、仅绑 127.0.0.1:8787
```

### 方式四：Chromium 浏览器扩展（Manifest V3）
在 [GitHub Releases](https://github.com/88lin/facetmark/releases) 下载 `facetmark-extension-*.zip` 解压后在 `chrome://extensions` 加载：
- `Ctrl+Shift+K` 弹出两段式检索（`↑/↓` 切换高亮、`Enter` 打开）；地址栏输入 `fm <关键词>` 直接搜索；
- 右键一键存书签 / 弹窗一键「保存当前页正文」；开启「允许浏览器读取排队页面」后自动在后台接管登录墙与反爬 SPA。

---

## 🤖 模型接入与核心配置

Facetmark 支持**对话模型**与**向量嵌入模型**完全解耦（可分别指向不同服务商，或在桌面端「设置 → AI 连接」保存多套命名连接并测试留痕）：

```bash
export FACETMARK_API_KEY=sk-...
export FACETMARK_BASE_URL=https://api.openai.com/v1
export FACETMARK_CHAT_MODEL=gpt-4o-mini
export FACETMARK_EMBED_MODEL=text-embedding-3-small
export FACETMARK_EMBED_DIM=1536
```

- **本机 Coding Agent 免 Key 接入**：自动检测已登录的 **Codex / Claude Code / OpenCode** CLI，支持思考档位（`reasoning_effort`）与并发上限控制，详见 [docs/local-agents.md](docs/local-agents.md)。
- **国产模型与本地服务**：兼容 DeepSeek、Kimi、智谱、硅基流动、百炼、Ollama (`http://localhost:11434/v1`)、vLLM、LM Studio，各家参数限制见 [docs/model-access.md](docs/model-access.md)。
- **纯本地向量嵌入**：先按上面方式安装 Release wheel，再执行 `pip install "sentence-transformers>=3.0"`，并设 `FACETMARK_EMBED_BACKEND=local`、`FACETMARK_LOCAL_EMBED_PATH=BAAI/bge-m3`。

<details>
<summary>🔧 常用环境变量与代理 / 隐私配置一览</summary>

| 环境变量 | 说明 | 默认值 |
| :--- | :--- | :--- |
| `FACETMARK_DATA_DIR` | SQLite 书库与配置文件目录 | `%LOCALAPPDATA%/facetmark` (Win) / `~/.local/share/facetmark` |
| `FACETMARK_FETCH_FAKE_IP_DNS` | 开启系统代理与双栈 Fake-IP（Clash/Mihomo/FlClash IPv4+IPv6）+ DoH 自动回退 | `false` |
| `FACETMARK_PRIVACY_EXCLUDED_DOMAINS` | 永不抓正文、永不发给模型的私有域名列表 | 空 |
| `FACETMARK_SUMMARY_LANGUAGE` | 摘要目标语言：`auto` / `zh` / `en` | `auto` |
| `FACETMARK_ENRICH_CONCURRENCY` | 批量摘要并发请求数 | `4` |
| `FACETMARK_FETCH_CONCURRENCY` | 网页抓取总并发数（单域名默认限 2，间隔 0.5s） | `30` |
| `FACETMARK_RESPECT_ROBOTS` | 是否遵守站点 `robots.txt` | `true` |

查看当前生效配置与来源：`facetmark config show` · 配置文件路径：`facetmark config path`。

</details>

---

## 🤖 MCP Agent 协作中心（13 个工具 + 3 种资源）

桌面端可在「设置 → MCP」一键开启本机鉴权 HTTP 服务并复制配置；命令行也可直接通过 `stdio` 接入：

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

| 分类 | 工具名 | 功能说明 |
| :--- | :--- | :--- |
| **记忆检索与问答** | `search_bookmarks` | 四面混合检索，支持模糊记忆查询与结构化语法，自动裁剪返回体积防止撑爆上下文 |
| | `get_bookmark` | 获取单条书签完整记录（摘要、保存会话、链接健康、可选正文） |
| | `synthesize` | 基于书签库综合回答问题，每条论断附书签编号引用 |
| | `suggest_from_context` | 零模型调用，根据当前一段工作文本推荐相关书签 |
| | `check_link_health` | 查询或双层探测链接健康状态（只报告，永不删除） |
| | `save_bookmark` | 新增书签并入队等待索引 |
| **保存会话与图谱** | `list_sessions` / `get_session` | 浏览自动聚类的保存会话与同批收藏 |
| | `find_related` | 沿 `session` / `semantic` / `supersession` / `same_domain` / `anchor_sibling` 边查找关联 |
| **Agent 批量整理** | `list_taxonomy` | 列出当前文件夹、标签或域名分布及计数 |
| | `update_bookmark` | 修改单条书签标题、文件夹或标签 |
| | `organize_bookmarks` | 批量移动文件夹、追加/移除标签（最多 1,000 条/次，**永不删除书签**） |
| | `manage_taxonomy` | 跨库重命名、合并或清理文件夹与标签（书签本身完整保留） |

**MCP 资源**：`bookmark://{bookmark_id}` · `session://{session_id}` · `facetmark://stats`。

---

## 🔤 结构化查询语言与快捷键

在工作台搜索框、CLI `facetmark search`、扩展弹窗与 MCP `search_bookmarks` 中通用：

| 语法示例 | 作用 |
| :--- | :--- |
| `domain:github.com` / `domain:*.github.io` / `domain:(github.com\|gitlab.com)` | 按域名精确、通配符或或运算筛选 |
| `folder:数据库` / `tag:AI` / `topic:rag` / `lang:zh` | 按文件夹、标签、主题、语言筛选 |
| `after:30d` / `before:2026-06-01` / `added:2026-01..2026-06` / `opened:10..` | 按保存时间窗口与打开次数区间筛选 |
| `-pinterest` / `-"exact phrase"` / `sort:date` / `sort:-opened` | 排除词、精确短语与排序 |

**桌面/Web 快捷键**：`Ctrl+K` 聚焦搜索 · `Ctrl+Shift+P` 全局快捷命令中心 · `Ctrl+B` 收起/展开目录栏 · `J / K` 无缝连续切换上一条/下一条书签预览 · `Esc` 关闭浮层。

<details>
<summary>📋 全部 22 条 CLI 命令速查表</summary>

| 命令 | 说明 |
| :--- | :--- |
| `facetmark import [path]` / `browsers` | 导入书签文件或发现本机 Chromium 配置目录 |
| `facetmark index` / `reindex` | 增量构建或全量重建索引（抓取 → 富集 → 向量 → 会话 → 图边） |
| `facetmark search <query>` / `show <id>` | 检索（支持 `--quick`/`--explain`/`--config`/`--json`）与查看单条记录 |
| `facetmark sessions` / `health [--check]` | 查看保存会话与双层链接健康检查（本地 + Wayback/Jina 交叉验证） |
| `facetmark serve` / `mcp` / `token [--rotate]` | 启动本地服务、stdio MCP 服务、查看或轮换配对令牌 |
| `facetmark crawl <url>` / `export [--full]` | 礼貌站点爬取与便携 JSON 导出 |
| `facetmark doctor` / `stats` / `migrate` | 13 项健康自检、索引覆盖统计、数据库 schema 迁移 |
| `facetmark config path\|show` / `update` / `version` | 配置来源核查、版本检查 |
| `facetmark demo` / `eval` | 离线合成演示与 A–E 检索消融评测 |

</details>

---

## 📊 诚实的离线评测（W1–W4）

每个默认开关都来自预注册消融实验——**输掉的机制默认关闭并公开负结果**：

| 实验 / 档位 | 核心结论 | 默认状态 |
| :--- | :--- | :--- |
| **A · 仅内容向量** | 479 条真实查询 **0.643 Recall@5**（W1 赢家） | ✅ 默认开启 |
| **一跳图扩展** | **+2.09pp**（10 胜 0 负，p = 0.0019，9 ms），独立分组不污染主排名 | ✅ 默认开启 |
| **重排（Rerank）** | Recall@1 **+4.80pp**（CI95 [+1.46, +8.35]） | ✅ 默认开启 |
| **平权四面 RRF 融合** | 相对单一内容面 **−5.4pp** 且延迟增加 3.5× | ⏸️ 默认关闭（可用 `--config C` 开启） |
| **意图面（W4）** | 人工抽检仅 38% 合理，正文贫瘠时倾向编造 | ⏸️ 默认关闭 |
| **情景闸门（W2/W3）** | 误触发对抗探针集上 **−18.83pp**，已回滚默认关闭 | ⏸️ 默认关闭 |

完整实验协议与逐项数据见 [在线实测页](https://88lin.github.io/facetmark/measured.zh.html) 与 [ROADMAP.md](ROADMAP.md)。

---

## 🔗 集成、同步、排错与开发

- **Karakeep 搜索引擎桥接**：将 Facetmark 挂在 Karakeep 搜索框后端，详见 [docs/karakeep.md](docs/karakeep.md)。
- **共享文件夹多设备同步**：支持通过网盘/本地共享文件夹同步元数据，带差异预览、冲突对比与本地备份。
- **常见排错**：先跑 `facetmark doctor`（13 项自检）；Clash/Mihomo/FlClash 代理环境下请在设置开启「通过系统代理抓取网页」（自动兼容双栈 Fake-IP 与 DoH 回退）；登录墙页面可配对浏览器扩展自动补抓正文。
- **本地开发与测试**：
  ```bash
  git clone https://github.com/88lin/facetmark && cd facetmark
  python -m venv .venv && . .venv/bin/activate
  pip install -e ".[dev]"
  pytest -q && ruff check src tests scripts
  ```
- **设计规范与变更日志**：[DESIGN.md](DESIGN.md) · [CHANGELOG.md](CHANGELOG.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md)

---

## 📄 License & Star History

基于 [MIT License](LICENSE) 开源。

<p align="center">
  <a href="https://star-history.com/#88lin/facetmark&Date">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=88lin/facetmark&type=Date&theme=dark" />
      <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=88lin/facetmark&type=Date&theme=light" />
      <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=88lin/facetmark&type=Date" />
    </picture>
  </a>
</p>
