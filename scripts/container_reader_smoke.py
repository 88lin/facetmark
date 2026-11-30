"""Exercise the container's actual reader and its sandbox-limited batch handoff."""
import asyncio
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from facetmark.config import Settings
from facetmark.db import open_db
from facetmark.fetch import FetchPolicy, complete_browser_item, crawl, lease_browser_batch
from facetmark.fetch.extract import DESCRIPTION_EXTRACTOR
from facetmark.fetch.render import SANDBOX_UNAVAILABLE
from facetmark.fetch.store import validate_browser_delivery
from facetmark.service import save_bookmark


async def main():
    text = "The summer catalog lists twelve public astronomy workshops."
    description = "The publisher maintains an online catalog of astronomy workshops."
    app = f"<main></main><script>document.querySelector('main').textContent='{text}'</script>"
    pages = {"article": f"<article><p>{text}</p></article>", "app": app,
             "catalog": f'<meta name="description" content="{description}">{app}'}
    transport = httpx.MockTransport(lambda req: httpx.Response(200, html=pages[req.url.path.lstrip("/")]))
    async with httpx.AsyncClient(transport=transport) as client:
        with TemporaryDirectory() as tmp, closing(open_db(Path(tmp) / "reader.db")) as conn:
            settings = Settings(data_dir=Path(tmp))
            ids = {key: save_bookmark(conn, f"https://reading.example/{key}", settings=settings)["bookmark_id"]
                   for key in pages}
            await crawl(conn, ids=list(ids.values()), client=client, policy=FetchPolicy(respect_robots=False))
            rows = {key: conn.execute("SELECT * FROM content WHERE bookmark_id=?", (bid,)).fetchone()
                    for key, bid in ids.items()}
            assert text in rows["article"]["body_text"]
            if rows["app"]["body_text"]:
                assert all(text in rows[key]["body_text"] and rows[key]["extractor"].startswith("rendered-")
                           for key in ("app", "catalog"))
                assert not lease_browser_batch(conn)
                print("Container Chromium rendered the synthetic catalog.")
            else:
                assert rows["app"]["error"] == SANDBOX_UNAVAILABLE, rows["app"]["error"]
                assert (rows["catalog"]["extractor"], rows["catalog"]["body_text"]) == (DESCRIPTION_EXTRACTOR, description)
                item, = lease_browser_batch(conn)
                assert item["bookmark_id"] == ids["app"]
                url = validate_browser_delivery(conn, ids["app"], lease_id=item["lease_id"], source_url=item["url"])
                assert complete_browser_item(conn, ids["app"], body=text, source_url=url, final_url=url).stored
                assert not lease_browser_batch(conn)
                print("Host blocks Chromium sandbox. Static text, publisher description and queued delivery passed.")


if __name__ == "__main__":
    asyncio.run(main())
