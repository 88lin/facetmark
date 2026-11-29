"""Synthetic scale data shared by cloud benchmarks and browser acceptance."""
from __future__ import annotations

from facetmark.enrich.prompts import summary_prompt_hash
from facetmark.normalize import body_hash
from facetmark.text import segment


def populate(conn, total=200_000):
    start = conn.execute("SELECT COALESCE(max(id),0) FROM bookmark").fetchone()[0]
    body = "A synthetic page about organizing saved sources."
    conn.execute("BEGIN")
    try:
        conn.executemany(
            "INSERT INTO bookmark(id,url,url_norm,url_hash,title,folder,host,domain,date_added,created_at,updated_at,tags) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            ((i, f"https://scale.example/{i}", f"https://scale.example/{i}", f"scale-{i}",
              f"{'needle' if i % 10 == 0 else 'reference'} synthetic bookmark {i}",
              f"Scale/{i % 4096:04}", "scale.example", "scale.example", 1700000000 - i,
              1700000000 - i, 1700000000 - i, '["scale"]') for i in range(start + 1, total + 1)),
        )
        conn.execute("INSERT INTO content(bookmark_id,body_text,body_seg,body_hash,char_count,lang) "
                     "SELECT id,?,?,?,?,'en' FROM bookmark WHERE id>? AND id%10=0",
                     (body, segment(body), body_hash(body), len(body), start))
        conn.execute("INSERT INTO enrichment(bookmark_id,summary,source_hash,basis,language,prompt_hash) "
                     "SELECT b.id,CASE WHEN c.bookmark_id IS NULL THEN 'A legacy title inference.' "
                     "ELSE 'The page describes organizing saved sources.' END, "
                     "COALESCE(c.body_hash,fm_title_hash(b.title,b.url)), "
                     "CASE WHEN c.bookmark_id IS NULL THEN 'title' ELSE 'body' END,'en',? "
                     "FROM bookmark b LEFT JOIN content c ON c.bookmark_id=b.id "
                     "WHERE b.id>? AND b.id%5=0", (summary_prompt_hash("en"), start))
        for table, body_column in (("fts_seg", "body_seg"), ("fts_tri", "body_text")):
            conn.execute(f"INSERT INTO {table}(rowid,title,body,summary,extra) "
                         f"SELECT b.id,b.title,COALESCE(c.{body_column},''),COALESCE(e.summary,''),'scale' "
                         "FROM bookmark b LEFT JOIN content c ON c.bookmark_id=b.id "
                         "LEFT JOIN enrichment e ON e.bookmark_id=b.id WHERE b.id>?", (start,))
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
