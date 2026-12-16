#!/usr/bin/env python3
"""Build the facetmark landing site.

Fourteen static pages in two languages, no build dependencies:

    index.html     index.zh.html      the landing page
    guide.html     guide.zh.html      install -> import -> index -> search -> serve
    measured.html  measured.zh.html   every retrieval claim and its protocol

Copy is held in content_en.py / content_zh.py so that the two languages stay
structurally identical and drift is visible in a diff.  Run:

    python docs/landing/build.py
"""

from __future__ import annotations

import html
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from content_en import EN, REPO  # noqa: E402
from content_zh import ZH  # noqa: E402


def project_version() -> str:
    """The version the site claims, read from the package rather than typed.

    The footer said ``v1.6.1`` while the product was ``2.0.0``. Nothing caught
    it: every test on this site checks how it looks, and none of them asks
    whether what it says is true. Read rather than imported, so building the
    site does not require the package to be installed.
    """
    init = os.path.join(HERE, "..", "..", "src", "facetmark", "__init__.py")
    with open(init, encoding="utf-8") as fh:
        m = re.search(r'__version__\s*=\s*"([^"]+)"', fh.read())
    if not m:
        raise SystemExit(f"no __version__ in {init}")
    return m.group(1)


#: Facts the site states that the repository already knows. Written as
#: ``@@NAME@@`` in the content and filled in once per page, so the claim and
#: the source of truth cannot drift apart.
#:
#: A plain substitution rather than ``str.format``: half this site is code
#: samples, and a shell brace or a JSON object would make a format string
#: raise or, worse, silently eat a pair of braces.
DERIVED = {"@@VERSION@@": project_version()}


def fill_derived(doc: str) -> str:
    for token, value in DERIVED.items():
        doc = doc.replace(token, value)
    return doc


# Where the pages are actually served, derived from REPO so a move of the
# repository does not leave a stale absolute URL behind.  Link previews need
# absolute image URLs, which is the only reason the site knows its own address.
_OWNER, _NAME = REPO.rstrip("/").split("/")[-2:]
SITE_BASE = f"https://{_OWNER}.github.io/{_NAME}"

# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------

_TAG = re.compile(r"<[^>]+>")
_NUMISH = re.compile(r"^[+\-\u2212]?[\d.,]+\s*(pp|ms|s|%|\u00d7|x|/\s*[\d.,]+)?$")


def _plain(cell: str) -> str:
    return html.unescape(_TAG.sub("", cell)).strip()


def _is_num(cell: str) -> bool:
    p = _plain(cell)
    return bool(p) and bool(_NUMISH.match(p))


def esc(text: str) -> str:
    return html.escape(text, quote=False)


# --------------------------------------------------------------------------
# block renderer for the guide / measured mini-language
# --------------------------------------------------------------------------


_SH_FLAG = re.compile(r"(?<!\S)(--?[a-zA-Z0-9][\w.-]*)")
_SH_STR = re.compile(r'("[^"]*"|\'[^\']*\')')
_KV_JSON = re.compile(r'^(\s*)("[^"]+")(\s*:\s*)(.*)$')
_KV_TOML = re.compile(r"^(\s*)([A-Za-z0-9_.-]+)(\s*=\s*)(.*)$")


def _hl_shell_line(raw: str) -> str:
    stripped = raw.strip()
    if not stripped:
        return '<span class="cl cl-blank"></span>'
    if stripped.startswith("#"):
        return f'<span class="cl cl-cm"><span class="tok-cm">{esc(raw)}</span></span>'
    # Split trailing inline comment if preceded by whitespace
    body, cm = raw, ""
    m_cm = re.search(r"(\s+#.*)$", raw)
    if m_cm:
        body = raw[: m_cm.start()]
        cm = m_cm.group(1)
    # Highlight command name (first token), flags, and quoted strings
    lead = len(body) - len(body.lstrip())
    indent = body[:lead]
    rest = body[lead:]
    parts = rest.split(" ", 1)
    cmd = parts[0]
    tail = (" " + parts[1]) if len(parts) > 1 else ""

    def _hl_tail(seg: str) -> str:
        out: list[str] = []
        pos = 0
        for m in _SH_STR.finditer(seg):
            before = seg[pos : m.start()]
            out.append(_SH_FLAG.sub(r'<span class="tok-flag">\1</span>', esc(before)))
            out.append(f'<span class="tok-str">{esc(m.group(0))}</span>')
            pos = m.end()
        out.append(_SH_FLAG.sub(r'<span class="tok-flag">\1</span>', esc(seg[pos:])))
        return "".join(out)

    # Continuation lines (e.g. indented args after `\`) don't get a new `$` prompt
    cls = "cl cl-cont" if lead >= 2 else "cl cl-sh"
    html_line = f'{esc(indent)}<span class="tok-cmd">{esc(cmd)}</span>{_hl_tail(tail)}'
    if cm:
        html_line += f'<span class="tok-cm">{esc(cm)}</span>'
    return f'<span class="{cls}">{html_line}</span>'


def _hl_config_line(raw: str) -> str:
    stripped = raw.strip()
    if not stripped:
        return ""
    if stripped.startswith("#") or stripped.startswith("//"):
        return f'<span class="tok-cm">{esc(raw)}</span>'
    if stripped.startswith("[") and stripped.endswith("]"):
        return f'<span class="tok-cmd">{esc(raw)}</span>'
    m = _KV_JSON.match(raw) or _KV_TOML.match(raw)
    if m:
        indent, key, sep, val = m.groups()
        val_hl = _SH_STR.sub(r'<span class="tok-str">\1</span>', esc(val))
        return f'{esc(indent)}<span class="tok-key">{esc(key)}</span>{esc(sep)}{val_hl}'
    return _SH_STR.sub(r'<span class="tok-str">\1</span>', esc(raw))


def _highlight_code(label: str, code: str) -> tuple[str, str]:
    text = code.strip("\n")
    low = label.strip().lower()
    if any(k in low for k in ("shell", "bash", "sh", "zsh", "powershell", "cmd")):
        lines = [_hl_shell_line(ln) for ln in text.split("\n")]
        return "shell", "\n".join(lines)
    if any(k in low for k in ("json", "toml", "yaml", "yml", "ini", "config")):
        lines = [_hl_config_line(ln) for ln in text.split("\n")]
        return "config", "\n".join(lines)
    return "plain", esc(text)


def r_cb(label: str, code: str) -> str:
    """A code block with macOS traffic-light dots, syntax colors, and a copy button."""
    lang_kind, highlighted = _highlight_code(label, code)
    return (
        f'<div class="win lite cb" data-lang="{lang_kind}">'
        '<div class="win-bar">'
        '<span class="win-left">'
        '<span class="win-dots" aria-hidden="true"><i></i><i></i><i></i></span>'
        f'<span class="win-name">{esc(label)}</span>'
        "</span>"
        f'<button type="button" data-copy data-label="{esc(COPY["label"])}" '
        f'data-done="{esc(COPY["done"])}">{esc(COPY["label"])}</button></div>'
        # tabindex: the block scrolls sideways on a narrow screen, and a
        # scrollable region a keyboard cannot reach is an axe violation
        # (`scrollable-region-focusable`) on every page that has one.
        f'<pre tabindex="0"><code>{highlighted}</code></pre>'
        "</div>"
    )


def r_table(head: list[str], rows: list[list[str]], win: tuple[int, ...] = ()) -> str:
    out = ['<div class="tw"><table><thead><tr>']
    out += [f"<th>{h}</th>" for h in head]
    out.append("</tr></thead><tbody>")
    for i, row in enumerate(rows):
        cls = ' class="win"' if i in win else ""
        out.append(f"<tr{cls}>")
        for j, cell in enumerate(row):
            tag = "th" if False else "td"
            klass = ' class="num"' if j and _is_num(cell) else ""
            out.append(f"<{tag}{klass}>{cell}</{tag}>")
        out.append("</tr>")
    out.append("</tbody></table></div>")
    return "".join(out)


