# Facetmark 批量读取与阅读工作区复查

## 同类项目实现

| 项目 | 复查结果 |
| --- | --- |
| Karakeep | 后台抓取在独立浏览器上下文执行，可以为浏览器配置代理，也保留 HTTP 读取。先存可靠的站点元数据和正文，再为符合条件的内容排入推理。摘要输入允许正文或站点简介，只有链接和标题时跳过。<br>[抓取实现](https://github.com/karakeep-app/karakeep/blob/c95ec8a7264289e7fd021a286f4ffb109bf689fd/apps/workers/workers/crawler/localCrawler.ts#L349) · [抓取后的任务](https://github.com/karakeep-app/karakeep/blob/c95ec8a7264289e7fd021a286f4ffb109bf689fd/apps/workers/workers/crawlerWorker.ts#L1145) · [摘要来源规则](https://github.com/karakeep-app/karakeep/blob/c95ec8a7264289e7fd021a286f4ffb109bf689fd/packages/shared/summarization.ts#L30) |
| Linkwarden | 后台 worker 有界批量运行，浏览器按需启动、空闲退出和故障重建。每条链接有独立上下文，并在请求前应用保护。正文使用 Mozilla Readability，和其他归档格式独立处理。<br>[批次和浏览器周期](https://github.com/linkwarden/linkwarden/blob/24adcc146ba356632859a1e8adb4bffae2874d11/apps/worker/workers/linkProcessing.ts#L28) · [独立上下文](https://github.com/linkwarden/linkwarden/blob/24adcc146ba356632859a1e8adb4bffae2874d11/apps/worker/lib/archiveHandler.ts#L82) · [正文提取](https://github.com/linkwarden/linkwarden/blob/24adcc146ba356632859a1e8adb4bffae2874d11/apps/worker/lib/preservationScheme/handleReadability.ts#L18) |
| linkding | 通过后台任务取得网站元数据，列表可限制描述行数，批量编辑和原网页入口各有固定位置。网页加载有流式读取、超时和编码处理，站点简介与正文概念独立。<br>[网站加载](https://github.com/sissbruecker/linkding/blob/27b7303baf41bb28babc610ac8eaa486e1ddfab5/bookmarks/services/website_loader.py#L49) · [列表结构](https://github.com/sissbruecker/linkding/blob/27b7303baf41bb28babc610ac8eaa486e1ddfab5/bookmarks/templates/bookmarks/bookmark_list.html#L7) |
| GithubStarsManager | 通过 GitHub API 读取 README，分析提示词接收仓库描述、主题和 README 摘录。用户虽然从仓库链接开始，实际分析有来源内容，也处理 API 限速和取消。<br>[README API](https://github.com/AmintaCCCP/GithubStarsManager/blob/ffd7431fd55678e463f75b1ece977de908ca6727/src/services/githubApi.ts#L1197) · [分析输入](https://github.com/AmintaCCCP/GithubStarsManager/blob/ffd7431fd55678e463f75b1ece977de908ca6727/src/services/aiService.ts#L2057) |

Jina Reader 也有 HTTP 与浏览器的多条路径。作为公共 API 使用时，服务端需要收到原网址，尤其是路径与查询参数。Facetmark 的私密收藏和局域网地址不能默认走这个接口。 [Jina Reader 源码](https://github.com/jina-ai/reader/blob/1574bfd380d249c86c82db4dace0d9c8fe17e2b1/src/api/crawler.ts#L1038)

## Facetmark 的改动

- **批量读取。** 2.2.4 在 HTTP 抓取和扩展队列之间丢失了摘要意图。2.3.0 在同一批任务内按需启动 Playwright Chromium，同一个任务复用浏览器，每页建立独立上下文。脚本和数据请求使用服务的公开网页传输与代理设置。渲染后的页面继续通过项目已有的 trafilatura 与 readability-lxml 提取器。
- **稍后补到的正文。** SQLite 保留缺正文条目所属的任务、原网址和聊天连接指纹。扩展或阅读页交付正文后，服务只恢复同一范围中已取得正文且连接匹配的条目。恢复保留原语言、提示词、操作回执和已有成功项。
- **阅读。** 页面简介可以支持简短用途说明，阅读页标明来源。历史摘要继续可见，长原文可以展开。空页面、验证、失效链接和模型失败各有相应状态。升级时识别并清除误存的 QuickSuite 启动配置及正文索引。

## 可复核的验收入口

Windows Actions 在一次摘要请求里使用静态文章、异步加载数据的公开页面、站点简介、HTTP 202 验证和 404，并检查实际送入测试模型的文本。安装后的服务离线运行脚本生成正文，核对内置阅读器。任务测试覆盖迟到的扩展回执、重复投递和重启。体验检查以 20 万条合成书签验证分页与任务快照，并在 320 像素宽度测量任务提示出现前后的列表位置。真实站点的登录策略和聊天模型的输出质量取决于站点及用户所配置的服务。
