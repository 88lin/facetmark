"""Interactive live-HTML product showcase and asymmetric Bento components for the landing page.

Zero external dependencies, zero network calls, full light/dark and zh/en support.
Degrades cleanly to readable semantic HTML when JavaScript is disabled.
"""

from __future__ import annotations


def live_workbench_html(zh: bool) -> str:
    """Full-width interactive Porcelain & Obsidian desktop workbench showcase for the Hero."""
    tabs = [
        ("search", "记忆检索" if zh else "Memory Search", True),
        ("graph", "关系星图" if zh else "Relation Graph", False),
        ("mcp", "MCP 协作 (13 工具)" if zh else "MCP Hub (13 Tools)", False),
        ("ext", "浏览器扩展" if zh else "Extension", False),
    ]
    tab_btns = "".join(
        f'<button type="button" class="sw-tab{" is-on" if on else ""}" '
        f'role="tab" aria-selected="{"true" if on else "false"}" '
        f'data-sw-tab="{key}">{label}</button>'
        for key, label, on in tabs
    )

    if zh:
        win_title = "Facetmark — 个人记忆书签工作台"
        q_placeholder = "按记忆搜索，例如：那次调 Docker 网络故障时存的排错"
        q_chips = [
            ("docker", "那次调 Docker 网络故障存的排错"),
            ("sqlite", "sqlite-vec 本地向量检索延迟"),
            ("mcp", "domain:github.com tag:mcp"),
        ]
        folders = [
            ("全部书签", "2,376", True),
            ("工程与排错", "418", False),
            ("数据库 / 检索", "312", False),
            ("AI 与 Agent", "289", False),
            ("前端设计灵感", "194", False),
        ]
        results = [
            (
                "docker",
                "Docker 容器 DNS 解析超时与 Fake-IP 代理排查实录",
                "engineering.notes.dev · 2026-09-14",
                "记录 FlClash / Mihomo 虚拟网卡下容器访问公网触发环回拦截的完整抓包过程与 DoH 回退方案。",
                [("内容面 0.94", "on"), ("同次保存", "sub")],
                True,
            ),
            (
                "sqlite",
                "sqlite-vec 嵌入式向量检索：单文件百万级延迟压测",
                "alexgarcia.xyz · 2026-08-22",
                "在单机 SQLite 内将 FTS5 词面与稠密向量结合，无需额外部署向量数据库的实战基准。",
                [("内容面 0.91", "on"), ("词面命中", "sub")],
                False,
            ),
            (
                "mcp",
                "Model Context Protocol 规范：本地知识库只读与安全归类",
                "modelcontextprotocol.io · 2026-10-03",
                "通过 stdio 与本地 HTTP 向 Claude Desktop / Cursor 暴露检索、引用综合与批量分类工具。",
                [("语义关联", "on"), ("1-Hop 扩展", "sub")],
                False,
            ),
        ]
        reader_badge = "AI 结构化摘要 · 基于本地正文"
        reader_title = "Docker 容器 DNS 解析超时与 Fake-IP 代理排查实录"
        reader_sum = "文章定位了本机开启 Fake-IP 代理后，应用层 SSRF 校验将 198.18.0.0/15 误判为私有地址的根因，并给出双栈放行与 DoH 自动回退配置。"
        reader_pts = [
            "识别 IPv4 198.18.0.0/15 与 IPv6 fc00::/7 虚拟网段，避免误拦截",
            "系统代理返回 socks5:// 时自动跳过并回退回环 HTTP 代理",
            "保留原始书签与个人本地笔记，抓取失败不覆盖历史摘要",
        ]
        reader_rel_h = "同次保存 · 1-Hop 关联"
        reader_rel = [
            "Clash Meta Fake-IP 路由表与 DNS 劫持原理",
            "Linux systemd-resolved 缓存刷新备忘",
        ]
        graph_h = "以「Docker DNS 排错」为中心的 1-Hop 记忆星图"
        graph_sub = "搜索结果旁独立展示关联节点，绝不污染主排序"
        graph_center = "Docker 排错"
        graph_nodes = [
            ("Clash Fake-IP", "同次保存", "blue"),
            ("DoH 回退", "语义关联", "iris"),
            ("SSRF 校验", "语义关联", "iris"),
            ("v2 网络配置", "新旧版本", "rose"),
            ("systemd-dns", "同次保存", "blue"),
            ("notes.dev", "同域名", "aqua"),
        ]
        mcp_status = "本地 stdio / HTTP 就绪 · 13 个工具 · 3 类资源"
        mcp_tools = [
            ("search_bookmarks", "四面记忆检索", True),
            ("organize_bookmarks", "批量归类 / 打标（永不删库）", False),
            ("synthesize", "带编号引用的综合回答", False),
            ("manage_taxonomy", "文件夹与标签重命名 / 合并", False),
        ]
        mcp_req = 'tool: "search_bookmarks"\nargs: { "query": "Docker Fake-IP 排查", "limit": 5 }'
        mcp_res = '{\n  "hits": 5, "elapsed_ms": 14.2,\n  "top": "Docker 容器 DNS 解析超时与 Fake-IP 代理排查实录",\n  "related_1hop": 2, "deleted": 0\n}'
        ext_q = "sqlite vector"
        ext_save = "一键存当前页"
        ext_hits = [
            ("sqlite-vec 嵌入式向量检索：单文件延迟压测", "内容面 · 词面"),
            ("FTS5 中文分词与三元组混合索引笔记", "词面 · 片段"),
        ]
        ext_rel_h = "同次保存的关联页面"
        ext_rel = "SQLite WAL 模式并发读优化清单"
    else:
        win_title = "Facetmark — Personal Memory Bookmark Workbench"
        q_placeholder = "Search by memory: e.g. that Docker DNS outage debug post"
        q_chips = [
            ("docker", "that Docker DNS outage debug post"),
            ("sqlite", "sqlite-vec local vector latency"),
            ("mcp", "domain:github.com tag:mcp"),
        ]
        folders = [
            ("All Bookmarks", "2,376", True),
            ("Systems & Ops", "418", False),
            ("Search & SQLite", "312", False),
            ("AI & MCP", "289", False),
            ("Design Craft", "194", False),
        ]
        results = [
            (
                "docker",
                "Debugging Docker DNS Timeouts Under Fake-IP Proxies",
                "engineering.notes.dev · 2026-09-14",
                "Walkthrough of why SSRF guards reject 198.18.0.0/15 virtual ranges and how dual-stack allowlisting plus DoH fallback solves it.",
                [("Content 0.94", "on"), ("Same Session", "sub")],
                True,
            ),
            (
                "sqlite",
                "sqlite-vec Benchmarks: Single-File Local Vector Search",
                "alexgarcia.xyz · 2026-08-22",
                "Combining FTS5 lexical matching with dense embeddings inside one portable SQLite file without running a separate vector server.",
                [("Content 0.91", "on"), ("Lexical", "sub")],
                False,
            ),
            (
                "mcp",
                "Model Context Protocol: Safe Agent Curation Over Local Data",
                "modelcontextprotocol.io · 2026-10-03",
                "Expose memory search, cited synthesis, and batch taxonomy organization to Claude Desktop & Cursor over stdio or loopback HTTP.",
                [("Semantic", "on"), ("1-Hop Graph", "sub")],
                False,
            ),
        ]
        reader_badge = "AI Overview · Grounded in Saved Body"
        reader_title = "Debugging Docker DNS Timeouts Under Fake-IP Proxies"
        reader_sum = "Identifies why local Fake-IP proxy ranges trip private-IP SSRF checks during bulk fetches and outlines dual-stack proxy handling with automatic DoH fallback."
        reader_pts = [
            "Recognizes IPv4 198.18.0.0/15 and IPv6 fc00::/7 virtual ranges safely",
            "Skips socks5:// system proxy entries and falls back to loopback HTTP",
            "Preserves original titles, local notes, and prior summaries on fetch errors",
        ]
        reader_rel_h = "Saved Around This · 1-Hop"
        reader_rel = [
            "Clash Meta Fake-IP Routing & DNS Interception Notes",
            "Linux systemd-resolved Cache Flush Reference",
        ]
        graph_h = "1-Hop Memory Relation Graph Around Docker DNS"
        graph_sub = "Rendered beside ranked hits — never mixed into the primary ranking"
        graph_center = "Docker DNS"
        graph_nodes = [
            ("Fake-IP Proxy", "Session", "blue"),
            ("DoH Fallback", "Semantic", "iris"),
            ("SSRF Guard", "Semantic", "iris"),
            ("v2 Net Config", "Supersession", "rose"),
            ("systemd-dns", "Session", "blue"),
            ("notes.dev", "Domain", "aqua"),
        ]
        mcp_status = "Local stdio / HTTP Ready · 13 Tools · 3 Resources"
        mcp_tools = [
            ("search_bookmarks", "Four-facet memory retrieval", True),
            ("organize_bookmarks", "Batch move & tag (never deletes)", False),
            ("synthesize", "Cited answer from your library", False),
            ("manage_taxonomy", "Rename or merge folders & tags", False),
        ]
        mcp_req = 'tool: "search_bookmarks"\nargs: { "query": "Docker Fake-IP debug", "limit": 5 }'
        mcp_res = '{\n  "hits": 5, "elapsed_ms": 14.2,\n  "top": "Debugging Docker DNS Timeouts Under Fake-IP Proxies",\n  "related_1hop": 2, "deleted": 0\n}'
        ext_q = "sqlite vector"
        ext_save = "Save Page"
        ext_hits = [
            ("sqlite-vec Benchmarks: Single-File Local Vector Search", "Content · Lexical"),
            ("FTS5 Trigram + CJK Segment Hybrid Notes", "Lexical · Segments"),
        ]
        ext_rel_h = "Saved Around These"
        ext_rel = "SQLite WAL Concurrent Read Checklist"

    # Build Panel 1: Live 3-Pane Memory Workbench
    folder_html = "".join(
        f'<div class="sw-folder{" is-on" if on else ""}">'
        f'<span class="sw-dot"></span><span class="sw-fn">{name}</span>'
        f'<span class="sw-fc">{cnt}</span></div>'
        for name, cnt, on in folders
    )
    q_chips_html = "".join(
        f'<button type="button" class="sw-qchip{" is-on" if idx == 0 else ""}" '
        f'data-sw-query="{key}">{label}</button>'
        for idx, (key, label) in enumerate(q_chips)
    )
    res_html = "".join(
        f'<div class="sw-item{" is-on" if on else ""}" data-sw-item="{key}">'
        f'<div class="sw-item-top"><span class="sw-item-t">{title}</span></div>'
        f'<div class="sw-item-m">{meta}</div>'
        f'<p class="sw-item-p">{desc}</p>'
        f'<div class="sw-badges">'
        + "".join(f'<span class="sw-b {bcls}">{blabel}</span>' for blabel, bcls in badges)
        + "</div></div>"
        for key, title, meta, desc, badges, on in results
    )
    pts_html = "".join(f"<li>{pt}</li>" for pt in reader_pts)
    rel_html = "".join(f'<div class="sw-rel-item">{item}</div>' for item in reader_rel)

    # Build Panel 2: Interactive SVG Relation Graph
    coords = [
        (118, 56),
        (362, 56),
        (414, 152),
        (344, 240),
        (136, 240),
        (68, 152),
    ]
    cx, cy = 240, 148
    svg_edges = []
    svg_nodes = []
    for (nx, ny), (label, kind, tone) in zip(coords, graph_nodes, strict=True):
        svg_edges.append(
            f'<line class="sw-ge sw-gt-{tone}" x1="{cx}" y1="{cy}" x2="{nx}" y2="{ny}"/>'
        )
        svg_nodes.append(
            f'<g class="sw-gn sw-gt-{tone}">'
            f'<circle cx="{nx}" cy="{ny}" r="9" class="sw-gdot"/>'
            f'<text x="{nx}" y="{ny - 15 if ny < cy else ny + 22}" text-anchor="middle" class="sw-glab">{label}</text>'
            f'<text x="{nx}" y="{ny - 28 if ny < cy else ny + 35}" text-anchor="middle" class="sw-gkind">{kind}</text>'
            f"</g>"
        )
    graph_svg = (
        '<svg class="sw-gsvg" viewBox="0 0 480 296" role="img" '
        f'aria-label="{graph_h}">'
        + "".join(svg_edges)
        + f'<circle cx="{cx}" cy="{cy}" r="34" class="sw-ghalo"/>'
        + f'<circle cx="{cx}" cy="{cy}" r="22" class="sw-gcenter"/>'
        + f'<text x="{cx}" y="{cy + 4}" text-anchor="middle" class="sw-gclab">{graph_center}</text>'
        + "".join(svg_nodes)
        + "</svg>"
    )

    # Build Panel 3: 13-Tool MCP Hub
    mcp_tool_html = "".join(
        f'<div class="sw-mtool{" is-on" if on else ""}">'
        f'<code>{name}</code><span>{desc}</span></div>'
        for name, desc, on in mcp_tools
    )

    # Build Panel 4: Extension Popup
    ext_hits_html = "".join(
        f'<div class="sw-ehit"><strong>{title}</strong><span>{meta}</span></div>'
        for title, meta in ext_hits
    )

    return (
        '<div class="showcase-stage" data-showcase>'
        '<div class="sw-window">'
        '<div class="sw-topbar">'
        '<div class="sw-lights" aria-hidden="true"><i></i><i></i><i></i></div>'
        f'<div class="sw-wintitle">{win_title}</div>'
        f'<div class="sw-tabs" role="tablist">{tab_btns}</div>'
        "</div>"
        # Panel 1: Search
        '<div class="sw-panel is-on" data-sw-panel="search" role="tabpanel">'
        '<div class="sw-searchbar">'
        '<span class="sw-sicon" aria-hidden="true">&#x2315;</span>'
        f'<span class="sw-squery" data-sw-active-query>{q_placeholder}</span>'
        '<span class="sw-skbd">Ctrl+K</span>'
        "</div>"
        f'<div class="sw-qchips">{q_chips_html}</div>'
        '<div class="sw-wb">'
        f'<div class="sw-rail">{folder_html}</div>'
        f'<div class="sw-list">{res_html}</div>'
        '<div class="sw-reader">'
        f'<span class="sw-rbadge">{reader_badge}</span>'
        f'<h3 class="sw-rtitle">{reader_title}</h3>'
        f'<p class="sw-rsum">{reader_sum}</p>'
        f'<ul class="sw-rpts">{pts_html}</ul>'
        f'<div class="sw-rel"><span class="sw-rel-h">{reader_rel_h}</span>{rel_html}</div>'
        "</div>"
        "</div>"
        "</div>"
        # Panel 2: Graph
        '<div class="sw-panel" data-sw-panel="graph" role="tabpanel" hidden>'
        '<div class="sw-graph-wrap">'
        f'<div class="sw-graph-head"><strong>{graph_h}</strong><span>{graph_sub}</span></div>'
        f"{graph_svg}"
        "</div>"
        "</div>"
        # Panel 3: MCP Hub
        '<div class="sw-panel" data-sw-panel="mcp" role="tabpanel" hidden>'
        f'<div class="sw-mcp-bar"><span class="sw-live-dot"></span><span>{mcp_status}</span></div>'
        '<div class="sw-mcp-grid">'
        f'<div class="sw-mtools">{mcp_tool_html}</div>'
        '<div class="sw-mcode">'
        f'<pre><code>{mcp_req}</code></pre>'
        f'<pre class="sw-mres"><code>{mcp_res}</code></pre>'
        "</div>"
        "</div>"
        "</div>"
        # Panel 4: Extension Popup
        '<div class="sw-panel" data-sw-panel="ext" role="tabpanel" hidden>'
        '<div class="sw-ext-stage">'
        '<div class="sw-ext-card">'
        f'<div class="sw-ext-top"><span class="sw-ext-q">{ext_q}</span>'
        f'<span class="sw-ext-btn">{ext_save}</span></div>'
        f'<div class="sw-ext-list">{ext_hits_html}</div>'
        f'<div class="sw-ext-rel"><span class="sw-ext-rh">{ext_rel_h}</span>'
        f'<div class="sw-ehit"><strong>{ext_rel}</strong></div></div>'
        "</div>"
        "</div>"
        "</div>"
        "</div>"
        "</div>"
    )


