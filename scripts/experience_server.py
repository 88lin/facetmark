"""CI-only synthetic corpus, isolated from every real user data directory."""

from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path

import uvicorn

from facetmark import service
from facetmark.api import create_app
from facetmark.config import Settings
from facetmark.db import open_db
from facetmark.fetch.store import store_body


def main():
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise SystemExit("Run browser and large runtime validation in GitHub Actions only")
    with tempfile.TemporaryDirectory(prefix="facetmark-experience-") as temporary:
        os.environ["FACETMARK_DATA_DIR"] = temporary
        settings = Settings(
            data_dir=Path(temporary),
            use_mock_provider=True,
            embed_dim=32,
            chat_model="demo",
            embed_model="demo",
            host="127.0.0.1",
            port=8791,
        )
        conn = open_db(settings.db_path)
        titles = [
            (
                "把知识整理成可以再次找到的线索",
                "notes.example",
                "知识管理",
                "检索不是收集更多，而是在需要的时候，沿着一个线索找回原来的思考。",
            ),
            (
                "Designing interfaces for focused work",
                "design.example",
                "设计与体验",
                "A quiet interface makes room for the work. Keep navigation stable and let the content lead.",
            ),
            (
                "从关键词到语义：理解向量检索",
                "research.example",
                "人工智能",
                "向量检索将文本映射到一个语义空间。模型与维度必须一致，检索结果才有意义。",
            ),
            (
                "SQLite：小而可靠的本地数据层",
                "engineering.example",
                "开发工具",
                "本地优先的应用把可用性建立在一个简单的基础上：属于用户的数据与清晰的边界。",
            ),
            (
                "The craft of useful empty states",
                "design.example",
                "设计与体验",
                "An empty state should explain what belongs here and give the reader one useful next action.",
            ),
            (
                "如何在阅读中建立问题意识",
                "reading.example",
                "阅读笔记",
                "记住一个结论不如记住它回答的问题。阅读时留下自己的问题，也就留下了下一次检索的入口。",
            ),
            (
                "A practical guide to local-first software",
                "engineering.example",
                "开发工具",
                "Ownership, offline access and predictable recovery are the foundation of local-first software.",
            ),
            (
                "让复杂工作流保持清晰",
                "notes.example",
                "知识管理",
                "把配置、测试和执行分开表达。进度没有精确数据时，显示正在完成的工作，而不是编造数字。",
            ),
        ]
        # Match a daily-use library rather than hiding navigation/density problems
        # behind five folders and a few dozen uniformly short records.
        for index in range(1892):
            title, host, folder, text = titles[index % len(titles)]
            folder_parts = [folder]
            if index >= 72:
                folder_parts.insert(0, f"专题资料 {index % 240:03}")
                if index % 37 == 0:
                    folder_parts.append("需要长期保存与反复查阅的项目研究和学习笔记")
            folder = "/".join(folder_parts)
            suffix = f" · {index // len(titles) + 1}" if index >= len(titles) else ""
            record = service.save_bookmark(
                conn,
                f"https://{host}/library/{index}",
                title=title + suffix,
                folder=folder,
                tags=["demo", folder],
                date_added=1790985600 - index * 450,
                settings=settings,
            )
            # This controlled corpus represents imported ancestors. Ordinary
            # API creation intentionally stores a newly typed folder as one name.
            conn.execute("UPDATE bookmark SET folder_depth=? WHERE id=?",
                         (len(folder_parts), record["bookmark_id"]))
            body = (
                title
                + "\n\n"
                + text
                + "\n\n"
                + "收藏一个页面很容易，真正困难的是在需要时重新找到它。标题、来源和保存时的问题，构成了回到那段思考的路径。\n\n"
                + "## 留下能找回来的线索\n\n记录一个具体的问题，把标题、标签和保存时的上下文放在一起。下一次回来时，这些线索会比模糊的印象更有用。\n\n"
                + "文件夹回答它属于哪里，标签记录它与什么有关，而一句自己的问题，往往能解释为什么当时值得收藏。三者并不需要重复。\n\n"
                + "## 从摘要回到原文\n\n摘要帮助你判断方向，原文保留论证与细节。把两者放在同一处，阅读就不必打断检索。\n\n"
                + "读到一个有用的段落时，试着追问：它解决了什么问题？这个结论依赖哪些条件？哪些细节值得回到原网页继续核对？\n\n"
                + "## 保持思考的上下文\n\n在结果之间切换时，让问题留在原处。你可以继续比较下一条收藏，也可以展开当前文章，读完后再回到刚才的位置。\n\n"
                + "A useful collection connects a question to its source. Keep the result list in place while inspecting the evidence, then return with the same question in mind.\n\n"
                + "这是为界面验证编写的合成示例，不含真实书签。This is synthetic content for interface verification."
            )
            if index < 72 or index % 3 != 0:
                store_body(conn, record["bookmark_id"], body=body)
        asyncio.run(service.index_all(conn, settings=settings, fetch=False))
        if os.environ.get("FACETMARK_GUIDE") == "1":
            from facetmark.reading_notes import append_reason

            # Use the same two fictional articles as the public note example.
            for language, title, folder, reason, article in [
                ("en", "The slow route north", "Travel notes",
                 "Catch the Friday night train after work. Arrive at the coast in time for sunrise.",
                 "The last train out of the old station spends the night climbing through the hills. "
                 "When the tunnels give way to a row of low houses, look out for the sea.\n\n"
                 "## At the station\n\nTake the east exit and follow the river. Turn left just before "
                 "the first bridge. The lighthouse is a ten-minute walk past the fish market.\n\n"
                 "The path can flood early in the morning. Check the tide tables before setting off."),
                ("zh", "通往北方的慢旅行", "旅行手记",
                 "周五下班后搭夜车，早上七点到海边看日出。",
                 "从旧车站出发，最后一班车要在山里走一整夜。等窗外的隧道变成一排低矮的房子，就能看见海了。\n\n"
                 "## 到站之后\n\n从东出口沿着小河一直走，在第一座桥前左转。穿过鱼市，再走十分钟就到灯塔。\n\n"
                 "清晨的步道有时会被潮水淹没，出发前记得查看当天的潮汐表。"),
            ]:
                row = service.save_bookmark(conn, f"https://journeys.example/{language}/north",
                                            title=title, folder=folder, date_added=1793563200, settings=settings)
                store_body(conn, row["bookmark_id"], body=article)
                append_reason(conn, row["bookmark_id"], reason)
            conn.commit()
        if os.environ.get("FACETMARK_REVIEW_CORPUS") == "1":
            from collection_review_fixture import prepare
            prepare(conn)
        if os.environ.get("FACETMARK_LARGE_VALIDATION") == "1":
            from large_collection_fixture import populate
            populate(conn)
        conn.close()
        app = create_app(settings)
        from experience_health_fixture import install
        install(app)
        uvicorn.run(
            app, host=settings.host, port=settings.port, log_level="warning"
        )


if __name__ == "__main__":
    main()