def r_block(b: tuple) -> str:
    kind = b[0]
    if kind == "p":
        return f"<p>{b[1]}</p>"
    if kind == "h3":
        return f"<h3>{b[1]}</h3>"
    if kind == "ul":
        return "<ul>" + "".join(f"<li>{x}</li>" for x in b[1]) + "</ul>"
    if kind == "ol":
        return "<ol>" + "".join(f"<li>{x}</li>" for x in b[1]) + "</ol>"
    if kind == "steps":
        return '<ol class="steps">' + "".join(f"<li>{x}</li>" for x in b[1]) + "</ol>"
    if kind == "cb":
        return r_cb(b[1], b[2])
    if kind == "table":
        return r_table(b[1], b[2], tuple(b[3]) if len(b) > 3 else ())
    if kind == "callout":
        return f'<div class="callout {b[1]}"><div class="t">{b[2]}</div>{b[3]}</div>'
    if kind == "shot":
        # A framed screenshot inside a doc section. `_shot` pins margin:0 for
        # the grid it was written for, so the wrapper puts the vertical rhythm
        # back and caps the width at the reading column.
        dark = (b[4], b[5]) if len(b) > 4 else None
        return (
            '<div style="max-width:var(--readw);margin:var(--sp-5) 0">'
            + _shot((b[1], b[2], b[3]), dark)
            + "</div>"
        )
    if kind == "dashed":
        # A hand-drawn frame. `tone` is "" for the brand hue, or lex / intent /
        # context. The label is the frame's name and is never decoration: it
        # is what a reader who cannot see the hue reads instead of it.
        cls = f"sketch {b[1]}".strip()
        return f'<div class="{cls}"><span class="label">{b[2]}</span>{r_blocks(b[3])}</div>'
    if kind == "tintcard":
        cls = f"tintcard {b[1]}".strip()
        return f'<div class="{cls}"><div class="t">{b[2]}</div>{r_blocks(b[3])}</div>'
    if kind == "tintrow":
        inner = "".join(
            f'<div class="tintcard {tone}"><div class="t">{title}</div>{r_blocks(body)}</div>'
            for tone, title, body in b[1]
        )
        return f'<div class="tintrow">{inner}</div>'
    if kind == "raw":
        return b[1]
    raise ValueError(f"unknown block: {kind!r}")


def r_blocks(blocks: list[tuple]) -> str:
    return "".join(r_block(b) for b in blocks)


# --------------------------------------------------------------------------
# the pipeline diagram
#
# Hand-authored SVG rather than an image, so it inherits the theme tokens,
# stays sharp at any zoom, and the text is selectable and translatable.
# --------------------------------------------------------------------------

DIAGRAM = {
    "en": {
        "zones": ["01 INPUT", "02 PARALLEL RECALL", "03 FUSION & RANK", "04 OUTPUT & GRAPH"],
        "q": ("Your Query", "one line, typed"),
        "u": ("Understand", "language & intent"),
        "f": [
            ("Lexical · Trigram", "FTS5 over characters", "off by default"),
            ("Lexical · Segments", "FTS5 over words", "off by default"),
            ("Content Vector", "dense body embedding", ""),
            ("Intent Vector", "generated questions", "off by default"),
        ],
        "parallel": ("four facets, in parallel", "one of them is on by default"),
        "rrf": ("RRF Fusion", "k = 60"),
        "post": ("Post-Stages", ["context gate", "cold layer", "reranker"]),
        "hits": ("Ranked Hits", "top-k results"),
        "graph": ("1-Hop Graph", "session + semantic edges"),
        "linked": ("Related Group", "separate list"),
        "legend_on": "Shipped default active path",
        "legend_off": "Built & tested, off by default",
        "branch": "branches off the fusion step",
        "pause": "Pause flow",
        "play": "Play flow",
        "hint": "Click any stage to inspect its protocol verdict",
        "specs": {
            "query": ("Your Query", "Active · Input", "Accepts natural language, exact error strings, or structured filters like domain:, tag:, added:<7d."),
            "understand": ("Understand", "Active · Parser", "Detects CJK/Latin language, parses structured filter operators, and routes filter-only queries without calling any model."),
            "lex_tri": ("Lexical · Trigram", "Off by default · −5.4pp when fused", "FTS5 character trigram index for exact IDs, code, and CJK substrings. Available automatically when no embedding model is configured."),
            "lex_seg": ("Lexical · Segments", "Off by default · −5.4pp when fused", "FTS5 word-segmented index over title, URL, and body. Kept testable via --config C."),
            "content": ("Content Vector", "Active · W1 Winner (0.643 Recall@5)", "Dense embedding of extracted page body (not just title). Highest measured recall on 479 real queries at 148 ms p50."),
            "intent": ("Intent Vector", "Off by default · 38% plausible", "Candidate questions generated per page and self-filtered. Switched off by default after W4 intent-strata measurement."),
            "rrf": ("RRF Fusion (k = 60)", "Active · Rank Aggregator", "Reciprocal Rank Fusion combines active candidate lists without needing score calibration across models."),
            "post": ("Post-Stages", "Active · Rerank +4.80pp R@1", "Reranker lifts Recall@1 by +4.80pp; cold layer demotes dead links without deleting; episodic context gate rolled back (−18.83pp)."),
            "hits": ("Ranked Hits", "Active · Primary Output", "Deterministic ranked bookmark list with matched-facet badges and preserved reading context."),
            "graph": ("1-Hop Graph Expansion", "Active · +2.09pp, 10W/0L, 9ms", "Walks one hop along save-session and semantic edges from fused hits."),
            "linked": ("Related Group", "Active · Separate Section", "Returned alongside ranked hits as a dedicated group so related pages never pollute primary ranking."),
        },
    },
    "zh": {
        "zones": ["01 输入解析", "02 四路并行召回", "03 融合与后置", "04 排序与图谱"],
        "q": ("你的问题", "打出来的一句话"),
        "u": ("理解与解析", "语言、过滤语法"),
        "f": [
            ("词面 · 三元组", "FTS5 按字符切", "默认关闭"),
            ("词面 · 分词", "FTS5 按词切", "默认关闭"),
            ("内容向量", "正文稠密嵌入", ""),
            ("意图向量", "生成问句嵌入", "默认关闭"),
        ],
        "parallel": ("四路并行", "默认只开一路"),
        "rrf": ("RRF 融合", "k = 60"),
        "post": ("后置阶段", ["情景闸门", "冷层降权", "重排"]),
        "hits": ("排序结果", "主结果列表"),
        "graph": ("一跳图扩展", "会话边 + 语义边"),
        "linked": ("相关推荐", "单独成组"),
        "legend_on": "默认真正执行的激活路径",
        "legend_off": "已实现并实测，默认关闭",
        "branch": "从融合这一步分出去",
        "pause": "暂停流动",
        "play": "播放流动",
        "hint": "点击任意节点查看实测结论与默认状态",
        "specs": {
            "query": ("你的问题", "激活 · 查询入口", "支持自然语言描述、精确报错串、中文子串以及 domain: / tag: / added:<7d 等过滤语法。"),
            "understand": ("理解与解析", "激活 · 查询路由", "识别中英文与过滤操作符；纯过滤查询直接走本地 SQLite 浏览，完全不调用模型。"),
            "lex_tri": ("词面 · 三元组", "默认关闭 · 融合损 5.4pp", "FTS5 字符三元组索引，擅长精确代码、报错与无空格中文；未配置向量模型时自动兜底。"),
            "lex_seg": ("词面 · 分词", "默认关闭 · 融合损 5.4pp", "FTS5 分词索引，覆盖标题、URL 与正文；可通过 --config C 随时开启对比。"),
            "content": ("内容向量", "默认开启 · W1 赢家 0.643 Recall@5", "基于正文抽取结果计算稠密向量而非仅标题。479 条真实查询实测最高召回，p50 延迟 148 ms。"),
            "intent": ("意图向量", "默认关闭 · 仅 38% 意图站得住", "模型为页面生成候选问句并做回捞过滤，W4 实测后默认关闭以降低延迟与噪音。"),
            "rrf": ("RRF 融合 (k = 60)", "默认开启 · 排名融合", "倒数排名融合将各激活通道结果合并，无需跨模型校准原始分数。"),
            "post": ("后置阶段", "默认开启 · 重排 +4.80pp R@1", "重排提升 Recall@1 (+4.80pp)；冷层仅降权死链永不删除；情景门因 −18.83pp 已默认回滚。"),
            "hits": ("排序结果", "激活 · 主结果输出", "输出最终排序列表，每条附带命中面标记，点击预览不丢失检索上下文。"),
            "graph": ("一跳图扩展", "默认开启 · +2.09pp，10 胜 0 负，9 ms", "沿保存会话边与语义边向外扩展一跳，发掘同批次收藏的相关页面。"),
            "linked": ("相关推荐", "默认开启 · 独立分组", "作为单独一组返回，永不混入主排序结果，保持主列表精准。"),
        },
    },
}

FACET_Y = (54, 130, 206, 282)
FACET_H = 60
MID = FACET_Y[2] + FACET_H // 2
ON = 2