def bento_capabilities_html(zh: bool) -> str:
    """Asymmetric 12-column Bento grid showcasing Facetmark's four core pillars."""
    if zh:
        cards = [
            (
                "span-7 is-aura",
                "四面记忆检索引擎",
                "词面双 FTS5（中文分词 + 三元组）与 Contextual v2 语义向量并行召回，再结合保存会话与 1-Hop 关系图，把“只记得大概意思”的旧网页精准捞回。",
                [("内容向量 0.643", True), ("图扩展 +2.09pp", False), ("重排 +4.80pp@1", False)],
            ),
            (
                "span-5",
                "保存会话与关系星图",
                "按收藏时间自动聚类同一批次存下的书签，构建 5 类有向/无向关系边，在阅读器旁独立展示关联星图。",
                [("同次保存", False), ("语义近邻", False), ("新旧替代", False)],
            ),
            (
                "span-5",
                "13 工具 MCP Agent 中心",
                "支持 stdio 与带鉴权本地 HTTP，让 Claude Desktop、Cursor、Codex 直接检索书签、引用综合或批量整理文件夹与标签。",
                [("search_bookmarks", True), ("organize_bookmarks", False), ("永不静默删库", False)],
            ),
            (
                "span-7",
                "本地优先、只读与免 Key 可用",
                "全部数据存放在单个便携 SQLite 文件中；对浏览器书签只读不写回；支持双栈 Fake-IP 代理抓取与本机 Codex / Claude Code / OpenCode 直连。",
                [("单文件 SQLite", False), ("只读浏览器", False), ("零 Key 词面检索", False)],
            ),
        ]
    else:
        cards = [
            (
                "span-7 is-aura",
                "Four-Facet Memory Retrieval",
                "Combines dual FTS5 lexical indexes (word segments + character trigrams) with Contextual v2 embeddings, saving sessions, and 1-hop graph expansion so vague memories still land.",
                [("Content 0.643", True), ("1-Hop Graph +2.09pp", False), ("Rerank +4.80pp@1", False)],
            ),
            (
                "span-5",
                "Saving Sessions & Relation Graph",
                "Clusters bookmarks saved in the same burst and maps 5 relation edge types into an interactive SVG constellation right beside your reader.",
                [("Session", False), ("Semantic", False), ("Supersession", False)],
            ),
            (
                "span-5",
                "13-Tool MCP Agent Hub",
                "Speaks MCP over stdio and authenticated loopback HTTP so Claude Desktop, Cursor, and Codex can search, synthesize citations, and organize folders safely.",
                [("search_bookmarks", True), ("organize_bookmarks", False), ("Zero Silent Deletes", False)],
            ),
            (
                "span-7",
                "Local-First, Read-Only & Keyless Ready",
                "Lives in one portable SQLite file, never writes to your browser profile, handles dual-stack Fake-IP proxies, and supports keyless local Codex / Claude Code / OpenCode agents.",
                [("Single SQLite File", False), ("Read-Only Browser", False), ("Keyless Lexical Search", False)],
            ),
        ]

    out = ['<div class="bento-grid">']
    for cls, title, body, pills in cards:
        phtml = "".join(
            f'<span class="bento-pill{" is-on" if on else ""}">{label}</span>'
            for label, on in pills
        )
        out.append(
            f'<article class="card bento-card {cls}">'
            f"<h3>{title}</h3>"
            f"<p>{body}</p>"
            f'<div class="bento-pills">{phtml}</div>'
            "</article>"
        )
    out.append("</div>")
    return "".join(out)


