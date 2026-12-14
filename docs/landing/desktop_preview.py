"""Preview copy shared by both generated language editions."""


def extend(content):
    zh = content['code'] == 'zh'
    title = '下载 Windows 桌面版' if zh else 'Download Windows desktop'
    body = ('提供 Tauri 2 桌面应用与共享 React 19 工作台（浅色光感瓷釉 & 深色黑曜玻璃双主题），内置全局命令中心（Ctrl+Shift+P）、可折叠目录栏（Ctrl+B）、交互式 SVG 记忆关系星图与 13 工具 MCP 协作中心。无需 Key 也能使用关键词检索，原始浏览器书签只读。' if zh else
            'Ships a Tauri 2 desktop app and shared React 19 workbench (Porcelain Light & Obsidian Dark), with Command Palette (Ctrl+Shift+P), collapsible sidebar (Ctrl+B), interactive SVG Relation Graph, and a 13-tool MCP hub. Keyword search works without keys; browser bookmarks stay read-only.')
    download = '<a href="https://github.com/88lin/facetmark/releases">' + ('前往 GitHub Releases 下载正式安装包' if zh else 'Download latest release from GitHub Releases') + '</a>'
    note = ('提供 Windows x64 安装包、浏览器扩展 ZIP、Python wheel 与 SHA-256 校验文件。动态网页优先复用系统 Edge/Chrome（已瘦身约 124 MB）。安装包未签名，可能触发 SmartScreen 提示。' if zh else
            'Includes Windows x64 installer, extension ZIP, Python wheel, and SHA-256 checksums. Dynamic page reading falls back to system Edge/Chrome (~124 MB leaner). Unsigned installer may show SmartScreen.')
    blocks = [('p', body), ('p', download), ('callout', '', title, '<p>' + note + '</p>')]
    content['quickstart']['sections'].insert(0, ('desktop-preview', title, blocks))
    content['webui']['sections'].insert(0, ('desktop-preview', title, blocks))
    content['index']['cta'].insert(0, (title, 'https://github.com/88lin/facetmark/releases', True))
    content['index']['desktop_preview'] = (title, body, download, note)
    def say(chinese, english):
        return chinese if zh else english

    light = f"assets/workbench-{content['code']}-light.png"
    dark = f"assets/workbench-{content['code']}-dark.png"
    alt = say('Facetmark 收藏阅读界面：辅助索引与正文并排，使用合成书签。', 'React workbench with results beside reading preview. Synthetic bookmarks.')
    caption = say('保留检索上下文，继续阅读 · 合成演示书库', 'Keep your search context while reading · Synthetic demo library')
    content['index']['app_shot'] = (light, alt, caption)
    content['index']['app_shot_dark'] = (dark, alt)
    replacements = {
        'firstrun': [('steps', [
            say('导入 HTML 或 JSON 副本，也可主动查找并选择本机 Chromium 来源。', 'Import an HTML or JSON copy, or explicitly discover and select a local Chromium source.'),
            say('分别填写聊天和向量服务，独立测试，检查实测维度，再保存与应用。免 Key 仅允许显式本机服务。', 'Configure chat and embeddings independently, test both, check measured dimensions, then save and apply. Keyless access is limited to explicitly configured loopback services.'),
            say('确认数据发送范围后开始索引；可以跳过 AI，直接用关键词检索。任务显示阶段和真实失败，可取消或重试。', 'Confirm what is sent before indexing. You can skip AI and search by keyword. Tasks show stages and actual failures, with cancellation and retry.'),
        ])],
        'tabs': [('table', [say('入口', 'View'), say('用途', 'Purpose')], [
            [say('全部书签与阅读', 'Library & Reader'), say('真实分页，目录树／标签筛选，支持 J / K 无缝连续切换预览与 Ctrl+B 一键收放目录栏；阅读器内置交互式 SVG 记忆关系星图与纯本机笔记。', 'Paginated browsing with folder/tag filters, seamless J/K preview stepping, Ctrl+B collapsible sidebar, interactive SVG relation graph, and local notes.')],
            [say('浏览批次与时间线', 'Saving Sessions'), say('按保存时间自动聚类情景记忆批次与活动时间线，无需配置 AI 即可按时段找回当时顺手存的那一批书签。', 'Chronological saving episodes and activity timeline — revisit co-saved pages without requiring AI.')],
            [say('AI 多轮对话', 'AI Chat'), say('针对全库、单页或 1–12 个选中书签发起带编号引用的深度问答，支持切换独立命名模型连接、中止与重新生成。', 'Multi-turn cited Q&A over the whole library, one page, or 1–12 selected pages with independent named model profiles.')],
            [say('MCP 13 工具中心', '13-Tool MCP Hub'), say('一键开启本机鉴权 HTTP MCP、复制 Claude / Cursor / Codex 配置，提供检索、问答、会话与 4 个 Agent 批量整理工具（永不静默删除）。', 'Enable local HTTP MCP, copy client snippets, and expose 13 search, session, graph, and safe batch-curation tools.')],
            [say('任务、健康与设置', 'Tasks, Health & Settings'), say('断点续接批量抓取与摘要、双层链接健康墓地、双栈 Fake-IP 代理兼容、共享文件夹同步、扩展配对与免 Key 本地 Agent 配置。', 'Resumable batch jobs, two-layer link health graveyard, dual-stack Fake-IP proxy, shared-folder sync, extension pairing, and local CLI agents.')],
        ])],
        'read': [('shot', light, alt, caption, dark, alt), ('p', say('从收藏索引中打开文章，搜索条件和列表位置会保留。桌面可展开专注阅读；窄窗口以全屏阅读打开，点击“返回收藏”继续查找。展开“收藏信息与检索线索”查看来源信息；排名不是事实核查。', 'Open an article from the collection while keeping your query and list position. Expand focused reading on desktop; narrow windows use full-screen reading with a “Back to collection” action. Expand “Saved details &amp; search context” for source information; ranking is not fact checking.'))],
        'keys': [('table', [say('操作', 'Action'), say('结果', 'Result')], [
            ['Ctrl+K', say('聚焦搜索；支持中文输入法组合输入。', 'Focus search; IME composition is preserved.')],
            ['Ctrl+Shift+P', say('打开全局快捷命令中心，一键跳转视图、MCP 中心或切换主题。', 'Open the global Command Palette to jump to any view, MCP hub, or theme.')],
            ['Ctrl+B', say('收起或展开左侧目录栏，获得宽屏阅读视野。', 'Collapse or expand the directory sidebar for wide reading.')],
            ['J / K', say('无需反复点进返回，无缝连续切换上一条 / 下一条书签预览。', 'Step seamlessly through previous / next bookmark previews without bouncing back.')],
            ['Escape', say('关闭预览、命令面板或手机导航并还原焦点，保留查询。', 'Close preview, command palette or mobile navigation, restoring focus and query.')],
        ])],
        'trouble': [('p', say('无结果时清除筛选或换一个标题词。没有 Key 时仍可用关键词检索。连接失败可重试；相关书签与批次请求失败会单独提示。远程访问不开放管理接口，请使用 loopback 或 SSH 转发。', 'Clear filters or try another title word when nothing matches. Keyword search works without keys. Connection, related-page and session failures have retry actions. Remote access does not expose administration; use loopback or SSH forwarding.'))],
    }
    content['webui']['sections'] = [(key, heading, replacements.get(key, rows)) for key, heading, rows in content['webui']['sections']]
    # The quickstart's legacy screenshot must not imply obsolete tab behavior.
    for index, (key, heading, rows) in enumerate(content['quickstart']['sections']):
        content['quickstart']['sections'][index] = (key, heading, [
            ('shot', light, alt, caption, dark, alt) if row[0] == 'shot' and 'app-search' in row[1] else row
            for row in rows
        ])