def _svg_node(
    nid: str,
    x: int,
    y: int,
    w: int,
    h: int,
    title: str,
    sub: str,
    badge: str = "",
    cls: str = "",
) -> str:
    """One zero-flicker, zero-black-outline interactive SVG flowchart node."""
    b_html = ""
    if badge:
        bw = max(36, len(badge) * 7 + 16)
        bx = x + w - bw - 10
        by = y + 10
        bcls = "an-pill-on" if "is-primary" in cls or "is-active" in cls else "an-pill-off"
        b_html = (
            f'<rect class="{bcls}" x="{bx}" y="{by}" width="{bw}" height="18" rx="9"/>'
            f'<text class="{bcls}-t" x="{bx + bw / 2:.1f}" y="{by + 12.2:.1f}" text-anchor="middle">{esc(badge)}</text>'
        )
    tx = x + 14
    ty1 = y + (25 if badge else 26)
    ty2 = y + (44 if badge else 45)
    return (
        f'<g class="an{(" " + cls) if cls else ""}" data-arch-node="{nid}" tabindex="0" role="button">'
        f'<rect class="an-bg" x="{x}" y="{y}" width="{w}" height="{h}" rx="14" stroke-width="1.25"/>'
        f'<text class="an-title" x="{tx}" y="{ty1}" text-anchor="start">{esc(title)}</text>'
        f'<text class="an-sub" x="{tx}" y="{ty2}" text-anchor="start">{esc(sub)}</text>'
        f"{b_html}</g>"
    )


def diagram(lang: str) -> str:
    """Crisp modern animated SVG flowchart with slender chevron arrows, wide spacing, and zero-flicker nodes."""
    d = DIAGRAM[lang]
    z = lang == "zh"
    p: list[str] = []
    p.append(
        '<div class="arch-toolbar">'
        '<div class="arch-legend">'
        f'<span class="arch-leg-item"><i class="arch-dot on"></i>{esc(d["legend_on"])}</span>'
        f'<span class="arch-leg-item"><i class="arch-dot off"></i>{esc(d["legend_off"])}</span>'
        '</div>'
        f'<button type="button" class="arch-motion-btn" data-arch-toggle '
        f'data-label-pause="{esc(d["pause"])}" data-label-play="{esc(d["play"])}">{esc(d["pause"])}</button>'
        '</div>'
    )

    p.append('<div class="dscroll">')
    p.append(
        '<svg class="arch-svg" viewBox="0 0 1120 432" role="img" xmlns="http://www.w3.org/2000/svg" '
        f'aria-label="{esc(d["q"][0])} \u2192 {esc(d["rrf"][0])} \u2192 {esc(d["hits"][0])}">'
    )
    # Sleek open chevron arrowheads (never thick heavy triangles)
    p.append(
        "<defs>"
        '<marker id="chvOn" viewBox="0 0 10 10" refX="7.5" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
        '<path class="an-chv-on" d="M2,1.5 L7.5,5 L2,8.5" fill="none" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        '<marker id="chvOff" viewBox="0 0 10 10" refX="7.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">'
        '<path class="an-chv-off" d="M2,1.5 L7.5,5 L2,8.5" fill="none" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        '<marker id="chvBr" viewBox="0 0 10 10" refX="7.5" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
        '<path class="an-chv-br" d="M2,1.5 L7.5,5 L2,8.5" fill="none" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        "</defs>"
    )

    # Subtle column header labels (clean typographic flow, no heavy boxes)
    col_heads = [
        (16, d["zones"][0]),
        (366, d["zones"][1]),
        (652, d["zones"][2]),
        (962, d["zones"][3]),
    ]
    for cx, clab in col_heads:
        p.append(f'<text class="an-zone-t" x="{cx}" y="22" text-anchor="start">{esc(clab)}</text>')

    # Geometry with generous horizontal & vertical breathing room
    my = 220  # central active spine Y
    fy = (46, 118, 190, 262)  # 4 facet rows (60px tall, 12px gap)
    gy = 352  # 1-hop graph expansion row

    # 1. All 4 parallel recall lanes connect cleanly both in and out (clearly visible + flowing)
    f_ids = ("lex_tri", "lex_seg", "content", "intent")
    for idx, y in enumerate(fy):
        cy = y + 30
        fid = f_ids[idx]
        if idx == 2:
            p.append(f'<path id="ae-in-{fid}" class="an-edge-on" data-arch-edge="{fid}" d="M312,{my} H362" marker-end="url(#chvOn)"/>')
            p.append(f'<path id="ae-out-{fid}" class="an-edge-on" data-arch-edge="{fid}" d="M592,{my} H648" marker-end="url(#chvOn)"/>')
        else:
            p.append(f'<path id="ae-in-{fid}" class="an-edge-par" data-arch-edge="{fid}" d="M312,{my} C340,{my} 336,{cy} 362,{cy}" marker-end="url(#chvOn)"/>')
            p.append(f'<path id="ae-out-{fid}" class="an-edge-par" data-arch-edge="{fid}" d="M592,{cy} C622,{cy} 620,{my} 648,{my}" marker-end="url(#chvOn)"/>')

    # 2. Main spine before & after parallel fan-out
    active_edges = [
        ("ae-1", f"M148,{my} H184"),
        ("ae-4", f"M770,{my} H804"),
        ("ae-5", f"M928,{my} H958"),
    ]
    for eid, dpath in active_edges:
        p.append(f'<path id="{eid}" class="an-edge-on" d="{dpath}" marker-end="url(#chvOn)"/>')

    # 3. 1-hop graph expansion branch (clean rounded lavender curve)
    bpath1 = f"M708,{my + 30} V{gy + 16} Q708,{gy + 30} 722,{gy + 30} H766"
    bpath2 = f"M928,{gy + 30} H958"
    p.append(f'<path id="ae-g1" class="an-edge-br" d="{bpath1}" marker-end="url(#chvBr)"/>')
    p.append(f'<path id="ae-g2" class="an-edge-br" d="{bpath2}" marker-end="url(#chvBr)"/>')

    # 4. Interactive zero-flicker nodes
    p.append(_svg_node("query", 16, my - 30, 132, 60, d["q"][0], d["q"][1], "", "is-key"))
    p.append(_svg_node("understand", 188, my - 30, 124, 60, d["u"][0], d["u"][1], "", "is-active"))

    for idx, y in enumerate(fy):
        title, sub, _ = d["f"][idx]
        if idx == 2:
            p.append(_svg_node(f_ids[idx], 366, y, 226, 60, title, sub, "0.643", "is-primary is-picked"))
        else:
            p.append(_svg_node(f_ids[idx], 366, y, 226, 60, title, sub, "OFF", "is-muted"))

    p.append(_svg_node("rrf", 652, my - 30, 118, 60, d["rrf"][0], d["rrf"][1], "", "is-active"))
    p.append(_svg_node("post", 808, my - 30, 120, 60, d["post"][0], " · ".join(d["post"][1][:2]), "", "is-active"))
    p.append(_svg_node("hits", 962, my - 30, 142, 60, d["hits"][0], d["hits"][1], "TOP-K", "is-key"))

    p.append(_svg_node("graph", 770, gy, 158, 60, d["graph"][0], d["graph"][1], "+2.1pp", "is-branch"))
    p.append(_svg_node("linked", 962, gy, 142, 60, d["linked"][0], d["linked"][1], "1-HOP", "is-branch"))

    # 5. Sleek glowing signal beads gliding smoothly along ALL 4 parallel lanes & main spine
    pulses = [
        ("ae-1", "1.6s", "0s", "an-bead-on"),
        ("ae-in-content", "1.6s", "0.35s", "an-bead-on"),
        ("ae-out-content", "1.6s", "0.7s", "an-bead-on"),
        ("ae-in-lex_tri", "2.1s", "0.2s", "an-bead-par"),
        ("ae-out-lex_tri", "2.1s", "0.95s", "an-bead-par"),
        ("ae-in-lex_seg", "2.0s", "0.45s", "an-bead-par"),
        ("ae-out-lex_seg", "2.0s", "1.15s", "an-bead-par"),
        ("ae-in-intent", "2.1s", "0.65s", "an-bead-par"),
        ("ae-out-intent", "2.1s", "1.35s", "an-bead-par"),
        ("ae-4", "1.6s", "1.05s", "an-bead-on"),
        ("ae-5", "1.6s", "1.35s", "an-bead-on"),
        ("ae-g1", "2.4s", "0.95s", "an-bead-br"),
        ("ae-g2", "1.6s", "1.65s", "an-bead-br"),
    ]
    for href_id, dur, begin, bcls in pulses:
        p.append(
            f'<circle class="{bcls}" r="3.2">'
            f'<animateMotion dur="{dur}" begin="{begin}" repeatCount="indefinite">'
            f'<mpath href="#{href_id}"/></animateMotion></circle>'
        )

    p.append("</svg></div>")

    # Quick interactive stage pills + Semantic Passport Inspector
    quick_ids = (
        [("content", "内容向量"), ("rrf", "RRF 融合"), ("post", "后置阶段"), ("graph", "一跳图扩展"), ("lex_tri", "词面兜底")]
        if z
        else [("content", "Content Vector"), ("rrf", "RRF Fusion"), ("post", "Post-Stages"), ("graph", "1-Hop Graph"), ("lex_tri", "Lexical")]
    )
    pills_html = "".join(
        f'<button type="button" class="arch-stage-pill{" is-on" if idx == 0 else ""}" '
        f'data-arch-pick="{sid}">{esc(slab)}</button>'
        for idx, (sid, slab) in enumerate(quick_ids)
    )
    default_spec = d["specs"]["content"]
    specs_json = html.escape(json.dumps(d["specs"], ensure_ascii=False), quote=True)
    p.append(
        f'<div class="arch-passport" data-arch-specs="{specs_json}">'
        f'<div class="arch-stage-bar">{pills_html}</div>'
        '<div class="arch-pass-head">'
        f'<strong data-arch-title>{esc(default_spec[0])}</strong>'
        f'<span class="arch-pass-status" data-arch-status>{esc(default_spec[1])}</span>'
        f'<span class="arch-pass-hint">{esc(d["hint"])}</span>'
        '</div>'
        f'<p class="arch-pass-desc" data-arch-desc>{esc(default_spec[2])}</p>'
        '</div>'
    )
    return "".join(p)