def extension_showcase_html(zh: bool) -> str:
    """Live Porcelain & Obsidian HTML preview of the Manifest V3 Extension popup + options."""
    if zh:
        p_head = "Facetmark 扩展 · Ctrl+Shift+K"
        p_query = "sqlite vector"
        p_save = "存当前页"
        p_status = "2 条命中 · 12 ms · 仅连接 127.0.0.1:8787"
        p_rows = [
            ("sqlite-vec 嵌入式向量检索：单文件百万级压测", "alexgarcia.xyz", "内容面 · 词面"),
            ("FTS5 中文分词与三元组混合索引实践", "notes.local.dev", "词面 · 片段"),
        ]
        p_rel_h = "同次保存 · 1-Hop 关联"
        p_rel = "SQLite WAL 模式并发读优化备忘"
        o_head = "扩展连接设置 · 零账号本地配对"
        o_fields = [
            ("本地服务地址", "http://127.0.0.1:8787"),
            ("配对令牌", "fm_tok_••••••••••••8f2a"),
            ("通道 B 协同抓取", "已开启 · 仅处理登录墙 / SPA 队列"),
            ("只读保护", "永不修改浏览器原生书签栏"),
        ]
    else:
        p_head = "Facetmark Extension · Ctrl+Shift+K"
        p_query = "sqlite vector"
        p_save = "Save Page"
        p_status = "2 hits · 12 ms · loopback 127.0.0.1:8787 only"
        p_rows = [
            ("sqlite-vec Benchmarks: Single-File Local Vectors", "alexgarcia.xyz", "Content · Lexical"),
            ("FTS5 Trigram + CJK Segment Hybrid Notes", "notes.local.dev", "Lexical · Segments"),
        ]
        p_rel_h = "Saved Around These · 1-Hop"
        p_rel = "SQLite WAL Concurrent Read Checklist"
        o_head = "Extension Pairing · Zero-Account Localhost"
        o_fields = [
            ("Local Endpoint", "http://127.0.0.1:8787"),
            ("Pairing Token", "fm_tok_••••••••••••8f2a"),
            ("Channel B Capture", "Enabled · queued login walls & SPAs only"),
            ("Read-Only Guard", "Never writes to your browser bookmark store"),
        ]

    rows_html = "".join(
        f'<div class="ex-row"><div class="ex-row-t">{t}</div>'
        f'<div class="ex-row-m"><span>{d}</span><span class="ex-tag">{b}</span></div></div>'
        for t, d, b in p_rows
    )
    fields_html = "".join(
        f'<div class="ex-field"><span class="ex-fk">{k}</span><code class="ex-fv">{v}</code></div>'
        for k, v in o_fields
    )
    return (
        '<div class="ext-duo reveal">'
        '<div class="ext-frame">'
        f'<div class="ext-fhead"><span>{p_head}</span></div>'
        f'<div class="ext-search"><span>{p_query}</span><span class="ext-save-pill">{p_save}</span></div>'
        f'<div class="ext-stat">{p_status}</div>'
        f'<div class="ext-rows">{rows_html}</div>'
        f'<div class="ext-group"><span>{p_rel_h}</span><div class="ex-row"><div class="ex-row-t">{p_rel}</div></div></div>'
        "</div>"
        '<div class="ext-frame">'
        f'<div class="ext-fhead"><span>{o_head}</span></div>'
        f'<div class="ext-fields">{fields_html}</div>'
        "</div>"
        "</div>"
    )
