# Facetmark 批量读取与阅读工作区复查

## 同类项目实现

| 项目 | 复查结果 |
| --- | --- |
| Karakeep | 后台抓取在独立浏览器上下文执行，可以为浏览器配置代理，也保留 HTTP 读取。先存可靠的站点元数据和正文，再为符合条件的内容排入推理。摘要输入允许正文或站点简介，只有链接和标题时跳过。<br>[抓取实现](https://github.com/karakeep-app/karakeep/blob/c95ec8a7264289e7fd021a286f4ffb109bf689fd/apps/workers/workers/crawler/localCrawler.ts#L349) · [抓取后的任务](https://github.com/karakeep-app/karakeep/blob/c95ec8a7264289e7fd021a286f4ffb109bf689fd/apps/workers/workers/crawlerWorker.ts#L1145) · [摘要来源规则](https://github.com/karakeep-app/karakeep/blob/c95ec8a7264289e7fd021a286f4ffb109bf689fd/packages/shared/summarization.ts#L30) |
| Linkwarden | 后台 worker 有界批量运行，浏览器按需启动、空闲退出和故障重建。每条链接有独立上下文，并在请求前应用保护。正文使用 Mozilla Readability，和其他归档格式独立处理。<br>[批次和浏览器周期](https://github.com/linkwarden/linkwarden/blob/24adcc146ba356632859a1e8adb4bffae2874d11/apps/worker/workers/linkProcessing.ts#L28) · [独立上下文](https://github.com/linkwarden/linkwarden/blob/24adcc146ba356632859a1e8adb4bffae2874d11/apps/worker/lib/archiveHandler.ts#L82) · [正文提取](https://github.com/linkwarden/linkwarden/blob/24adcc146ba356632859a1e8adb4bffae2874d11/apps/worker/lib/preservationScheme/handleReadability.ts#L18) |
| linkding | 通过后台任务取得网站元数据，列表可限制描述行数，批量编辑和原网页入口各有固定位置。网页加载有流式读取、超时和编码处理，站点简介与正文概念独立。<br>[网站加载](https://github.com/sissbruecker/linkding/blob/27b7303baf41bb28babc610ac8eaa486e1ddfab5/bookmarks/services/website_loader.py#L49) · [列表结构](https://github.com/sissbruecker/linkding/blob/27b7303baf41bb28babc610ac8eaa486e1ddfab5/bookmarks/templates/bookmarks/bookmark_list.html#L7) |
| GithubStarsManager | 通过 GitHub API 读取 README，分析提示词接收仓库描述、主题和 README 摘录。用户虽然从仓库链接开始，实际分析有来源内容，也处理 API 限速和取消。<br>[README API](https://github.com/AmintaCCCP/GithubStarsManager/blob/ffd7431fd55678e463f75b1ece977de908ca6727/src/services/githubApi.ts#L1197) · [分析输入](https://github.com/AmintaCCCP/GithubStarsManager/blob/ffd7431fd55678e463f75b1ece977de908ca6727/src/services/aiService.ts#L2057) |

Jina Reader 也有 HTTP 与浏览器的多条路径。作为公共 API 使用时，服务端需要收到原网址，尤其是路径与查询参数。Facetmark 的私密收藏和局域网地址不能默认走这个接口。 [Jina Reader 源码](https://github.com/jina-ai/reader/blob/1574bfd380d249c86c82db4dace0d9c8fe17e2b1/src/api/crawler.ts#L1038)

## Facetmark 的差距与本轮范围

- **批量读网页与摘要之间有断点。** 现在是「生成」任务临时调用 HTTP 抓取，失败后浏览器扩展另行排队。扩展保存正文后，原摘要任务仍需继续。这会让本可自动渲染的普通网页在首轮被计为摘要失败。改为后台抓取成功后自动续接原范围内的摘要，既有 SQLite 快照、进度和原请求恢复可继续使用。
- **普通动态网页需要独立的自动路径。** 用维护中的 Playwright 和 Mozilla Readability 做隔离对照，保留 trafilatura 负责 HTTP 文档。用普通公开动态页验证无需逐条开网页。登录和人机验证确实要求人在场时，再把对应条目标出来。浏览器的代理、子资源安全、页面清理和停止时关闭都要在这一阶段验证。
- **摘要需要真实但可能不同的来源。** 站点提供的简介可以支持简短用途说明，阅读页应标注这是网页简介；正文才进入「保存的原文」。历史标题推断可以继续查看。普通阅读页面的优先级是标题、摘要与要点、可展开的原文。诊断和重试放在所对应的页面或任务。
- **目前的草稿包含已经复现的修复。** 代理连接、启动配置混入正文、正文片段误标摘要、队列实际成功数、旧摘要恢复、超大响应提前停止和健康检查误判都有对应测试。保持这些可独立验收。独立渲染与自动续接属于下一套端到端验收，草稿没有交付这两项。

## 下一阶段验证

使用同一批静态文章、短网站、GitHub 仓库、Markdown、动态页面、验证页面和失效链接，对照现有 HTTP、独立渲染及既有扩展的结果。逐条核对保存内容是否属于目标页、是否留有可信来源、任务是否自动继续，以及暂停恢复后是否重复处理已完成项。额外验证窄屏的收藏、阅读与任务入口，及真实升级后书签、旧摘要和阅读笔记的保留。浏览器、安装和规模验证在 GitHub Actions 使用隔离数据。