def _dn(title: str, sub: str, off: str = "", cls: str = "") -> str:
    """One node of the stacked (narrow-screen) diagram."""
    s = f'<div class="dn{(" " + cls) if cls else ""}"><b>{esc(title)}</b>'
    if sub:
        s += f"<i>{esc(sub)}</i>"
    if off:
        s += f"<s>{esc(off)}</s>"
    return s + "</div>"


def diagram_stack(lang: str) -> str:
    """A vertical rewrite of the same pipeline for phone widths.

    Below ~880px the wide SVG would either shrink its labels to ~8px or force
    three screens of sideways scrolling, so narrow screens get this instead.
    Same nodes, same wording, same on/off colouring.
    """
    d = DIAGRAM[lang]
    a_on = '<div class="darr" aria-hidden="true"></div>'
    a_off = '<div class="darr mut" aria-hidden="true"></div>'
    p = ['<div class="dstack">']
    p.append(_dn(d["q"][0], d["q"][1], cls="key"))
    p.append(a_on)
    p.append(_dn(d["u"][0], d["u"][1]))
    p.append(a_on)
    # the four facets are a parallel fan-out, not four more steps in a chain.
    # Stacked in one column with no group boundary the diagram claimed the wrong
    # architecture, so they sit inside a bracketed, labelled group and the
    # arrows enter and leave the group rather than any single facet.
    p.append('<div class="dpar">')
    p.append(f'<p class="dpar-h"><b>{esc(d["parallel"][0])}</b><i>{esc(d["parallel"][1])}</i></p>')
    p.append('<div class="dgrid">')
    for k, (title, sub, off) in enumerate(d["f"]):
        p.append(_dn(title, sub, off, "on" if k == ON else "off"))
    p.append("</div></div>")
    p.append(a_on)
    p.append(_dn(d["rrf"][0], d["rrf"][1], cls="on"))
    p.append(a_on)
    p.append(_dn(d["post"][0], " \u00b7 ".join(d["post"][1])))
    p.append(a_on)
    p.append(_dn(d["hits"][0], d["hits"][1], cls="key"))
    p.append(f'<p class="dbr">{esc(d["branch"])}</p>')
    p.append(_dn(d["graph"][0], d["graph"][1]))
    p.append(a_off)
    p.append(_dn(d["linked"][0], d["linked"][1], cls="key"))
    p.append(
        '<p class="dlegend"><span class="k on"></span>'
        f'{esc(d["legend_on"])}<span class="k off"></span>{esc(d["legend_off"])}</p>'
    )
    p.append("</div>")
    return "".join(p)


# --------------------------------------------------------------------------
# terminal: a static first frame so the block is never empty without JS
# --------------------------------------------------------------------------

DEMO1 = {
    "q": "sqlite-vec latency shard recall",
    "kind": "content",
    "ms": "17.0",
    "target": 2,
    "hits": [
        ("Why chromadb changes the recall story", "0.0776"),
        ("sqlite-vec: notes on embedding", "0.0829"),
        ("hnswlib-5: notes on index", "0.0768"),
        ("qdrant-6: notes on persistence", "0.0767"),
        ("Evaluating pgvector-6 for filter", "0.0777"),
    ],
}


def term_static(t: dict) -> str:
    lab = t["term_labels"]
    d = DEMO1
    out = [
        f'<div><span class="pr">$</span> facetmark search <span class="q">"{esc(d["q"])}"</span></div>',
        f'<div class="dim">// {esc(lab[d["kind"]])}</div>',
        "<div>&nbsp;</div>",
    ]
    for i, (title, score) in enumerate(d["hits"], 1):
        tgt = " tgt" if i == d["target"] else ""
        out.append(
            f'<div class="hit{tgt}"><span class="n">{i}</span>'
            f'<span class="t">{esc(title)}</span><span class="sc">{score}</span></div>'
        )
    out.append("<div>&nbsp;</div>")
    out.append(
        f'<div class="dim">5 {esc(lab["hits"])} \u00b7 {d["ms"]} ms \u00b7 '
        f"{esc(lab['found'])} {d['target']}</div>"
    )
    return "".join(out)


# --------------------------------------------------------------------------
# page shell
# --------------------------------------------------------------------------

THEME_BOOT = (
    "(function(){var t;try{t=localStorage.getItem('fm-theme');}catch(e){}"
    "if(t!=='light'&&t!=='dark')t=matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light';"
    "document.documentElement.setAttribute('data-theme',t);})();"
)


def hero_shots(t: dict) -> tuple[tuple, tuple]:
    i = t["index"]
    light = (i["app_shot"][0].replace("app-search", "app-preview"), *i["app_shot"][1:])
    dark = (i["app_shot_dark"][0].replace("app-search", "app-preview"), i["app_shot_dark"][1])
    return light, dark


def hero_preload(t: dict) -> str:
    """Fetch only the active hero before layout; the hidden twin stays lazy.

    A media-query preload alone cannot honour a manually saved theme. Resolve
    it after THEME_BOOT, before either image is parsed. Without JS the visible
    lazy image still loads normally.
    """
    light, dark = hero_shots(t)
    return (
        "<script>(function(){var p=document.createElement('link');"
        "p.rel='preload';p.as='image';p.setAttribute('fetchpriority','high');"
        "p.href=document.documentElement.getAttribute('data-theme')==='dark'?"
        f"{json.dumps(dark[0])}:{json.dumps(light[0])};"
        "document.head.appendChild(p);})();</script>\n"
    )


# the text nav drops the repo link below 700px; the control cluster shows this
GH_MARK = (
    '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 0C3.58 0 0 3.58 0 8'
    "c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01."
    "37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.0"
    "1 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.6"
    "4-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2"
    ".2.82a5.4 5.4 0 0 1 1.5-.2c.51 0 1.02.07 1.5.2 1.53-1.04 2.2-.82 2.2-.82.44"
    " 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25"
    ".54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A7.99 7.99 0 0 0 16 "
    '8c0-4.42-3.58-8-8-8Z"/></svg>'
)


THEME_ICON = '<svg class="theme-icon" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><g class="icon-sun"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4m0-14.2-1.4 1.4M6.3 17.7l-1.4 1.4"/></g><path class="icon-moon" d="M20.6 13.2A8.8 8.8 0 0 1 10.8 3.4a8.8 8.8 0 1 0 9.8 9.8Z"/></svg>'


