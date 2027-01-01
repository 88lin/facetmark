"""Preview copy shared by both generated language editions."""


def extend(content):
    zh = content['code'] == 'zh'
    title = '下载 Windows 桌面版' if zh else 'Download Windows desktop'
    body = ('安装后可直接新增一条收藏或导入浏览器导出的书签。按 Ctrl+K 搜索，点标题打开原网页，点预览在库内阅读。' if zh else
            'Add one bookmark or import a browser export. Press Ctrl+K to search. Open the original from its title or preview the saved text in your library.')
    download = '<a href="https://github.com/88lin/facetmark/releases">' + ('前往 GitHub Releases 下载正式安装包' if zh else 'Download latest release from GitHub Releases') + '</a>'
    note = ('下载页提供 Windows x64 安装包、扩展 ZIP、Python wheel 和 SHA-256 校验文件。安装包未签名，可能出现 SmartScreen 提示。截图使用合成示例库。' if zh else
            'Releases include the Windows x64 installer, extension ZIP, Python wheel and SHA-256 checksums. The unsigned installer may trigger SmartScreen. Screenshots use a synthetic library.')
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
            [say('全部书签', 'All bookmarks'), say('按文件夹或标签筛选。查站点可输入 domain:github.com。', 'Filter by folder or tag. To search a site, try domain:github.com.')],
            [say('阅读预览', 'Reading preview'), say('正文、AI 摘要和相关书签。打开原网页使用系统浏览器，预览不丢失搜索条件。', 'Page text, AI summary and related pages. Originals open externally; preview preserves your query.')],
            [say('综合回答', 'Answer from this library'), say('位于搜索结果上方，确认后发送问题与最多 8 条来源摘要，回答附编号引用与证据局限。', 'Above search results. Confirmation sends the question and up to 8 source excerpts; answers carry numbered citations and evidence limits.')],
            [say('浏览批次', 'Saving sessions'), say('选择收藏时段，以批次范围继续检索。', 'Select a saving session and search within it.')],
            [say('任务与设置', 'Tasks and settings'), say('索引、取消、诊断、双模型连接、扩展配对和手动检查更新。', 'Indexing, cancellation, diagnostics, independent models, extension pairing and manual update checks.')],
        ])],
        'read': [('p', say('新增收藏或通过扩展保存时可以写下理由。选中已保存的原文，点底部的「摘入笔记」可将引文追加到本机草稿。点「保存笔记」后写入书库。通过扩展再次保存同一链接会追加新理由，原笔记保留。用关键词可以搜到笔记。笔记包含在完整 JSON 备份中，不随共享文件夹同步，也不自动加入 AI 提示词。', 'Add a reason in the new bookmark form or the matching extension. Select a passage from the saved text and choose “Quote in note” to append it to your local draft. Choose “Save note” to keep it in your library. Saving an existing link through the extension appends a new reason. Notes are keyword searchable and included in full JSON backups. Folder sync and AI prompts exclude them.')), ('shot', light, alt, caption, dark, alt), ('p', say('从收藏索引中打开文章，搜索条件和列表位置会保留。桌面可展开专注阅读；窄窗口以全屏阅读打开，点击“返回收藏”继续查找。展开“收藏信息与检索线索”查看来源信息；排名不是事实核查。', 'Open an article from the collection while keeping your query and list position. Expand focused reading on desktop; narrow windows use full-screen reading with a “Back to collection” action. Expand “Saved details &amp; search context” for source information; ranking is not fact checking.'))],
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
