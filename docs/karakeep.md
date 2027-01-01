# 在 Karakeep 中使用 Facetmark 搜索

如果你已经用 Karakeep 存网页，可以保留原来的界面和抓取流程，用 Facetmark 做检索。插件把文档发送到本机服务，搜索时返回 Karakeep 的文档 ID。只用 Facetmark 管理个人收藏时，无需安装这个插件。

本文对应 [Karakeep v0.36.0](https://github.com/karakeep-app/karakeep/releases/tag/v0.36.0) 和Facetmark v2.6.0 **同一版本**的插件与服务。按用户清理索引需要新的服务端路由。升级时先备份资料库，更新服务端，再部署插件。Facetmark v2.5.0 不含该路由。

## 安装

1. 在独立的个人资料库中启动 `facetmark serve`。另开终端运行 `facetmark token` 获取本机配对信息。将它保存在 Karakeep 进程的私有环境配置里。
2. 将 [search-facetmark](../integrations/karakeep/search-facetmark) 整个目录复制到 Karakeep 的 `packages/plugins/` 下。在 `packages/plugins/package.json` 的 `exports` 中加入以下条目。

   ```json
   {
     "./search-facetmark": "./search-facetmark/index.ts"
   }
   ```

3. 在 `packages/shared-server/src/plugins.ts` 的 `loadAllPlugins()` 中，将下列导入放在 `search-turbopuffer` 之后。Karakeep 使用最后注册且可用的搜索服务。

   ```ts
   await import("@karakeep/plugins/search-facetmark");
   ```

4. 给 Karakeep 进程设置 `FACETMARK_URL` 和 `FACETMARK_TOKEN`。同机运行时地址默认为 `http://127.0.0.1:8787`。容器内的回环地址指向容器本身。缺少任一设置时，插件保持停用。
5. 重新构建并启动 Karakeep，触发一次重建索引。先用少量可丢弃的书签核对新增、搜索和删除行为。

## 数据范围

Karakeep v0.36.0 把 `userId` 放在搜索参数顶层。插件将它转换成 Facetmark 的用户等值筛选，同时保留指定的文档 ID。多个 ID 条件取交集。空集合返回零条命中。旧版预先排队的单文档删除仍可只携带 ID。

**建议每人一个独立的 Facetmark 库。** 用户筛选在排序后执行，候选窗口可能已经排除了目标文档。不同用户保存相同网址时也可能复用同一条正文。插件没有提供多租户数据隔离。

删除时先解除映射。浏览器导入的书签会保留。由桥接创建的书签在最后一个映射解除后，才会连同全文索引、向量和相关记录一起清理。按用户清理不会调用全库清空接口。卸载时先停止同步并移除插件注册，保留数据备份。直接删除映射表会丢失后续清理所需的归属信息。

## 接口与评测

所有接口都要求配对。五个写入或查询方法对应以下路由，另有统计接口。

| 路由 | 对应 | 返回 |
|---|---|---|
| `POST /karakeep/documents` | `addDocuments` | `received / stored / created / updated / kept_enrichment / embedded / created_at_missing / embed_error` |
| `POST /karakeep/documents/delete` | `deleteDocuments` | `requested / removed / kept_not_ours` |
| `POST /karakeep/documents/delete-user` | `deleteUserDocuments` | `purged_bookmarks / cleared_mappings` |
| `POST /karakeep/search` | `search` | `hits[{id,score}] / totalHits / processingTimeMs / engine / truncated` |
| `POST /karakeep/clear` | `clearIndex` | `purged_bookmarks / cleared_mappings` |
| `GET /karakeep/stats` | 无（诊断用） | `documents / users / with_body` |

`/karakeep/search` 多接一个 `config` 参数，取 `full`、`A`–`E` 或任意消融档名。

> **这条曾经被写成「可以在真实的 karakeep 库上跑消融」。往返实验把它证伪了，这里按
> 协议撤回。** 616 条留出集、2,376 篇真实书签推过去再拉回来：读取路径本身没问题
> （1,232 次 HTTP 与原生逐条比对，0 处不一致），指标级结论也搬得过去
> （ΔRecall@5 = −0.81pp，CI95 [−2.44, +0.81]）。搬不过去的是**名次级**比较——
> top-1 一致率只有 79.06%，因为 karakeep 富集出来的是文件夹标签而不是逐页主题，
> 关键词行的词汇量从 19,016 掉到 13。凡是结论取决于「谁排第一」的消融，在 karakeep
> 富集的库上都不成立，除非先跑一次 `facetmark index` 用本包自己的富集重建。
> 完整链条见 [`karakeep-roundtrip.md`](karakeep-roundtrip.md)。

## 字段映射，以及它不保真的地方

`summary` + `tags` 写进 `enrichment.summary` / `enrichment.topics` 时是**认领而不是
覆盖**：只有这一行本来就不存在，或者本来就是这个桥接自己写的（`source_hash='karakeep'`），
才会写下去；否则原样保留，并在返回里计入 `kept_enrichment`。这不是洁癖——旧代码在这里
有一个静默降级：它更新 `summary`/`topics`/`model` 却不动 `source_hash`，于是
`enrich.targets()` 认为这行「没变过」而**永久跳过**，而向量那边指纹已经变了，会拿更差的
文本重建。结果是一个不报错、不可逆（除非 `--force`）、报告里也看不出来的质量下降。


| karakeep | facetmark | 说明 |
|---|---|---|
| `content` | `content.body_text` | karakeep 抓好的正文，直接进来 |
| `description` + `note` + `content` | 同上，拼成一块 | 存的推文和图片没有正文，`note` 是用户自己写的保存理由——恰好是这个项目要索引的东西 |
| `tags` | `bookmark.folder`（`" / "` 连接） | karakeep 没有文件夹树。标签是最接近"同批归档"信号的东西，但**不是等价物**：五个标签的页面看起来像五层嵌套目录 |
| `summary` + `tags` | `enrichment.summary` / `topics` | 让词法索引和内容向量都能看到 |
| `createdAt` | `bookmark.date_added` | 时间衰减和会话重建读这个。解析不了就回落到当前时间，并在返回里**计数**而不是咽掉 |
| `title` / `linkTitle` | `bookmark.title` | 前者优先，都空则用 URL |
| `userId` | `karakeep_doc.user_id` | 见下 |

**没有映射过来的是 facetmark 自己的意图面**——「当初为什么存它」那组生成查询。桥接不做
LLM 调用。装完之后单独跑 `facetmark index` 可以补上，那时正文已经是 karakeep 抓好的，
只需付 LLM 的钱。

## 验证方式与限制

- [固定版本和四个文件的哈希](../integrations/karakeep/typecheck/upstream-pins.json) 用于复核上游检索类型、插件注册、导出和加载顺序。每周检查最新正式版。文件变化后需要阅读差异，再决定是否更新适配器。
- 在 `integrations/karakeep/typecheck` 运行 `npm run check-drift` 可以复核固定提交。设置 `KARAKEEP_REF` 可以指定其他版本。CI 使用手写的 TypeScript 声明做类型检查。
- [录制程序](../integrations/karakeep/contract/capture.ts) 通过真实插件的五个方法记录七次请求。[Python 测试](../tests/test_karakeep_contract.py) 把请求依次送到 FastAPI，并核对响应。只有一条命中时，偏移量 1 应当得到空的当前页和总数 1。
- 这些检查没有启动完整的 Karakeep 实例，也没有测量真实模型的排序质量。历史评测的适用范围见[往返实验](karakeep-roundtrip.md)。

修改接口时，在仓库根目录重新录制并用隔离测试库复核。

```sh
npm --prefix integrations/karakeep/typecheck run contract
FACETMARK_UPDATE_CONTRACT=1 python -m pytest tests/test_karakeep_contract.py
npm --prefix integrations/karakeep/typecheck run contract:check
```