def nav_html(t: dict, page: str) -> str:
    z = t["code"] == "zh"
    suffix = ".zh.html" if z else ".html"
    items = [
        ("home", "index" + suffix, page == "index", False),
        ("quickstart", "quickstart" + suffix, page == "quickstart", False),
        ("webui", "webui" + suffix, page == "webui", False),
        ("config", "config" + suffix, page == "config", True),
        ("integrations", "integrations" + suffix, page == "integrations", True),
        ("guide", "guide" + suffix, page == "guide", False),
        ("measured", "measured" + suffix, page == "measured", True),
        ("gh", REPO, False, True),
    ]
    out = [
        '<nav class="top" aria-label="' + ("主导航" if z else "Main navigation") + '">'
        '<div class="nav-dock-island"><span class="nav-thumb" aria-hidden="true"></span><div class="nav-links">'
    ]
    for key, href, on, small in items:
        cls = []
        if on:
            cls.append("on")
        if small:
            cls.append("hide-sm")
        c = f' class="{" ".join(cls)}"' if cls else ""
        rel = ' target="_blank" rel="noopener"' if href.startswith("http") else ""
        current = ' aria-current="page"' if on else ""
        out.append(f'<a href="{href}"{c}{rel}{current}>{esc(t["nav"][key])}</a>')
    out.append("</div></div>")
    out.append('<div class="nav-util-island">')
    out.append(
        '<details class="mobile-nav"><summary>'
        + ("更多" if z else "More")
        + "</summary><div>"
    )
    for key, href, on, small in items:
        if small:
            current = ' aria-current="page"' if on else ""
            rel = ' target="_blank" rel="noopener"' if href.startswith("http") else ""
            out.append(f'<a href="{href}"{rel}{current}>{esc(t["nav"][key])}</a>')
    out.append("</div></details>")
    out.append(
        f'<a class="ctl" data-lang-switch href="{page}{".html" if z else ".zh.html"}" title="{esc(t["other_title"])}" '
        f'hreflang="{t["other_code"]}">{esc(t["other_label"])}</a>'
    )
    out.append(
        f'<a class="ctl gh" href="{REPO}" target="_blank" rel="noopener" '
        f'title="{esc(t["nav"]["gh"])}" aria-label="{esc(t["nav"]["gh"])}">{GH_MARK}</a>'
    )
    aria = "\u5207\u6362\u6df1\u8272\u6a21\u5f0f" if z else "Toggle dark mode"
    out.append(
        '<button class="ctl" type="button" data-theme-toggle '
        f'aria-label="{esc(aria)}">{THEME_ICON}</button>'
    )
    dl_label = "下载桌面版" if z else "Download"
    out.append(
        f'<a class="nav-dl" href="{REPO}/releases" target="_blank" rel="noopener">{esc(dl_label)}</a>'
    )
    out.append("</div></nav>")
    return "".join(out)


def foot_html(t: dict) -> str:
    cols = t["foot"]["cols"]
    z = t["code"] == "zh"
    # Three porcelain-tinted bento cards (01 blue / 02 rose / 03 lav) matching
    # the 4 logical link groups cleanly: Start (01), Interfaces (02), and
    # Evidence + Project paired in Card 03.
    cards = [
        ("01", "blue", [cols[0]]),
        ("02", "rose", [cols[1]]),
        ("03", "lav", cols[2:]),
    ]
    out = ['<footer class="site"><div class="wrap">']
    out.append('<div class="foot-rule" aria-hidden="true"></div>')
    out.append('<div class="foot-bento">')
    for num, tint, group_list in cards:
        out.append(f'<div class="foot-card" data-tint="{tint}">')
        out.append(f'<span class="card-num" aria-hidden="true">{num}</span>')
        if len(group_list) == 1:
            heading, links = group_list[0]
            out.append(f'<div class="foot-card-head"><span class="foot-tag">{esc(heading)}</span></div>')
            out.append('<ul class="foot-list">')
            for label, href in links:
                rel = ' target="_blank" rel="noopener"' if href.startswith("http") else ""
                out.append(f'<li><a href="{href}"{rel}>{esc(label)}</a></li>')
            out.append("</ul>")
        else:
            out.append('<div class="foot-subgrid">')
            for heading, links in group_list:
                out.append(f'<div><div class="foot-card-head"><span class="foot-tag">{esc(heading)}</span></div>')
                out.append('<ul class="foot-list">')
                for label, href in links:
                    rel = ' target="_blank" rel="noopener"' if href.startswith("http") else ""
                    out.append(f'<li><a href="{href}"{rel}>{esc(label)}</a></li>')
                out.append("</ul></div>")
            out.append("</div>")
        out.append("</div>")
    out.append("</div>")
    out.append('<div class="foot-bar"><div class="foot-meta">')
    out.append('<span class="foot-dot" aria-hidden="true"></span>')
    out += [f"<span>{esc(x)}</span>" for x in t["foot"]["bar"]]
    out.append("</div>")
    top_label = "回到顶部 ↑" if z else "Back to top ↑"
    out.append(f'<a class="foot-top" href="#main">{esc(top_label)}</a>')
    out.append("</div></div></footer>")
    return "".join(out)


def shell(t: dict, page: str, body: str) -> str:
    title, desc = t["meta"][page]
    z = t["code"] == "zh"
    stem = {
        "index": "index",
        "quickstart": "quickstart",
        "webui": "webui",
        "config": "config",
        "integrations": "integrations",
        "guide": "guide",
        "measured": "measured",
    }[page]
    canon_en = f"{stem}.html"
    canon_zh = f"{stem}.zh.html"
    canon = canon_zh if z else canon_en
    # the English index is served at the directory root
    url = f"{SITE_BASE}/" if page == "index" and not z else f"{SITE_BASE}/{canon}"
    card = f"{SITE_BASE}/assets/og-{t['code']}.png"
    esc_title = html.escape(title, quote=True)
    esc_desc = html.escape(desc, quote=True)
    # Substituted here rather than on the way to disk: `shell` is what the
    # render-is-current test calls, and a token filled in only at write time
    # would make every committed page differ from a fresh render of it.
    return fill_derived(
        "<!doctype html>\n"
        f'<html lang="{t["html_lang"]}" data-palette="G">\n<head>\n'
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{esc(title)}</title>\n"
        f'<meta name="description" content="{html.escape(desc, quote=True)}">\n'
        f'<meta name="color-scheme" content="light dark">\n'
        f'<meta property="og:title" content="{esc_title}">\n'
        f'<meta property="og:description" content="{esc_desc}">\n'
        '<meta property="og:type" content="website">\n'
        '<meta property="og:site_name" content="facetmark">\n'
        f'<meta property="og:url" content="{url}">\n'
        f'<meta property="og:image" content="{card}">\n'
        '<meta property="og:image:width" content="1200">\n'
        '<meta property="og:image:height" content="630">\n'
        f'<meta property="og:image:alt" content="{esc_title}">\n'
        f'<meta property="og:locale" content="{"zh_CN" if z else "en_US"}">\n'
        '<meta property="og:locale:alternate" '
        f'content="{"en_US" if z else "zh_CN"}">\n'
        '<meta name="twitter:card" content="summary_large_image">\n'
        f'<meta name="twitter:title" content="{esc_title}">\n'
        f'<meta name="twitter:description" content="{esc_desc}">\n'
        f'<meta name="twitter:image" content="{card}">\n'
        f'<link rel="canonical" href="{url}">\n'
        f'<link rel="alternate" hreflang="en" href="{canon_en}">\n'
        f'<link rel="alternate" hreflang="zh-CN" href="{canon_zh}">\n'
        f'<link rel="alternate" hreflang="x-default" href="{canon_en}">\n'
        # The project owner's own mark, taken verbatim from
        # computer-repair-skill/docs/assets/img/favicon.svg. An earlier version
        # redrew the same grammar as four equal bars; the owner's reading of
        # that was that the icon had not been changed, so it is now the file
        # itself with only the title and aria-label renamed.
        '<link rel="icon" type="image/svg+xml" href="assets/favicon.svg">\n'
        '<link rel="mask-icon" href="assets/favicon.svg" color="#71519b">\n'
        # No font request. The stacks in style.css are system faces, which is
        # what the reference site ships and what keeps the page correct with
        # no network. See `TestTheFontPolicy` in tests/test_web.py.
        '<link rel="stylesheet" href="palettes.css">\n'
        '<link rel="stylesheet" href="style.css">\n'
        # `.reveal` starts at `opacity: 0` and a scroll observer puts it back.
        # There was a fallback for a browser without IntersectionObserver and
        # none at all for a browser that never runs the script, so with
        # scripting off these pages served a header, a footer, and thirteen
        # thousand characters of nothing. The bars had the same shape: their
        # fill is `width: 0` until the observer arrives.
        "<noscript><style>.reveal{opacity:1;transform:none}"
        ".bar-fill{width:var(--w);transition:none}</style></noscript>\n"
        f"<script>{THEME_BOOT}</script>\n"
        f"{hero_preload(t) if page == 'index' else ''}"
        "</head>\n<body>\n"
        f'<a class="skip" href="#main">{esc(t["skip"])}</a>\n'
        '<div class="progress" aria-hidden="true"></div>\n'
        '<header class="site"><div class="site-inner">'
        f'<a class="logo" aria-label="facetmark {"首页" if z else "home"}" href="index{".zh" if z else ""}.html">'
        '<img class="mark" src="assets/favicon.svg" alt="" width="20" height="20">'
        '<span class="word">facetmark</span></a>'
        f"{nav_html(t, page)}</div></header>\n"
        f"{body}\n"
        f"{foot_html(t)}\n"
        '<script src="site.js" defer></script>\n'
        "</body>\n</html>\n"
    )


# --------------------------------------------------------------------------
# index page
# --------------------------------------------------------------------------


# one marker for all five boundaries: they are the same kind of promise
PMK = (
    '<svg class="pmk" viewBox="0 0 24 24" aria-hidden="true">'
    '<path d="M12 2.6 20.2 6v6.1c0 4-3.3 7.6-8.2 9.3-4.9-1.7-8.2-5.3-8.2-9.3V6Z"/>'
    '<path d="m8.4 12.1 2.6 2.6 4.6-5"/></svg>'
)


