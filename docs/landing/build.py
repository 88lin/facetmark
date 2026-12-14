"""Build the Facetmark v3 bilingual static landing & documentation site (14 HTML pages)."""

from __future__ import annotations

import html
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent


def read_version() -> str:
    text = (ROOT / "src" / "facetmark" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    assert m, "Cannot find __version__"
    return m.group(1)


def read_python_floor() -> str:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(r'requires-python\s*=\s*">=([\d.]+)"', text)
    assert m, "Cannot find requires-python"
    return m.group(1)


VERSION = read_version()
PY_FLOOR = read_python_floor()

PAGES = ("index", "quickstart", "webui", "config", "integrations", "guide", "measured")
GUIDE_COMPANIONS = {
    "install": "quickstart",
    "webui": "webui",
    "env": "config",
    "mcp": "integrations",
}

NAV_LABELS = {
    "zh": [
        ("index", "首页"),
        ("quickstart", "快速上手"),
        ("webui", "工作台"),
        ("config", "模型与配置"),
        ("integrations", "MCP 与集成"),
        ("guide", "完整指南"),
        ("measured", "实测数据"),
    ],
    "en": [
        ("index", "Home"),
        ("quickstart", "Quick Start"),
        ("webui", "Workbench"),
        ("config", "Config"),
        ("integrations", "MCP & Integrations"),
        ("guide", "Guide"),
        ("measured", "Measured"),
    ],
}


def page_href(page: str, lang: str) -> str:
    return f"{page}.zh.html" if lang == "zh" else f"{page}.html"


def code_window(title: str, code: str, lang: str) -> str:
    copy_lbl = "复制" if lang == "zh" else "Copy"
    done_lbl = "已复制" if lang == "zh" else "Copied"
    return (
        f'<div class="code-win">'
        f'<div class="code-bar"><span class="code-dots"><i></i><i></i><i></i></span>'
        f'<span>{html.escape(title)}</span>'
        f'<button type="button" class="code-copy" data-copy data-label="{copy_lbl}" data-done="{done_lbl}">{copy_lbl}</button></div>'
        f'<pre><code>{html.escape(code)}</code></pre></div>'
    )


def shell(page: str, lang: str, title: str, desc: str, body: str) -> str:
    is_zh = lang == "zh"
    html_lang = "zh-CN" if is_zh else "en"
    other_lang = "en" if is_zh else "zh"
    other_label = "EN" if is_zh else "中文"
    active_attr = ' class="on" aria-current="page"'
    nav_links = "".join(
        f'<a href="{page_href(p, lang)}"{active_attr if p == page else ""}>{lbl}</a>'
        for p, lbl in NAV_LABELS[lang]
    )
    theme_lbl = "切换深浅主题" if is_zh else "Toggle theme"
    foot_cols = (
        [
            ("开始使用", [("quickstart", "快速上手"), ("webui", "桌面与 Web 工作台"), ("config", "模型与代理配置")]),
            ("核心能力", [("integrations", "MCP 13 工具与扩展"), ("guide", "完整命令与查询指南"), ("measured", "W1–W4 实测数据")]),
            ("桌面与开源", [("https://github.com/88lin/facetmark/releases", "Windows 安装包下载"), ("https://github.com/88lin/facetmark", "GitHub 源码仓库"), ("https://pypi.org/project/facetmark/", "PyPI Python 包")]),
            ("承诺与边界", [("index", "100% 本地 SQLite 优先"), ("guide", "对浏览器只读 · 永不删书签"), ("measured", "诚实公开所有负结果")]),
        ]
        if is_zh
        else [
            ("Get Started", [("quickstart", "Quick Start"), ("webui", "Desktop & Web UI"), ("config", "Models & Config")]),
            ("Capabilities", [("integrations", "13-Tool MCP & Extension"), ("guide", "Full CLI & Query Guide"), ("measured", "W1–W4 Benchmarks")]),
            ("Distribution", [("https://github.com/88lin/facetmark/releases", "Windows Installer"), ("https://github.com/88lin/facetmark", "GitHub Repository"), ("https://pypi.org/project/facetmark/", "PyPI Package")]),
            ("Guarantees", [("index", "100% Local SQLite First"), ("guide", "Read-Only Browser · Zero Silent Delete"), ("measured", "Negative Results Published Openly")]),
        ]
    )
    ext_attr = ' target="_blank" rel="noopener"'
    foot_html = "".join(
        f'<div><h4>{head}</h4><ul>'
        + "".join(
            f'<li><a href="{target if target.startswith("http") else page_href(target, lang)}"'
            f'{ext_attr if target.startswith("http") else ""}>{text}</a></li>'
            for target, text in items
        )
        + "</ul></div>"
        for head, items in foot_cols
    )
    foot_meta = (
        f"<span>facetmark v{VERSION} · MIT</span><span>Python {PY_FLOOR}+ · 本地 SQLite 单文件</span><span>无第三方追踪 · 离线可用</span>"
        if is_zh
        else f"<span>facetmark v{VERSION} · MIT</span><span>Python {PY_FLOOR}+ · Single Local SQLite File</span><span>Zero tracking · Local-first</span>"
    )
    return f"""<!doctype html>
<html lang="{html_lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title>
<meta name="description" content="{html.escape(desc)}">
<link rel="icon" type="image/svg+xml" href="assets/favicon.svg">
<link rel="stylesheet" href="style.css">
<script>(function(){{var t;try{{t=localStorage.getItem('fm-theme');}}catch(e){{}}if(t!=='light'&&t!=='dark')t=matchMedia('(prefers-color-scheme:dark)').matches?'dark':'light';document.documentElement.setAttribute('data-theme',t);}})();</script>
</head>
<body>
<header class="site">
  <div class="nav-inner">
    <a class="brand" href="{page_href("index", lang)}"><span class="brand-mark">F</span>Facetmark</a>
    <nav class="top" aria-label="Primary">
      {nav_links}
      <div class="nav-ctls">
        <a class="ctl" href="{page_href(page, other_lang)}">{other_label}</a>
        <button type="button" class="ctl" data-theme-toggle aria-label="{theme_lbl}">☀ / ☾</button>
      </div>
    </nav>
  </div>
</header>
<main>{body}</main>
<footer class="site">
  <div class="wrap">
    <div class="foot-grid">{foot_html}</div>
    <div class="foot-bar">{foot_meta}</div>
  </div>
</footer>
<script src="site.js" defer></script>
</body>
</html>
"""


def build_index(lang: str) -> str:
    zh = lang == "zh"
    shot_l = "assets/workbench-zh-light.png" if zh else "assets/workbench-en-light.png"
    shot_d = "assets/workbench-zh-dark.png" if zh else "assets/workbench-en-dark.png"
    mcp_json = '{\n  "mcpServers": {\n    "facetmark": {\n      "command": "facetmark",\n      "args": ["mcp"]\n    }\n  }\n}'
    cli_demo = "pip install facetmark\nfacetmark import bookmarks.html\nfacetmark index\nfacetmark serve"

    if zh:
        body = f"""
<section class="hero">
  <div class="wrap hero-grid">
    <div>
      <h1 class="hero-h1">记得一点内容，<br><mark>照样找回那一篇。</mark></h1>
      <p class="hero-lede">本地优先的四面记忆书签引擎与 MCP Agent 知识库。为数万条个人书签建好词面、Contextual 向量、保存会话与关系星图，并让 Claude / Cursor / Codex 直接帮你检索与整理。</p>
      <div class="hero-cta">
        <a class="btn primary" href="https://github.com/88lin/facetmark/releases" target="_blank" rel="noopener">下载 Windows 桌面版 ↗</a>
        <a class="btn" href="quickstart.zh.html">快速上手</a>
        <a class="btn" href="integrations.zh.html">接入 MCP</a>
      </div>
      <div class="meter-bar">
        <div class="meter-item"><b>13</b><span>MCP Agent 工具</span></div>
        <div class="meter-item"><b>0.643</b><span>真实库 Recall@5</span></div>
        <div class="meter-item"><b>Python {PY_FLOOR}+</b><span>单文件 SQLite</span></div>
      </div>
    </div>
    <div class="shot-frame">
      <img class="only-light" src="{shot_l}" alt="Facetmark 浅色工作台预览">
      <img class="only-dark" src="{shot_d}" alt="Facetmark 深色工作台预览">
      <div class="shot-cap"><span>Porcelain 光感瓷釉 · Obsidian 黑曜玻璃双主题</span><span>合成演示数据</span></div>
    </div>
  </div>
</section>

<section class="sec alt">
  <div class="wrap">
    <div class="sec-head">
      <h2 class="sec-h2">不只是书签管理器，而是个人记忆引擎</h2>
      <p class="sec-sub">从四面检索到 Agent 批量归类，全部运行在你的本机 SQLite 书库之上，对浏览器原始书签永远只读。</p>
    </div>
    <div class="cap-grid">
      <article class="glaze-tile" data-t="blue">
        <span class="tile-tag">四面记忆检索</span>
        <h3>忘了标题？按意思、时段与关联找回</h3>
        <p>融合双 FTS5（中文分词 + 重叠三元组）、Contextual v2 内容向量（带目录与域名上下文）、保存会话聚类与 5 类关系图边，支持自然语言与结构化语法混合检索。</p>
      </article>
      <article class="glaze-tile" data-t="lav">
        <span class="tile-tag">13 工具 MCP 中心</span>
        <h3>让 AI Agent 替你搜索并整理几万条书签</h3>
        <p>同时支持 stdio 与本机鉴权 HTTP，接入 Claude Desktop、Cursor 与 Codex。不仅能带引用问答，还能批量移动文件夹、增删标签与合并分类，绝不静默删除。</p>
      </article>
      <article class="glaze-tile" data-t="aqua">
        <span class="tile-tag">桌面与阅读体验</span>
        <h3>快捷命令中心、连续扫读与关系星图</h3>
        <p>内置 <code>Ctrl+Shift+P</code> 全局命令面板、<code>Ctrl+B</code> 一键收放目录栏、<code>J / K</code> 无缝连续切换预览，以及阅读器内的交互式 SVG 记忆关系星图与纯本机笔记。</p>
      </article>
      <article class="glaze-tile" data-t="rose">
        <span class="tile-tag">双通道代理抓取</span>
        <h3>兼容 Clash / Mihomo 双栈 Fake-IP</h3>
        <p>服务端直抓 + 浏览器扩展协同读取登录墙与 SPA；原生兼容 IPv4/IPv6 双栈 Fake-IP 与 DoH 自动回退，拦截配置噪声；支持免 Key 调用本机 Codex / Claude Code / OpenCode。</p>
      </article>
    </div>
  </div>
</section>

<section class="sec">
  <div class="wrap">
    <div class="sec-head">
      <h2 class="sec-h2">一行配置，把几万条书签接给你的 AI Agent</h2>
      <p class="sec-sub">有界载荷防止撑爆上下文窗口，写操作全部带锁与回执，且严格遵守「永不静默删除书签」原则。</p>
    </div>
    <div class="mcp-split">
      {code_window("claude_desktop_config.json", mcp_json, "zh")}
      <div class="ledger">
        <div class="ledger-row"><strong>记忆检索与问答 (6)</strong><p><code>search_bookmarks</code> · <code>get_bookmark</code> · <code>synthesize</code> · <code>suggest_from_context</code> · <code>check_link_health</code> · <code>save_bookmark</code></p></div>
        <div class="ledger-row"><strong>保存会话与图谱 (3)</strong><p><code>list_sessions</code> · <code>get_session</code> · <code>find_related</code>（沿同次保存、语义、新旧版本等 5 类边游走）</p></div>
        <div class="ledger-row"><strong>Agent 批量整理 (4)</strong><p><code>list_taxonomy</code> · <code>update_bookmark</code> · <code>organize_bookmarks</code> · <code>manage_taxonomy</code>（批量归类与打标，永不删书签）</p></div>
      </div>
    </div>
  </div>
</section>

<section class="sec alt">
  <div class="wrap">
    <div class="sec-head">
      <h2 class="sec-h2">三步跑通，零云端锁定</h2>
      <p class="sec-sub">直接安装 Windows 桌面包，或用 Python / Docker 一分钟启动本地工作台。</p>
    </div>
    <div class="step-strip" style="margin-bottom:24px">
      <div class="step-item"><span class="step-num">STEP 01</span><h3>只读导入书签</h3><p>支持 Chrome / Edge / Firefox / Safari 导出的 HTML 与 JSON，或自动发现本机浏览器配置。</p></div>
      <div class="step-item"><span class="step-num">STEP 02</span><h3>抓取正文与 AI 摘要</h3><p>配置 OpenAI 兼容模型或本机 Coding Agent，增量生成中文标题、摘要、要点与 Contextual 向量。</p></div>
      <div class="step-item"><span class="step-num">STEP 03</span><h3>检索、阅读或接 MCP</h3><p>在桌面工作台、扩展弹窗或 Claude / Cursor 中按记忆秒找书签，顺着关系星图继续读下去。</p></div>
    </div>
    {code_window("shell · Python 快速启动", cli_demo, "zh")}
  </div>
</section>

<section class="sec">
  <div class="wrap bench-wrap">
    <div>
      <div class="sec-head" style="margin-bottom:24px">
        <h2 class="sec-h2">每个默认开关都有实测协议撑腰</h2>
        <p class="sec-sub">在 479 条真实查询上逐一做消融评测——赢的留下，输的（如平权四面 RRF 融合与情景闸门）默认关掉并公开负结果。</p>
      </div>
      <div class="bar-list">
        <div class="bar-row"><span><b>A</b> 仅内容向量（默认）</span><div class="bar-track"><div class="bar-fill win" style="width:64.3%"></div></div><span class="bar-val">0.643</span></div>
        <div class="bar-row"><span><b>D</b> ＋上下文＋图</span><div class="bar-track"><div class="bar-fill" style="width:63.9%"></div></div><span class="bar-val">0.639</span></div>
        <div class="bar-row"><span><b>C</b> 四面平权融合</span><div class="bar-track"><div class="bar-fill" style="width:63.5%"></div></div><span class="bar-val">0.635</span></div>
        <div class="bar-row"><span><b>B</b> 内容＋双词面</span><div class="bar-track"><div class="bar-fill" style="width:58.9%"></div></div><span class="bar-val">0.589</span></div>
      </div>
    </div>
    <div class="glaze-tile" data-t="blue">
      <span class="tile-tag">W1–W4 消融结论</span>
      <h3>诚实公开，拒绝玄学调参</h3>
      <p style="margin-bottom:14px">一跳图扩展（+2.09pp，10 胜 0 负）与重排（Recall@1 +4.80pp）经检验默认开启；意图面与误触发 −18.83pp 的情景闸门默认关闭。</p>
      <a class="btn" href="measured.zh.html">阅读完整实测报告 →</a>
    </div>
  </div>
</section>

<section class="sec alt">
  <div class="wrap">
    <div class="closing-card">
      <h2>让沉睡的数万条收藏重新派上用场</h2>
      <p>单个本地 SQLite 文件，随时导出、随时迁移，永远属于你自己。</p>
      <div class="hero-cta" style="justify-content:center;margin:0">
        <a class="btn primary" href="https://github.com/88lin/facetmark/releases" target="_blank" rel="noopener">下载最新版本 ↗</a>
        <a class="btn" href="guide.zh.html">阅读完整指南</a>
      </div>
    </div>
  </div>
</section>
"""
        return shell("index", "zh", "Facetmark · 本地优先的记忆书签引擎与 MCP 知识库", "为数万条个人书签建立本地四面记忆检索、关系星图与 13 工具 MCP Agent 协作中心。", body)

    body = f"""
<section class="hero">
  <div class="wrap hero-grid">
    <div>
      <h1 class="hero-h1">Remember the idea,<br><mark>find the page anyway.</mark></h1>
      <p class="hero-lede">A local-first memory bookmark engine and 13-tool MCP Agent hub. Index tens of thousands of bookmarks with dual FTS5, Contextual v2 embeddings, saving sessions, and an interactive relation graph.</p>
      <div class="hero-cta">
        <a class="btn primary" href="https://github.com/88lin/facetmark/releases" target="_blank" rel="noopener">Download Windows App ↗</a>
        <a class="btn" href="quickstart.html">Quick Start</a>
        <a class="btn" href="integrations.html">Connect MCP</a>
      </div>
      <div class="meter-bar">
        <div class="meter-item"><b>13</b><span>MCP Agent Tools</span></div>
        <div class="meter-item"><b>0.643</b><span>Measured Recall@5</span></div>
        <div class="meter-item"><b>Python {PY_FLOOR}+</b><span>Single SQLite File</span></div>
      </div>
    </div>
    <div class="shot-frame">
      <img class="only-light" src="{shot_l}" alt="Facetmark light workbench preview">
      <img class="only-dark" src="{shot_d}" alt="Facetmark dark workbench preview">
      <div class="shot-cap"><span>Porcelain Light &amp; Obsidian Glass Dark</span><span>Synthetic demo corpus</span></div>
    </div>
  </div>
</section>

<section class="sec alt">
  <div class="wrap">
    <div class="sec-head">
      <h2 class="sec-h2">Built for memory retrieval &amp; AI collaboration</h2>
      <p class="sec-sub">Everything runs locally against a single SQLite database. Your browser's bookmark store is strictly read-only.</p>
    </div>
    <div class="cap-grid">
      <article class="glaze-tile" data-t="blue">
        <span class="tile-tag">Four-Facet Retrieval</span>
        <h3>Search by meaning, episode, or exact syntax</h3>
        <p>Combines dual FTS5 (word-segmented + overlapping trigrams), Contextual v2 embeddings, saving-session clustering, and 5-type relation graph expansion.</p>
      </article>
      <article class="glaze-tile" data-t="lav">
        <span class="tile-tag">13-Tool MCP Hub</span>
        <h3>Let Agents search and curate your library</h3>
        <p>Connect Claude Desktop, Cursor, or Codex over stdio or local HTTP. Search, synthesize cited answers, and batch-organize folders and tags without ever silently deleting bookmarks.</p>
      </article>
      <article class="glaze-tile" data-t="aqua">
        <span class="tile-tag">Desktop Workbench</span>
        <h3>Command Palette, J/K reading &amp; Relation Graph</h3>
        <p>Jump anywhere with <code>Ctrl+Shift+P</code>, collapse the sidebar with <code>Ctrl+B</code>, step through bookmarks continuously with <code>J / K</code>, and explore the interactive SVG relation graph.</p>
      </article>
      <article class="glaze-tile" data-t="rose">
        <span class="tile-tag">Resilient Fetch</span>
        <h3>Dual-stack Fake-IP proxy &amp; keyless local agents</h3>
        <p>Direct fetch plus browser-extension queue for login walls; handles Clash/Mihomo IPv4+IPv6 Fake-IP with DoH fallback; supports OpenAI APIs or local Codex / Claude Code / OpenCode CLIs.</p>
      </article>
    </div>
  </div>
</section>

<section class="sec">
  <div class="wrap">
    <div class="sec-head">
      <h2 class="sec-h2">Plug your entire bookmark library into any MCP Agent</h2>
      <p class="sec-sub">Bounded payloads keep context windows clean; write operations are guarded and never delete bookmarks.</p>
    </div>
    <div class="mcp-split">
      {code_window("claude_desktop_config.json", mcp_json, "en")}
      <div class="ledger">
        <div class="ledger-row"><strong>Search &amp; Synthesis (6)</strong><p><code>search_bookmarks</code> · <code>get_bookmark</code> · <code>synthesize</code> · <code>suggest_from_context</code> · <code>check_link_health</code> · <code>save_bookmark</code></p></div>
        <div class="ledger-row"><strong>Sessions &amp; Graph (3)</strong><p><code>list_sessions</code> · <code>get_session</code> · <code>find_related</code> across 5 typed relation edges</p></div>
        <div class="ledger-row"><strong>Batch Curation (4)</strong><p><code>list_taxonomy</code> · <code>update_bookmark</code> · <code>organize_bookmarks</code> · <code>manage_taxonomy</code> (zero silent deletion)</p></div>
      </div>
    </div>
  </div>
</section>

<section class="sec alt">
  <div class="wrap">
    <div class="sec-head">
      <h2 class="sec-h2">Up and running in three steps</h2>
      <p class="sec-sub">Install the Windows desktop app or launch the local Python workbench in under a minute.</p>
    </div>
    <div class="step-strip" style="margin-bottom:24px">
      <div class="step-item"><span class="step-num">STEP 01</span><h3>Import Read-Only</h3><p>Import Chrome, Edge, Firefox, or Safari HTML/JSON exports without touching browser profiles.</p></div>
      <div class="step-item"><span class="step-num">STEP 02</span><h3>Summarize &amp; Embed</h3><p>Generate titles, summaries, key points, and Contextual v2 vectors with your chosen API or local CLI agent.</p></div>
      <div class="step-item"><span class="step-num">STEP 03</span><h3>Search or Connect MCP</h3><p>Retrieve by memory in the desktop app, extension popup, or directly inside Claude &amp; Cursor.</p></div>
    </div>
    {code_window("shell · Quick start", cli_demo, "en")}
  </div>
</section>

<section class="sec">
  <div class="wrap bench-wrap">
    <div>
      <div class="sec-head" style="margin-bottom:24px">
        <h2 class="sec-h2">Every default backed by pre-registered ablations</h2>
        <p class="sec-sub">Measured on 479 real queries. Features that lost — including equal-weight 4-facet RRF and the episodic gate — stay off by default.</p>
      </div>
      <div class="bar-list">
        <div class="bar-row"><span><b>A</b> Content vectors (default)</span><div class="bar-track"><div class="bar-fill win" style="width:64.3%"></div></div><span class="bar-val">0.643</span></div>
        <div class="bar-row"><span><b>D</b> + Context + Graph</span><div class="bar-track"><div class="bar-fill" style="width:63.9%"></div></div><span class="bar-val">0.639</span></div>
        <div class="bar-row"><span><b>C</b> Equal 4-facet RRF</span><div class="bar-track"><div class="bar-fill" style="width:63.5%"></div></div><span class="bar-val">0.635</span></div>
        <div class="bar-row"><span><b>B</b> Content + Lexical</span><div class="bar-track"><div class="bar-fill" style="width:58.9%"></div></div><span class="bar-val">0.589</span></div>
      </div>
    </div>
    <div class="glaze-tile" data-t="blue">
      <span class="tile-tag">W1–W4 Findings</span>
      <h3>Honest measurements, zero hype</h3>
      <p style="margin-bottom:14px">One-hop graph expansion (+2.09pp, 10–0) and reranking (+4.80pp Recall@1) earned default-on slots; intent and the −18.83pp episodic gate were turned off.</p>
      <a class="btn" href="measured.html">Read full benchmarks →</a>
    </div>
  </div>
</section>

<section class="sec alt">
  <div class="wrap">
    <div class="closing-card">
      <h2>Put your saved library back to work</h2>
      <p>One portable local SQLite file — export anytime, inspect with any SQLite tool, always yours.</p>
      <div class="hero-cta" style="justify-content:center;margin:0">
        <a class="btn primary" href="https://github.com/88lin/facetmark/releases" target="_blank" rel="noopener">Download Latest Release ↗</a>
        <a class="btn" href="guide.html">Read Full Guide</a>
      </div>
    </div>
  </div>
</section>
"""
    return shell("index", "en", "Facetmark · Local-First Memory Bookmark Engine & MCP Hub", "Local four-facet memory search, interactive relation graph, and 13-tool MCP Agent hub over a single SQLite file.", body)


def build_doc_page(page: str, lang: str) -> str:
    zh = lang == "zh"
    env_example = (
        "FACETMARK_API_KEY=sk-your-key\n"
        "FACETMARK_BASE_URL=https://api.openai.com/v1\n"
        "FACETMARK_CHAT_MODEL=gpt-4o-mini\n"
        "FACETMARK_EMBED_MODEL=text-embedding-3-small\n"
        "FACETMARK_EMBED_DIM=1536"
    )
    data_note = (
        f'<p>默认数据目录：Windows 位于 <code>%LOCALAPPDATA%/facetmark</code>，Linux/macOS 遵循 <code>$XDG_DATA_HOME/facetmark</code>（回退至 <code>~/.local/share/facetmark</code>）。支持 Python {PY_FLOOR}+。完整命令与排错请见 <a href="{page_href("guide", lang)}#cli">完整指南 →</a>。</p>'
        if zh
        else f'<p>Default data directory: <code>%LOCALAPPDATA%/facetmark</code> on Windows, or <code>$XDG_DATA_HOME/facetmark</code> (falling back to <code>~/.local/share/facetmark</code>) on POSIX. Requires Python {PY_FLOOR}+. See the <a href="{page_href("guide", lang)}#cli">Complete Guide →</a>.</p>'
    )

    if page == "quickstart":
        toc = [("install", "安装方式" if zh else "Installation"), ("env", "模型配置 (.env)" if zh else "Model Config (.env)"), ("run", "导入与启动" if zh else "Import & Run")]
        h1 = "快速上手" if zh else "Quick Start"
        lede = "三分钟在 Windows 桌面端、Python CLI 或 Docker 中跑通你的第一个本地记忆书签库。" if zh else "Get your local memory bookmark library running in three minutes on Windows, Python CLI, or Docker."
        content = (
            f'<h2 id="install">{"1. 安装方式" if zh else "1. Installation"}</h2>'
            f'<p>{"推荐直接从 GitHub Releases 下载 Windows x64 安装包（已瘦身约 124 MB，动态网页自动复用系统 Edge/Chrome），或通过 pip 安装 Python 包：" if zh else "Download the Windows x64 installer from GitHub Releases (~124 MB leaner with system Edge/Chrome fallback), or install via pip:"}</p>'
            + code_window("shell", "pip install facetmark\nfacetmark demo", lang)
            + f'<h2 id="env">{"2. 模型与环境变量 (.env)" if zh else "2. Model & Environment (.env)"}</h2>'
            + f'<p>{"在工作目录创建 .env 文件或通过桌面端「设置 → AI 连接」配置（也可免 Key 自动接入本机 Codex / Claude Code / OpenCode）：" if zh else "Create a .env file or configure in Settings → AI Connections (or use keyless local Codex / Claude Code / OpenCode):"}</p>'
            + code_window(".env", env_example, lang)
            + f'<h2 id="run">{"3. 导入、索引与启动工作台" if zh else "3. Import, Index & Launch"}</h2>'
            + code_window("shell", "facetmark import bookmarks.html\nfacetmark index\nfacetmark serve", lang)
            + data_note
        )
    elif page == "webui":
        toc = [("views", "核心视图" if zh else "Core Views"), ("shortcuts", "键盘快捷键" if zh else "Shortcuts"), ("graph", "记忆关系星图" if zh else "Relation Graph")]
        h1 = "工作台与阅读体验" if zh else "Desktop & Web Workbench"
        lede = "Porcelain 光感瓷釉（浅色）与 Obsidian 黑曜玻璃（深色）双主题，桌面端与 Web 端共享同一套 React 19 界面。" if zh else "Unified Porcelain Light & Obsidian Glass Dark React 19 interface shared across desktop, wheel, and Docker."
        content = (
            f'<h2 id="views">{"核心工作区" if zh else "Core Workspace Views"}</h2>'
            + '<div class="doc-table-wrap"><table><thead><tr><th>' + ("视图" if zh else "View") + '</th><th>' + ("用途" if zh else "Purpose") + '</th></tr></thead><tbody>'
            + f'<tr><td><code>{"全部书签" if zh else "Library"}</code></td><td>{"分页浏览、目录树/标签筛选、批量操作与同屏阅读器（支持按 Ctrl+B 收起侧栏）。" if zh else "Paginated browsing, folder/tag filters, batch edits, and side-by-side reader (Ctrl+B toggles sidebar)."}</td></tr>'
            + f'<tr><td><code>{"浏览批次" if zh else "Saving Sessions"}</code></td><td>{"按保存时间自动聚类的情景记忆批次与活动时间线。" if zh else "Chronological saving episodes and activity timeline without requiring AI."}</td></tr>'
            + f'<tr><td><code>{"AI 对话" if zh else "AI Chat"}</code></td><td>{"针对全库、单页或 1–12 个选中书签发起带编号引用的多轮问答。" if zh else "Multi-turn grounded Q&A over the whole library, one page, or 1–12 selected pages."}</td></tr>'
            + f'<tr><td><code>{"MCP 中心" if zh else "MCP Hub"}</code></td><td>{"开启本机 HTTP MCP、管理独立令牌、复制客户端配置并查看全部 13 个 Agent 工具。" if zh else "Manage local HTTP MCP, tokens, client snippets, and inspect all 13 Agent tools."}</td></tr>'
            + '</tbody></table></div>'
            + f'<h2 id="shortcuts">{"高效键盘流" if zh else "Keyboard Shortcuts"}</h2>'
            + '<ul>'
            + f'<li><kbd>Ctrl+K</kbd> — {"聚焦全局记忆搜索（支持中文输入法组合输入）" if zh else "Focus memory search (IME-safe)"}</li>'
            + f'<li><kbd>Ctrl+Shift+P</kbd> — {"呼出全局快捷命令中心，一键跳转任意视图与设置" if zh else "Open global Command Palette"}</li>'
            + f'<li><kbd>Ctrl+B</kbd> — {"收起或展开左侧目录栏，获得宽屏阅读视野" if zh else "Collapse or expand directory sidebar"}</li>'
            + f'<li><kbd>J</kbd> / <kbd>K</kbd> — {"无需反复返回，无缝连续切换上一条 / 下一条书签预览" if zh else "Step seamlessly through previous / next bookmark previews"}</li>'
            + f'<li><kbd>Esc</kbd> — {"关闭预览、命令面板或弹窗并恢复焦点" if zh else "Close preview, command palette, or dialog"}</li>'
            + '</ul>'
            + f'<h2 id="graph">{"交互式 SVG 记忆关系星图" if zh else "Interactive SVG Memory Relation Graph"}</h2>'
            + f'<p>{"在阅读器切换到「相关书签」标签页，即可看到以当前书签为中心的交互式星图，按同次保存、语义关联、新旧版本、同域名与同页线索 5 类边连线，点击任意节点无缝跳转。" if zh else "Open the Related tab in the reader to explore an interactive SVG node graph across 5 typed edge kinds; click any node to jump directly."}</p>'
            + data_note
        )
    elif page == "config":
        toc = [("models", "对话与向量模型" if zh else "Chat & Embeddings"), ("proxy", "代理与双栈 Fake-IP" if zh else "Proxy & Fake-IP"), ("privacy", "隐私与数据目录" if zh else "Privacy & Storage")]
        h1 = "模型、代理与隐私配置" if zh else "Models, Proxy & Privacy Config"
        lede = "对话模型与向量服务完全解耦；原生兼容 Clash / Mihomo / FlClash 双栈 Fake-IP 代理。" if zh else "Decoupled chat and embedding backends, plus resilient dual-stack Fake-IP proxy support."
        content = (
            f'<h2 id="models">{"对话与向量分离配置" if zh else "Independent Chat & Embedding Services"}</h2>'
            + f'<p>{"可分别配置 OpenAI 兼容端点、本地 SentenceTransformer，或免 Key 自动调用本机已登录的 Codex / Claude Code / OpenCode CLI，并支持保存多套命名连接配置与思考档位。" if zh else "Configure OpenAI-compatible endpoints, optional local SentenceTransformer, or keyless local Codex / Claude Code / OpenCode CLIs with named profiles and reasoning effort."}</p>'
            + f'<h2 id="proxy">{"系统代理与双栈 Fake-IP 兼容" if zh else "System Proxy & Dual-Stack Fake-IP"}</h2>'
            + f'<p>{"在正文抓取设置开启「通过系统代理抓取网页」（FACETMARK_FETCH_FAKE_IP_DNS=true）即可兼容 IPv4 198.18.0.0/15 与 IPv6 fc00::/7 双栈 Fake-IP，并在 Cloudflare DoH 失败时自动回退至 Google DoH。" if zh else "Enable system proxy fetching (FACETMARK_FETCH_FAKE_IP_DNS=true) to handle dual-stack IPv4 198.18.0.0/15 + IPv6 fc00::/7 Fake-IP with automatic Cloudflare → Google DoH fallback."}</p>'
            + f'<h2 id="privacy">{"隐私排除与存储位置" if zh else "Privacy Exclusions & Data Directory"}</h2>'
            + f'<p>{"将内网或敏感域名加入 privacy_excluded_domains 后，这些书签永不抓正文、永不发往任何在线模型。" if zh else "Domains listed in privacy_excluded_domains are never fetched and never sent to any remote model."}</p>'
            + data_note
        )
    elif page == "integrations":
        toc = [("mcp", "13 工具 MCP Server" if zh else "13-Tool MCP Server"), ("extension", "Chromium 扩展" if zh else "Browser Extension"), ("karakeep", "Karakeep 桥接" if zh else "Karakeep Bridge")]
        h1 = "MCP、扩展与生态集成" if zh else "MCP, Extension & Integrations"
        lede = "让 Claude Desktop、Cursor、Codex、浏览器扩展和 Karakeep 共享同一个本地 SQLite 记忆索引。" if zh else "Connect Claude Desktop, Cursor, Codex, the MV3 browser extension, and Karakeep to one local SQLite index."
        content = (
            f'<h2 id="mcp">{"13 工具 MCP Server" if zh else "13-Tool MCP Server"}</h2>'
            + f'<p>{"除检索、问答与会话查询外，现已内置 list_taxonomy、update_bookmark、organize_bookmarks 与 manage_taxonomy 4 个批量整理工具，让 Agent 安全整理数万条书签且永不静默删除。" if zh else "Includes 9 retrieval/session/save tools plus 4 safe curation tools (list_taxonomy, update_bookmark, organize_bookmarks, manage_taxonomy) with zero silent deletion."}</p>'
            + code_window("MCP stdio", "facetmark mcp", lang)
            + f'<h2 id="extension">{"Manifest V3 浏览器扩展" if zh else "Manifest V3 Browser Extension"}</h2>'
            + f'<p>{"支持 Ctrl+Shift+K 弹窗搜索（↑/↓ 选择结果）、地址栏 fm 快捷搜索、一键保存当前页正文，以及后台队列协同抓取登录墙页面。" if zh else "Ctrl+Shift+K popup search with ↑/↓ keyboard navigation, fm omnibox search, one-click page text capture, and background queue reading for login-gated SPAs."}</p>'
            + f'<h2 id="karakeep">{"Karakeep 搜索提供者插件" if zh else "Karakeep Search Provider Plugin"}</h2>'
            + f'<p>{"通过本机回环 HTTP 接口将 Facetmark 接入 Karakeep 搜索框，支持契约回放验证。" if zh else "Wire Facetmark behind Karakeep over authenticated loopback HTTP."}</p>'
            + data_note
        )
    elif page == "guide":
        toc = [("companions", "专题文档入口" if zh else "Topic Guides"), ("cli", "22 条 CLI 命令" if zh else "22 CLI Commands"), ("query", "结构化查询语法" if zh else "Query Syntax")]
        h1 = "完整使用指南" if zh else "Complete Guide"
        lede = "命令行、结构化查询语法、13 个 MCP 工具与排错命令的一站式参考。" if zh else "End-to-end reference for CLI commands, query language, 13 MCP tools, and diagnostics."
        companions = "".join(
            f'<span class="seealso"><a href="{page_href(p, lang)}">{lbl} →</a></span>'
            for p, lbl in (
                [("quickstart", "快速上手"), ("webui", "工作台界面"), ("config", "模型与配置"), ("integrations", "MCP 与集成")]
                if zh
                else [("quickstart", "Quick Start"), ("webui", "Workbench UI"), ("config", "Configuration"), ("integrations", "MCP & Integrations")]
            )
        )
        content = (
            f'<h2 id="companions">{"专题文档" if zh else "Companion Guides"}</h2><div>{companions}</div>'
            + f'<h2 id="cli">{"核心 CLI 命令" if zh else "Core CLI Commands"}</h2>'
            + code_window("shell", "facetmark import bookmarks.html\nfacetmark index\nfacetmark search \"domain:postgres.org 索引\"\nfacetmark doctor\nfacetmark mcp", lang)
            + f'<h2 id="query">{"结构化查询语法" if zh else "Structured Query Syntax"}</h2>'
            + f'<p>{"支持 domain:、host:、folder:、tag:、topic:、lang:、after:30d、added:2026-01..2026-06、opened:10..、-排除、\"精确短语\" 与 sort:date。" if zh else "Supports domain:, host:, folder:, tag:, topic:, lang:, after:30d, added:2026-01..2026-06, opened:10.., -negation, \"exact phrases\", and sort:date."}</p>'
            + f'<h2 id="mcp">{"13 工具 MCP Server" if zh else "13-Tool MCP Server"}</h2>'
            + f'<p>{"运行 facetmark mcp 或在桌面端设置开启本机 HTTP MCP，接入 13 个搜索、会话、图谱与批量整理工具。" if zh else "Run facetmark mcp or enable local HTTP MCP in Settings to expose all 13 search, session, graph, and curation tools."}</p>'
            + data_note
        )
    else:  # measured
        toc = [("w1", "W1 四面消融" if zh else "W1 Ablation"), ("w4", "W4 意图面判读" if zh else "W4 Intent Read"), ("gate", "情景闸门回滚" if zh else "Episodic Gate")]
        h1 = "W1–W4 实测数据与负结果" if zh else "W1–W4 Measured Results"
        lede = "每一个默认开关都由预注册实验决定；输掉的机制公开数据并默认关闭。" if zh else "Every default is governed by a pre-registered protocol; negative results are published openly."
        content = (
            f'<h2 id="w1">{"W1 · 479 条真实查询四面消融" if zh else "W1 · Four-Facet Ablation (479 Queries)"}</h2>'
            + '<div class="bar-list" style="margin:18px 0 24px">'
            + '<div class="bar-row"><span><b>A</b> Content</span><div class="bar-track"><div class="bar-fill win" style="width:64.3%"></div></div><span class="bar-val">0.643</span></div>'
            + '<div class="bar-row"><span><b>D</b> +Graph</span><div class="bar-track"><div class="bar-fill" style="width:63.9%"></div></div><span class="bar-val">0.639</span></div>'
            + '<div class="bar-row"><span><b>C</b> 4-Facet</span><div class="bar-track"><div class="bar-fill" style="width:63.5%"></div></div><span class="bar-val">0.635</span></div>'
            + '<div class="bar-row"><span><b>B</b> +Lexical</span><div class="bar-track"><div class="bar-fill" style="width:58.9%"></div></div><span class="bar-val">0.589</span></div>'
            + '</div>'
            + '<div class="doc-table-wrap"><table><thead><tr><th>Rung</th><th>Recall@5</th><th>' + ("结论" if zh else "Verdict") + '</th></tr></thead><tbody>'
            + '<tr><td><b>A · Content vectors</b></td><td>0.643</td><td>Default ON</td></tr>'
            + '<tr><td><b>B · Content + Lexical</b></td><td>0.589</td><td>−5.4pp (OFF by default)</td></tr>'
            + '<tr><td><b>C · All 4 facets RRF</b></td><td>0.635</td><td>3.5× slower (OFF by default)</td></tr>'
            + '<tr><td><b>+ 1-hop Graph Expansion</b></td><td>+2.09pp</td><td>10–0, p=0.0019 (Default ON)</td></tr>'
            + '</tbody></table></div>'
            + f'<h2 id="w4">{"W4 · 意图面人工抽检" if zh else "W4 · Human Read of Intent Facet"}</h2>'
            + f'<p>{"抽样 50 条保留意图仅 38% 合理，正文贫瘠时倾向编造。Facetmark v2.4 起以 Contextual v2 上下文前缀嵌入替代其默认角色。" if zh else "Only 38% of kept generated intents held up in a blinded read; replaced as default context signal by Contextual v2 embeddings."}</p>'
            + f'<h2 id="gate">{"W2/W3 · 情景闸门对抗探针" if zh else "W2/W3 · Episodic Gate Probe"}</h2>'
            + f'<p>{"在 361 条对抗探针查询上误触发导致 −18.83pp（3 胜 71 负），已回滚为默认关闭。" if zh else "False triggers cost −18.83pp (3–71) on a 361-query adversarial probe; reverted to default OFF."}</p>'
            + data_note
        )

    toc_html = "".join(f'<a href="#{tid}">{lbl}</a>' for tid, lbl in toc)
    body = f"""
<div class="wrap doc-shell">
  <aside class="doc-toc"><h4>{"本页目录" if zh else "On this page"}</h4>{toc_html}</aside>
  <article class="doc-article">
    <h1>{h1}</h1>
    <p class="lede">{lede}</p>
    {content}
  </article>
</div>
"""
    return shell(page, lang, f"Facetmark · {h1}", lede, body)


def main() -> None:
    for lang in ("en", "zh"):
        for page in PAGES:
            name = page_href(page, lang)
            rendered = build_index(lang) if page == "index" else build_doc_page(page, lang)
            assert "@@" not in rendered, f"Placeholder survived in {name}"
            path = OUT / name
            path.write_text(rendered, encoding="utf-8")
            print(f"  {name:<22} {path.stat().st_size / 1024:5.1f} KB")


if __name__ == "__main__":
    main()