def _shot(item: tuple, dark: tuple | None = None) -> str:
    """One framed screenshot.  With ``dark``, the frame swaps image by theme."""
    src, alt, cap = item
    # the theme-swap class goes on only when there is something to swap to,
    # otherwise a frame with no dark twin vanishes in dark mode
    cls = ' class="only-light"' if dark else ""
    body = (
        f'<a{cls} href="{src}" target="_blank" rel="noopener">'
        f'<img src="{src}" alt="{html.escape(alt, quote=True)}" loading="lazy"></a>'
    )
    if dark:
        dsrc, dalt = dark
        body += (
            f'<a class="only-dark" href="{dsrc}" target="_blank" rel="noopener">'
            f'<img src="{dsrc}" alt="{html.escape(dalt, quote=True)}" loading="lazy"></a>'
        )
    return (
        f'<figure class="shot" style="margin:0">{body}'
        f'<figcaption class="cap">{cap}</figcaption></figure>'
    )


def hero_workbench(z: bool) -> str:
    """Live interactive Facetmark workbench collage for the dealt collage hero."""
    modes = (
        [
            ("semantic", "语义描述", "让应用在断网时也能搜索", [
                ("sqlite-vec: 本地向量索引笔记", "alexgarcia.xyz · 内容面", "0.94", "正文提及在单文件 SQLite 中嵌入 1536 维向量，无需独立服务即可完成离线语义检索。"),
                ("Local-first software: You own your data", "inkandswitch.com · 内容面", "0.89", "系统论述本地优先软件架构：离线可读可搜，云端仅作可选同步介质。"),
                ("FTS5 Trigram 中文无分词检索实战", "sqlite.org · 词面", "0.81", "通过字符三元组索引解决中英文混排与报错堆栈的精确子串定位。"),
            ]),
            ("keyword", "关键词", "domain:github.com sqlite-vec", [
                ("asg017/sqlite-vec · Vector search SQLite", "github.com · 词面", "0.98", "零依赖 C 扩展，在单个 SQLite 文件内执行余弦相似度与 KNN 查询。"),
                ("88lin/facetmark · 本地优先书签检索", "github.com · 词面", "0.95", "支持浏览器只读导入、多面检索、AI 摘要阅读与 13 工具 MCP 服务。"),
                ("simonw/llm · CLI utility for LLMs", "github.com · 词面", "0.79", "将嵌入向量与对话记录全部写入本地 SQLite，方便回溯与二次过滤。"),
            ]),
            ("session", "保存批次", "上个月收藏的数据库文章", [
                ("Evaluating pgvector HNSW vs IVFFlat", "jkatz05.com · 会话批次", "同批次", "与 sqlite-vec 笔记在同一晚 22:14 连续收藏，属于向量数据库选型调研。"),
                ("SQLite WAL 模式并发读写的边界条件", "sqlite.org · 会话批次", "同批次", "同一次浏览会话保存，解释桌面端读写并发与锁等待处理。"),
                ("Hybrid Search RRF 融合消融实验记录", "facetmark · 关联图", "一跳扩展", "通过语义边与会话边一跳扩展发现，单独分组展示不污染主排名。"),
            ]),
        ]
        if z
        else [
            ("semantic", "By idea", "search that works without a connection", [
                ("sqlite-vec: local vector search notes", "alexgarcia.xyz · content", "0.94", "Embeds 1536-dim vectors right inside a single SQLite file for offline semantic recall."),
                ("Local-first software: You own your data", "inkandswitch.com · content", "0.89", "Explains local-first architecture where your data stays searchable on your own machine."),
                ("SQLite FTS5 Trigram substring matching", "sqlite.org · lexical", "0.81", "Character trigrams for exact identifiers, stack traces, and CJK substrings."),
            ]),
            ("keyword", "By words", "domain:github.com sqlite-vec", [
                ("asg017/sqlite-vec · Vector search SQLite", "github.com · lexical", "0.98", "Zero-dependency C extension for fast cosine similarity inside SQLite."),
                ("88lin/facetmark · Local-first bookmark search", "github.com · lexical", "0.95", "Read-only browser import, faceted recall, AI reading summaries, and 13-tool MCP hub."),
                ("simonw/llm · CLI utility for LLMs", "github.com · lexical", "0.79", "Stores embeddings and logs in local SQLite for inspectable personal workflows."),
            ]),
            ("session", "By session", "database articles saved last month", [
                ("Evaluating pgvector HNSW vs IVFFlat", "jkatz05.com · session", "batch", "Saved in the same 22:14 research session alongside your sqlite-vec notes."),
                ("SQLite WAL concurrency boundaries", "sqlite.org · session", "batch", "Saved in the same sitting; covers local desktop read/write concurrency."),
                ("Hybrid RRF fusion ablation notes", "facetmark · 1-hop graph", "linked", "Surfaced via 1-hop session & semantic edges in a separate group."),
            ]),
        ]
    )
    tabs_html = "".join(
        f'<button type="button" class="wb-tab{" is-on" if idx == 0 else ""}" '
        f'data-wb-tab="{mid}" aria-pressed="{"true" if idx == 0 else "false"}">{esc(label)}</button>'
        for idx, (mid, label, _, _) in enumerate(modes)
    )
    panels_html = []
    for idx, (mid, _label, query, rows) in enumerate(modes):
        hidden = "" if idx == 0 else " hidden"
        row_items = []
        for ridx, (rtitle, rmeta, rscore, rsum) in enumerate(rows):
            sel = " is-selected" if ridx == 0 else ""
            row_items.append(
                f'<button type="button" class="wb-row{sel}" data-wb-row '
                f'data-wb-title="{html.escape(rtitle, quote=True)}" '
                f'data-wb-meta="{html.escape(rmeta, quote=True)}" '
                f'data-wb-summary="{html.escape(rsum, quote=True)}">'
                f'<span class="wb-row-main"><b>{esc(rtitle)}</b><small>{esc(rmeta)}</small></span>'
                f'<span class="wb-score">{esc(rscore)}</span></button>'
            )
        panels_html.append(
            f'<div class="wb-panel" data-wb-panel="{mid}"{hidden}>'
            f'<div class="wb-query"><span class="wb-q-mark" aria-hidden="true">/</span>'
            f'<span class="wb-q-text">{esc(query)}</span></div>'
            f'<div class="wb-rows">{"".join(row_items)}</div></div>'
        )
    first_row = modes[0][3][0]
    card_tag = "AI 摘要 · 原文线索" if z else "AI Summary · Source"
    return (
        '<div class="hero-art" data-wb-root>'
        '<div class="wb-win">'
        '<div class="wb-bar">'
        '<span class="wb-brand">facetmark</span>'
        f'<div class="wb-tabs" role="tablist">{tabs_html}</div>'
        '</div>'
        f'<div class="wb-body">{"".join(panels_html)}</div>'
        '</div>'
        '<div class="wb-float">'
        f'<div class="wb-float-head"><span class="wb-float-tag">{esc(card_tag)}</span>'
        f'<span class="wb-float-meta" data-wb-out-meta>{esc(first_row[1])}</span></div>'
        f'<h3 class="wb-float-title" data-wb-out-title>{esc(first_row[0])}</h3>'
        f'<p class="wb-float-sum" data-wb-out-summary>{esc(first_row[3])}</p>'
        '</div></div>'
    )


def page_index(t: dict) -> str:
    i = t["index"]
    lab = t["term_labels"]
    z = t["code"] == "zh"
    suffix = ".zh.html" if z else ".html"
    o: list[str] = ['<main id="main">']

    # ---- 00 hero: dealt `collage` split (left copy + right live workbench) -
    o.append('<section class="hero hero--collage"><div class="hero-inner">')
    o.append('<div class="hero-copy">')
    o.append(f"<h1>{i['h1']}</h1>")
    o.append(f'<p class="lede">{i["lede"]}</p>')
    o.append('<div class="cta">')
    for idx, (label, href, primary) in enumerate(i["cta"]):
        rel = ' target="_blank" rel="noopener"' if href.startswith("http") else ""
        if idx == 0 and primary:
            bcls = "btn primary"
        elif idx == 1:
            bcls = "btn secondary"
        else:
            bcls = "btn ghost"
        o.append(f'<a class="{bcls}" href="{href}"{rel}>{esc(label)}</a>')
    o.append('</div><p class="hero-proof">')
    o.append(" · ".join(f"{esc(k)} <b>{esc(v)}</b>" for k, v in i["chips"]))
    o.append("</p></div>")
    o.append(hero_workbench(z))
    o.append("</div></section>")

    # ---- 01 desktop workbench preview (real light/dark screenshot stage) ---
    preview = i.get("desktop_preview")
    if preview:
        title, body, download, note = preview
        o.append('<section class="band spotlight" id="desktop-preview"><div class="wrap">')
        o.append('<div class="spot-head reveal">')
        o.append(f"<h2>{title}</h2>")
        o.append(f'<p class="lede read">{body}</p>')
        o.append(f'<div class="spot-act">{download}</div>')
        o.append("</div>")
        o.append('<div class="stage-frame reveal">')
        o.append(_shot(*hero_shots(t)))
        o.append("</div>")
        o.append(f'<p class="tiny reveal">{note}</p>')
        o.append("</div></section>")

    terminal = (
        '<div class="win dark term"><div class="win-bar">'
        '<span class="win-left">'
        '<span class="win-dots" aria-hidden="true"><i></i><i></i><i></i></span>'
        f'<span class="win-name">{esc(i["term_title"])}</span>'
        "</span>"
        '<span class="pad"></span></div>'
        f'<div class="term-body" id="term-body"'
        f' data-t-hits="{html.escape(lab["hits"], quote=True)}"'
        f' data-t-found="{html.escape(lab["found"], quote=True)}"'
        f' data-t-missed="{html.escape(lab["missed"], quote=True)}"'
        f' data-t-content="{html.escape(lab["content"], quote=True)}"'
        f' data-t-vague="{html.escape(lab["vague"], quote=True)}"'
        f' data-t-episodic="{html.escape(lab["episodic"], quote=True)}">'
        f"{term_static(t)}</div>"
        f'<div class="win-note">{i["term_note"]}</div></div>'
    )

    # ---- 02 three recall paths: luminous porcelain 01/02/03 bento ----------
    o.append('<section class="band alt bento-band" id="queries"><div class="wrap">')
    o.append('<div class="sec-head">')
    o.append(f'<h2 class="reveal">{i["prob_h2"]}</h2>')
    o.append(f'<p class="lede read reveal">{i["prob_lede"]}</p>')
    o.append("</div>")
    tints = ("blue", "rose", "lav")
    o.append('<div class="grid g3 bento-3 reveal">')
    for idx, (eyebrow, title, body, example, _value, _metric, _cls) in enumerate(i["prob_cards"]):
        num = f"0{idx + 1}"
        tint = tints[idx % len(tints)]
        o.append(
            f'<article class="card tint-bento" data-tint="{tint}">'
            f'<span class="card-num" aria-hidden="true">{num}</span>'
            f'<span class="bento-tag">{esc(eyebrow)}</span>'
            f"<h3>{title}</h3><p>{body}</p>"
            f'<p class="ex">{example}</p>'
            "</article>"
        )
    o.append("</div>")
    o.append(f'<p class="tiny reveal">{i["prob_note"]}</p>')
    o.append("</div></section>")

    # ---- 03 quick start: 5:7 timeline + terminal workbench -----------------
    o.append('<section class="band start-band" id="start"><div class="wrap">')
    o.append('<div class="start-grid reveal">')
    o.append('<div class="start-left">')
    o.append(f"<h2>{i['qs_h2']}</h2>")
    o.append(f'<p class="lede">{i["qs_lede"]}</p>')
    o.append('<ol class="steps">' + "".join(f"<li>{s}</li>" for s in i["qs_steps"]) + "</ol>")
    o.append("</div>")
    o.append('<div class="start-right">')
    o.append(r_cb("shell", i["qs_code"]))
    o.append(f'<div class="callout"><p>{i["qs_offline"]}</p></div>')
    o.append(
        '<details class="demo-details"><summary>'
        + ("查看离线演示输出" if z else "See the offline demo output")
        + "</summary>"
        + terminal
        + "</details>"
    )
    o.append("</div></div></div></section>")

    # ---- 04 the four facets: split header + comparison ledger --------------
    o.append('<section class="band alt spec-band" id="facets"><div class="wrap">')
    o.append('<div class="sec-head split reveal">')
    o.append(f'<div><h2>{i["fac_h2"]}</h2><p class="lede read">{i["fac_lede"]}</p></div>')
    o.append(f'<div class="sec-head-aside"><p class="tiny">{i["fac_note"]}</p></div>')
    o.append("</div>")
    o.append('<div class="reveal">')
    o.append(r_table(i["fac_head"], [list(r) for r in i["fac_rows"]]))
    o.append("</div></div></section>")

    # ---- 05 pipeline: modern 4-column interactive glass-card flow ----------
    o.append('<section class="band feature blueprint" id="pipeline"><div class="wrap hcenter">')
    o.append(f'<h2 class="reveal">{i["pipe_h2"]}</h2>')
    o.append(f'<p class="lede read reveal">{i["pipe_lede"]}</p>')
    o.append('<div class="diagram arch-diagram reveal" data-arch-root>')
    o.append(diagram(t["code"]))
    o.append(diagram_stack(t["code"]))
    o.append("</div>")
    o.append('<div class="pipe-notes reveal">')
    for idx, (title, body) in enumerate(i["pipe_after"]):
        o.append(
            f'<div class="pipe-note"><span class="pipe-idx">0{idx + 1}</span>'
            f"<h3>{esc(title)}</h3><p>{body}</p></div>"
        )
    o.append("</div></div></section>")

    # ---- 06 local page: 1:2 sticky intro + 2x2 hairline matrix -------------
    o.append('<section class="band app-band" id="app"><div class="wrap">')
    o.append('<div class="sticky-split reveal">')
    o.append('<div class="sticky-intro">')
    o.append(f"<h2>{i['app_h2']}</h2>")
    o.append(f'<p class="lede">{i["app_lede"]}</p>')
    o.append(f'<p class="intro-cta"><a class="btn primary" href="quickstart{suffix}">{esc(i["app_cta"])}</a></p>')
    o.append("</div>")
    o.append('<div class="feature-matrix">')
    for idx, (title, body) in enumerate(i["app_points"]):
        o.append(
            f'<article class="matrix-cell"><span class="matrix-idx">0{idx + 1}</span>'
            f"<h3>{esc(title)}</h3><p>{body}</p></article>"
        )
    o.append("</div></div></div></section>")

    # ---- 07 browser extension: framed light/dark showcase + marker key -----
    o.append('<section class="band alt ext-band" id="extension"><div class="wrap">')
    o.append(f'<h2 class="reveal">{i["shot_h2"]}</h2>')
    o.append(f'<p class="lede read reveal">{i["shot_lede"]}</p>')
    o.append('<div class="grid gext reveal">')
    o.append(_shot(i["shots"][0], i["shot_dark"]))
    o.append('<div class="ecol">')
    o.append(_shot(i["shots"][1], i["shot_dark_opts"]))
    o.append("</div></div>")
    legend_title, legend_items = i["shot_legend"]
    o.append(f'<div class="mlegend wide reveal"><h3>{esc(legend_title)}</h3><ul class="mlist">')
    for kind, label, desc in legend_items:
        mk = {
            "chip": f'<span class="chip mk">{esc(label)}</span>',
            "cold": f'<span class="badge warn mk">{esc(label)}</span>',
            "group": f'<span class="gmk mk">{esc(label)}</span>',
        }[kind]
        o.append(f"<li>{mk}<span>{desc}</span></li>")
    o.append("</ul></div>")
    o.append(f'<p class="tiny reveal">{i["shot_note"]}</p>')
    o.append("</div></section>")

    # ---- 08 measured: unified KPI ledger strip + chart/narrative split -----
    o.append('<section class="band evidence-band" id="measured"><div class="wrap">')
    o.append(f'<h2 class="reveal">{i["meas_h2"]}</h2>')
    o.append(f'<p class="lede read reveal">{i["meas_lede"]}</p>')
    o.append('<div class="kpi-ledger reveal">')
    for v, k, cls in i["meas_stats"]:
        o.append(
            '<div class="stat">'
            f'<div class="v{" " + cls if cls else ""}">{esc(v)}</div>'
            f'<div class="k">{esc(k)}</div></div>'
        )
    o.append("</div>")
    o.append('<div class="grid g2 evidence-split"><div>')
    o.append(f"<h3>{esc(i['meas_bars_title'])}</h3>")
    o.append('<div class="bars">')
    for label, val, pct, win in i["meas_bars"]:
        o.append(
            f'<div class="bar-row"><div class="lb">{label}</div>'
            f'<div class="bar-track"><div class="bar-fill{" win" if win else ""}" '
            f'style="--w:{pct}%"></div></div>'
            f'<div class="vv">{esc(val)}</div></div>'
        )
    o.append("</div></div><div class=\"reveal\">")
    o.append(i["meas_body"])
    o.append(f'<p><a class="btn secondary" href="measured{suffix}">{esc(i["meas_cta"])}</a></p>')
    o.append("</div></div></div></section>")

    # ---- 09 interfaces: 3x2 numbered architectural index -------------------
    o.append('<section class="band alt index-band" id="interfaces"><div class="wrap">')
    o.append(f'<h2 class="reveal">{i["if_h2"]}</h2>')
    o.append('<div class="grid g6 reveal">')
    for idx, (_slug, title, body, href, cta) in enumerate(i["if_cards"]):
        rel = ' target="_blank" rel="noopener"' if href.startswith("http") else ""
        o.append(
            f'<article class="card if-card"><span class="if-idx">0{idx + 1}</span>'
            f"<h3>{esc(title)}</h3><p>{body}</p>"
            f'<p class="if-link"><a href="{href}"{rel}>{esc(cta)} \u2192</a></p></article>'
        )
    o.append("</div></div></section>")

    # ---- 10 faq: 2-column open editorial ledger ----------------------------
    o.append('<section class="band qa-band" id="faq"><div class="wrap">')
    o.append(f'<h2 class="reveal">{i["faq_h2"]}</h2>')
    o.append('<div class="qa reveal">')
    for q, a in i["faq"]:
        o.append(f'<div class="qa-i"><h3>{esc(q)}</h3><div class="a">{a}</div></div>')
    o.append("</div></div></section>")

    # ---- 11 boundaries: 5-item local-first guarantees ----------------------
    o.append('<section class="band alt promise-band" id="promises"><div class="wrap">')
    o.append(f'<h2 class="reveal">{i["bnd_h2"]}</h2>')
    o.append('<ul class="grid g5 plist reveal">')
    for title, body in i["bnd"]:
        o.append(f"<li>{PMK}<div><h3>{esc(title)}</h3><p>{body}</p></div></li>")
    o.append("</ul></div></section>")

    # ---- 12 closing banner: contained luminous porcelain card --------------
    o.append('<section class="band closing-band"><div class="wrap">')
    o.append('<div class="closing-card reveal">')
    o.append(f"<h2>{i['end_h2']}</h2>")
    o.append(f'<p class="lede">{i["end_p"]}</p>')
    o.append('<div class="cta">')
    for idx, (label, href, primary) in enumerate(i["end_cta"]):
        rel = ' target="_blank" rel="noopener"' if href.startswith("http") else ""
        bcls = "btn primary" if primary else "btn secondary"
        o.append(f'<a class="{bcls}" href="{href}"{rel}>{esc(label)}</a>')
    o.append("</div></div></div></section>")

    o.append("</main>")
    return re.sub(r'<p class="seclabel">.*?</p>', "", "".join(o))


# --------------------------------------------------------------------------
# guide / measured
# --------------------------------------------------------------------------


#: For a reference section, the task page covering the same ground.
#:
#: The guide is the reference layer -- what a thing is, in full -- and these
#: are the task layer: what to do, in order, with pictures. The task pages link
#: into the guide 48 times between them; the guide linked back exactly once, so
#: 47 of those were a door into a room with no way out. A reader who arrives at
#: `guide.html#webui` from a search engine had nothing to tell them a tour of
#: the same screens exists.
#:
#: Keyed by the guide's own anchors. `test_landing_facts` asserts both ends
#: still exist, so renaming a section fails a test instead of quietly dropping
#: the way back.
GUIDE_COMPANIONS = {
    "install": "quickstart",
    "import": "quickstart",
    "models": "config",
    "index": "quickstart",
    "webui": "webui",
    "extension": "integrations",
    "mcp": "integrations",
    "karakeep": "integrations",
    "commands": "integrations",
    "env": "config",
    "trouble": "quickstart",
}


def page_doc(t: dict, key: str) -> str:
    d = t[key]
    z = t["code"] == "zh"
    suffix = ".zh" if z else ""
    order = ["quickstart", "webui", "config", "integrations", "guide", "measured"]
    at = order.index(key)
    chap_num = f"0{at + 1}"
    doc_tabs = (
        [
            ("quickstart", "01 快速上手"),
            ("webui", "02 界面总览"),
            ("config", "03 模型配置"),
            ("integrations", "04 扩展集成"),
            ("guide", "05 命令参考"),
            ("measured", "06 实测记录"),
        ]
        if z
        else [
            ("quickstart", "01 Quickstart"),
            ("webui", "02 Web UI"),
            ("config", "03 Config"),
            ("integrations", "04 Integrations"),
            ("guide", "05 Reference"),
            ("measured", "06 Measured"),
        ]
    )

    o = ['<main id="main">']
    o.append('<div class="pagehead"><div class="wrap doc-shell-wrap">')
    # Top horizontal chapter pill switcher (replaces cramped left sidebar)
    o.append('<nav class="doc-ribbon" aria-label="' + ("文档切换" if z else "Switch documentation") + '">')
    for slug, label in doc_tabs:
        active = slug == key
        cls = ' class="on" aria-current="page"' if active else ""
        o.append(f'<a href="{slug}{suffix}.html"{cls}>{esc(label)}</a>')
    o.append("</nav>")
    o.append(
        f'<div class="pagehead-top"><p class="breadcrumb">'
        f'<a href="index{suffix}.html">facetmark</a>'
        f'<span class="bc-sep" aria-hidden="true">/</span>'
        f'<span>{esc(t["nav"][key])}</span></p>'
        f'<span class="doc-chap">DOC {chap_num} · {len(d["sections"])} {"节" if z else "sections"}</span></div>'
    )
    o.append(f'<h1>{esc(d["h1"])}</h1><p class="lede">{d["lede"]}</p>')
    o.append("</div></div>")

    # Spacious centered editorial canvas + always-visible lightweight right-edge TOC rail
    o.append('<div class="wrap doc-shell-wrap"><div class="doc doc-editorial">')
    o.append("<article>")
    for idx, (sid, title, blocks) in enumerate(d["sections"], 1):
        companion = GUIDE_COMPANIONS.get(sid) if key == "guide" else None
        back = ""
        if companion:
            back = (
                f'<p class="seealso">{esc(t["copy"]["seealso"])}: '
                f'<a href="{companion}{suffix}.html">{esc(t[companion]["h1"])}</a></p>'
            )
        o.append(
            f'<section id="{sid}"><h2><span class="n">{idx:02d}</span><span>{esc(title)}</span>'
            f'<a class="anchor-link" href="#{sid}" aria-label="{esc(title)}">#</a></h2>{r_blocks(blocks)}{back}</section>'
        )
    o.append(
        '<nav class="doc-next" aria-label="'
        + ("文档导航" if z else "Documentation navigation")
        + '">'
    )
    for offset, label, dcls in [
        (-1, "← 上一篇" if z else "← Previous", "prev"),
        (1, "下一篇 →" if z else "Next →", "next"),
    ]:
        if 0 <= at + offset < len(order):
            dest = order[at + offset]
            o.append(
                f'<a class="doc-next-card {dcls}" href="{dest}{suffix}.html">'
                f'<span>{label}</span><strong>{esc(t[dest]["h1"])}</strong></a>'
            )
    o.append("</nav>")
    o.append("</article>")

    # Always-visible sticky right-edge TOC rail (never crowds left side)
    o.append(
        f'<aside class="toc toc-rail"><details open>'
        f'<summary><span>{esc(d["toc_title"])}</span>'
        f'<span class="toc-count">{len(d["sections"])}</span></summary><ol>'
    )
    for idx, (sid, title, _) in enumerate(d["sections"], 1):
        o.append(f'<li><a href="#{sid}"><span class="toc-n">{idx:02d}</span><span>{esc(title)}</span></a></li>')
    o.append("</ol></details></aside>")
    o.append("</div></div></main>")
    return "".join(o)


# --------------------------------------------------------------------------

COPY = EN["copy"]  # rebound per language in build()


def build() -> None:
    global COPY
    written = []
    for t in (EN, ZH):
        COPY = t["copy"]
        z = t["code"] == "zh"
        pages = {
            f"index{'.zh' if z else ''}.html": shell(t, "index", page_index(t)),
            f"quickstart{'.zh' if z else ''}.html": shell(
                t, "quickstart", page_doc(t, "quickstart")
            ),
            f"webui{'.zh' if z else ''}.html": shell(t, "webui", page_doc(t, "webui")),
            f"config{'.zh' if z else ''}.html": shell(t, "config", page_doc(t, "config")),
            f"integrations{'.zh' if z else ''}.html": shell(
                t, "integrations", page_doc(t, "integrations")
            ),
            f"guide{'.zh' if z else ''}.html": shell(t, "guide", page_doc(t, "guide")),
            f"measured{'.zh' if z else ''}.html": shell(t, "measured", page_doc(t, "measured")),
        }
        for name, doc in pages.items():
            path = os.path.join(HERE, name)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(doc)
            written.append((name, len(doc)))

    for name, size in written:
        print(f"  {name:<20} {size / 1024:7.1f} KB")


if __name__ == "__main__":
    build()
