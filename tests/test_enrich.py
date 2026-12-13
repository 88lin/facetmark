"""Enrichment, the intent self-consistency filter, and vectorisation.

No network. Model calls go through the deterministic offline provider, or
through a stub that returns a scripted reply; the OpenAI-compatible transport is
exercised with respx.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import httpx
import pytest
import respx
from pydantic import ValidationError

import facetmark.config
from facetmark.config import Settings
from facetmark.db import (
    count_vectors,
    ensure_vec_tables,
    jload,
    knn_content,
    open_db,
    upsert_content_vector,
)
from facetmark.enrich import (
    coerce,
    embed_content,
    embed_intents,
    enrich_all,
    filter_intents,
    probe,
    stale_content_count,
    vectors,
)
from facetmark.enrich.pipeline import targets, title_only_hash
from facetmark.enrich.schema import SUMMARY_MAX, EnrichmentInvalid
from facetmark.enrich.vectors import content_text
from facetmark.fetch import store_body
from facetmark.importers import import_bookmarks
from facetmark.providers import (
    LocalEmbeddingProvider,
    MockProvider,
    OpenAICompatibleProvider,
    Provider,
    ProviderError,
    SplitProvider,
    get_provider,
    parse_json_object,
)
from facetmark.search import lexical_lists, rrf

PAGES = {
    "kube": ("Deploying a Python service on Kubernetes",
             "This guide walks through packaging a Flask application into a container image, "
             "writing a Deployment and a Service manifest, and rolling it out to a cluster "
             "without downtime. It covers readiness probes, resource requests and the "
             "rollback command you will want at three in the morning."),
    "vec": ("Vector databases compared",
            "A side by side look at pgvector, Qdrant, Milvus and sqlite-vec for small "
            "collections. Brute force scan is fine below one hundred thousand vectors, and "
            "the index build time of the graph based engines is rarely worth paying for a "
            "personal dataset."),
    "cjk": ("中文分词与检索",
            "本文讨论中文全文检索中的分词问题。三元组索引无法匹配长度小于三个字符的查询，"
            "而两字词恰恰是中文查询里最常见的形式。用结巴分词把正文切开之后再交给 unicode61 "
            "分词器，就能补上这个盲区。文章最后比较了几种召回策略的差异。"),
}


@pytest.fixture()
def long_page(conn):
    """One bookmark with a body long enough that halving it is a real change."""
    import_bookmarks(conn, content=(
        '<!DOCTYPE NETSCAPE-Bookmark-file-1><DL><p>'
        '<DT><A HREF="https://long.example/a" ADD_DATE="1700000000">A long page</A>'
        '</DL><p>'
    ))
    bid = int(conn.execute("SELECT id FROM bookmark").fetchone()["id"])
    store_body(conn, bid, body="paragraph. " * 900, title="A long page",
               extractor="trafilatura")
    conn.commit()
    return conn


async def _big_library(settings, n: int = 80):
    """A synthetic library large enough for the intent probe to discriminate."""
    from facetmark.db import now as _now
    from facetmark.db import open_db

    db = open_db(":memory:")
    ts = _now()
    for i in range(n):
        db.execute(
            "INSERT INTO bookmark(id, url, url_norm, url_hash, title, date_added, "
            "created_at, updated_at) VALUES(?,?,?,?,?,?,?,?)",
            (i + 1, f"https://e{i}.example/p", f"https://e{i}.example/p", f"h{i}",
             f"topic {i} filler subject {i}", ts, ts, ts),
        )
        store_body(db, i + 1,
                   body=f"topic {i} filler subject {i}. " * 12 + f"unique{i} marker{i}.")
    db.commit()
    await embed_content(db, settings=settings)
    return db


@pytest.fixture
def loaded(conn, mock_settings):
    """A small library with bodies, ready to enrich."""
    from tests.conftest import NETSCAPE_SAMPLE

    import_bookmarks(conn, content=NETSCAPE_SAMPLE)
    rows = conn.execute("SELECT id FROM bookmark WHERE indexable=1 ORDER BY id").fetchall()
    for row, (title, body) in zip(rows, PAGES.values(), strict=False):
        conn.execute("UPDATE bookmark SET title=? WHERE id=?", (title, row["id"]))
        store_body(conn, row["id"], body=body, title=title, extractor="trafilatura")
    conn.commit()
    return conn


# ---------------------------------------------------------------------------
# providers
# ---------------------------------------------------------------------------


class TestMockProvider:
    async def test_it_is_deterministic(self, mock_settings):
        a = await MockProvider(mock_settings).embed(["hello world"])
        b = await MockProvider(mock_settings).embed(["hello world"])
        assert a == b

    async def test_vectors_are_unit_length_at_the_configured_dimension(self, mock_settings):
        vecs = await MockProvider(mock_settings).embed(["alpha beta", "中文 检索"])
        for v in vecs:
            assert len(v) == mock_settings.embed_dim
            assert math.isclose(math.sqrt(sum(x * x for x in v)), 1.0, rel_tol=1e-6)

    async def test_shared_vocabulary_scores_closer_than_disjoint_vocabulary(self, mock_settings):
        p = MockProvider(mock_settings)
        a, b, c = await p.embed([
            "kubernetes deployment rollout strategy",
            "kubernetes deployment rolling update",
            "sourdough bread proofing schedule",
        ])
        dot = lambda x, y: sum(i * j for i, j in zip(x, y, strict=True))  # noqa: E731
        assert dot(a, b) > dot(a, c)

    async def test_it_is_lexical_not_semantic_and_the_docstring_says_so(self, mock_settings):
        # Guard against anyone later reading demo numbers as quality evidence.
        p = MockProvider(mock_settings)
        dog, canine, unrelated = await p.embed(["dog", "canine", "xylophone"])
        dot = lambda x, y: sum(i * j for i, j in zip(x, y, strict=True))  # noqa: E731
        assert dot(dog, canine) <= max(dot(dog, unrelated), 0.05)
        assert "feature hashing over lexical tokens" in MockProvider.__doc__

    async def test_an_empty_string_still_produces_a_usable_vector(self, mock_settings):
        v = (await MockProvider(mock_settings).embed([""]))[0]
        assert len(v) == mock_settings.embed_dim
        assert math.isclose(math.sqrt(sum(x * x for x in v)), 1.0, rel_tol=1e-6)

    async def test_chat_returns_every_contracted_key(self, mock_settings):
        out = await MockProvider(mock_settings).chat_json("sys", "<<<PAGE>>>" + PAGES["kube"][1])
        assert set(out) >= {"title", "summary", "key_points", "entities", "topics", "utility",
                            "content_type", "intent_queries"}
        assert len(out["intent_queries"]) == mock_settings.intent_generate_n

    async def test_usage_is_accumulated_so_cost_can_be_reported(self, mock_settings):
        p = MockProvider(mock_settings)
        await p.chat_json("s", "u" * 400)
        await p.embed(["x" * 400])
        u = p.usage.as_dict()
        assert u["calls"] == 2 and u["prompt_tokens"] > 0 and u["embed_tokens"] > 0


class TestProviderSelection:
    def test_mock_is_chosen_when_asked_for(self, mock_settings):
        assert isinstance(get_provider(mock_settings), MockProvider)

    async def test_missing_credentials_never_silently_select_mock(self, tmp_path):
        s = Settings(data_dir=tmp_path, use_mock_provider=False, api_key="")
        provider = get_provider(s)
        assert not isinstance(provider, MockProvider)
        with pytest.raises(ProviderError, match='not configured'):
            await provider.embed(['a real request'])
        await provider.aclose()

    def test_a_key_selects_the_real_transport(self, tmp_path):
        s = Settings(data_dir=tmp_path, api_key="sk-test")
        assert isinstance(get_provider(s), OpenAICompatibleProvider)

    def test_constructing_the_real_provider_without_a_key_says_what_to_do(self, tmp_path):
        with pytest.raises(ProviderError, match="FACETMARK_API_KEY"):
            OpenAICompatibleProvider(Settings(data_dir=tmp_path, api_key=""))


class TestOpenAICompatibleTransport:
    @respx.mock
    async def test_a_chat_reply_is_parsed_and_usage_recorded(self, tmp_path):
        respx.post("https://api.example/v1/chat/completions").mock(
            return_value=httpx.Response(200, json={
                "choices": [{"message": {"content": '{"summary":"s","intent_queries":["q1"]}'}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20},
            })
        )
        p = OpenAICompatibleProvider(
            Settings(data_dir=tmp_path, api_key="sk-x", base_url="https://api.example/v1"))
        got = await p.chat_json("sys", "user")
        await p.aclose()
        assert got["summary"] == "s"
        assert p.usage.prompt_tokens == 100

    @respx.mock
    async def test_embeddings_are_returned_in_request_order(self, tmp_path):
        respx.post("https://api.example/v1/embeddings").mock(
            return_value=httpx.Response(200, json={
                "data": [{"index": 1, "embedding": [0.0, 1.0]},
                         {"index": 0, "embedding": [1.0, 0.0]}],
                "usage": {"total_tokens": 4},
            })
        )
        p = OpenAICompatibleProvider(
            Settings(data_dir=tmp_path, api_key="sk-x", base_url="https://api.example/v1",
                     embed_dim=2))
        got = await p.embed(["a", "b"])
        await p.aclose()
        assert got == [[1.0, 0.0], [0.0, 1.0]]

    @respx.mock
    async def test_a_dimension_mismatch_names_the_setting_to_change(self, tmp_path):
        respx.post("https://api.example/v1/embeddings").mock(
            return_value=httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.0] * 8}]})
        )
        p = OpenAICompatibleProvider(
            Settings(data_dir=tmp_path, api_key="sk-x", base_url="https://api.example/v1",
                     embed_dim=1536))
        with pytest.raises(ProviderError, match="FACETMARK_EMBED_DIM=8"):
            await p.embed(["a"])
        await p.aclose()

    @respx.mock
    async def test_a_rate_limit_is_retried_and_a_bad_request_is_not(self, tmp_path):
        s = Settings(data_dir=tmp_path, api_key="sk-x", base_url="https://api.example/v1",
                     max_retries=3)
        route = respx.post("https://api.example/v1/chat/completions").mock(
            side_effect=[httpx.Response(429),
                         httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})]
        )
        p = OpenAICompatibleProvider(s)
        with pytest.raises(EnrichmentInvalid):
            coerce(await p.chat_json("s", "u"))   # retried, then returned {}
        assert route.call_count == 2

        respx.post("https://api.example/v1/embeddings").mock(return_value=httpx.Response(400))
        with pytest.raises(ProviderError, match="HTTP 400"):
            await p.embed(["a"])
        await p.aclose()

    @respx.mock
    async def test_exhausted_retries_raise_rather_than_return_garbage(self, tmp_path):
        respx.post("https://api.example/v1/chat/completions").mock(
            return_value=httpx.Response(503))
        p = OpenAICompatibleProvider(
            Settings(data_dir=tmp_path, api_key="sk-x", base_url="https://api.example/v1",
                     max_retries=2))
        with pytest.raises(ProviderError, match="failed after 2"):
            await p.chat_json("s", "u")
        await p.aclose()

    @respx.mock
    async def test_a_silent_transport_error_still_says_what_it_was(self, tmp_path):
        """httpx raises several of its timeouts with an empty message.

        Interpolating only the exception produced ``failed after 3 attempts:``
        for a third of the failures in one real indexing run -- a log line that
        cost an afternoon and said nothing. The class name is free.
        """
        respx.post("https://api.example/v1/chat/completions").mock(
            side_effect=httpx.ReadTimeout(""))
        p = OpenAICompatibleProvider(
            Settings(data_dir=tmp_path, api_key="sk-x", base_url="https://api.example/v1",
                     max_retries=2))
        with pytest.raises(ProviderError, match="ReadTimeout"):
            await p.chat_json("s", "u")
        await p.aclose()


class TestTheModelChainIsNotOneModel:
    """Free and shared endpoints list models they cannot serve.

    Three failures look identical from the caller's side -- the model is
    absent, the model is out of quota, the model ignores ``response_format``
    and answers in prose -- and all three end a 3,000-page run. These tests
    pin the failover, and pin the two things that make it honest: it never
    silently re-probes, and it records which model actually answered.
    """

    @staticmethod
    def _endpoint(replies: dict[str, httpx.Response], seen: list[str]):
        """Route by the ``model`` field, the way the real endpoint does."""
        def handler(request: httpx.Request) -> httpx.Response:
            model = json.loads(request.content)["model"]
            seen.append(model)
            return replies.get(model, httpx.Response(404, json={
                "error": {"message": f'Model "{model}" is not supported',
                          "type": "model_not_found"}}))
        return handler

    @staticmethod
    def _ok(payload: str) -> httpx.Response:
        return httpx.Response(200, json={
            "choices": [{"message": {"content": payload}}],
            "usage": {"prompt_tokens": 7, "completion_tokens": 3},
        })

    def _provider(self, tmp_path, seen, replies):
        respx.post("https://api.example/v1/chat/completions").mock(
            side_effect=self._endpoint(replies, seen))
        return OpenAICompatibleProvider(Settings(
            data_dir=tmp_path, api_key="sk-x", base_url="https://api.example/v1",
            chat_model="gone", chat_model_fallbacks="prose, works ,works",
            max_retries=1))

    def test_the_chain_keeps_the_stated_order_and_drops_repeats(self, tmp_path):
        s = Settings(data_dir=tmp_path, chat_model="a",
                     chat_model_fallbacks=" b , a ,, c ")
        assert s.chat_model_chain() == ["a", "b", "c"]
        assert Settings(data_dir=tmp_path, chat_model="a").chat_model_chain() == ["a"]

    @respx.mock
    async def test_an_absent_model_falls_through_to_one_that_exists(self, tmp_path):
        seen: list[str] = []
        p = self._provider(tmp_path, seen, {"works": self._ok('{"ok":1}')})
        got = await p.chat_json("s", "u")
        await p.aclose()
        assert got == {"ok": 1}
        assert seen == ["gone", "prose", "works"]

    @respx.mock
    async def test_prose_where_json_was_asked_for_counts_as_a_failure(self, tmp_path):
        seen: list[str] = []
        p = self._provider(tmp_path, seen, {
            "prose": self._ok("Sure! Here is the answer: yes."),
            "works": self._ok('{"ok":2}'),
        })
        got = await p.chat_json("s", "u")
        await p.aclose()
        # The prose model answered HTTP 200 and was still wrong for this call.
        assert got == {"ok": 2}
        assert p.chat_model_mix() == {"answered": {"works": 1},
                                      "failed": {"gone": 1, "prose": 1}}

    @respx.mock
    async def test_the_ruled_out_models_are_never_probed_again(self, tmp_path):
        seen: list[str] = []
        p = self._provider(tmp_path, seen, {"works": self._ok('{"ok":3}')})
        for _ in range(4):
            await p.chat_json("s", "u")
        await p.aclose()
        # Three probes on the first call, then one request per call. Re-probing
        # would be 12 requests, eight of them known-dead.
        assert seen == ["gone", "prose", "works", "works", "works", "works"]
        assert p.chat_model_in_use == "works"
        assert p.chat_model_mix()["answered"] == {"works": 4}

    @respx.mock
    async def test_when_nothing_answers_the_error_names_what_was_tried(self, tmp_path):
        seen: list[str] = []
        p = self._provider(tmp_path, seen, {})
        with pytest.raises(ProviderError, match=r"\['gone', 'prose', 'works'\]"):
            await p.chat_json("s", "u")
        await p.aclose()
        assert p.chat_model_mix()["answered"] == {}

    @respx.mock
    async def test_with_no_fallbacks_the_first_error_still_surfaces(self, tmp_path):
        """The default has to stay a single-model path, errors included.

        A paid endpoint returning 400 is information; a chain that hides it
        behind three more attempts turns a typo in ``chat_model`` into a
        latency mystery.
        """
        seen: list[str] = []
        respx.post("https://api.example/v1/chat/completions").mock(
            side_effect=self._endpoint({}, seen))
        p = OpenAICompatibleProvider(Settings(
            data_dir=tmp_path, api_key="sk-x", base_url="https://api.example/v1",
            chat_model="only", max_retries=1))
        with pytest.raises(ProviderError, match="not supported"):
            await p.chat_json("s", "u")
        await p.aclose()
        assert seen == ["only"]


class _FakeEncoder:
    """A SentenceTransformer's shape without torch.

    Deterministic and unit-length, because the two things the provider is
    responsible for -- width and normalisation -- have to be checkable without
    a 2 GB download in CI.
    """

    def __init__(self, dim: int = 64) -> None:
        self.dim = dim
        self.max_seq_length = 0
        self.calls = 0
        self.seen: list[str] = []
        self.kwargs: dict = {}

    def encode(self, texts, **kw):
        self.calls += 1
        self.seen.extend(texts)
        self.kwargs = kw
        out = []
        for t in texts:
            h = hashlib.sha256(t.encode("utf-8")).digest()
            v = [(h[i % len(h)] / 255.0) - 0.5 for i in range(self.dim)]
            n = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / n for x in v])
        return out


class TestChatAndEmbeddingsNeedNotComeFromTheSamePlace:
    """One base_url for everything was a simplification, not a requirement.

    It breaks on an endpoint that serves ``/chat/completions`` and not
    ``/embeddings`` -- which is the normal condition on free relays, and which
    ``GET /v1/models`` does not disclose. These tests pin the split, and pin
    the guard that matters more than the split: a local encoder of the wrong
    width is refused rather than written into an index, because sqlite-vec
    cannot tell a wrong vector from a right one.
    """

    @staticmethod
    def _settings(tmp_path, **kw):
        base = {
            "data_dir": tmp_path, "api_key": "sk-x",
            "base_url": "https://api.example/v1", "embed_dim": 64,
            "embed_model": "bge-m3", "embed_backend": "local",
            "local_embed_path": "/models/bge-m3", "max_retries": 1,
        }
        return Settings(**{**base, **kw})

    def test_an_unknown_backend_is_rejected_before_anything_runs(self, tmp_path):
        with pytest.raises(ValidationError, match="endpoint.*local"):
            Settings(data_dir=tmp_path, embed_backend="grpc")

    def test_local_without_a_path_says_which_variable_is_missing(self, tmp_path):
        s = self._settings(tmp_path, local_embed_path="")
        with pytest.raises(ProviderError, match="FACETMARK_LOCAL_EMBED_PATH"):
            LocalEmbeddingProvider(s)

    def test_naming_a_model_does_not_load_it(self, tmp_path):
        # Constructing must stay free: get_provider runs on paths that never
        # embed, and importing sentence-transformers drags in torch.
        p = LocalEmbeddingProvider(self._settings(tmp_path, local_embed_path="/nope"))
        assert p._model is None

    async def test_the_embedding_half_refuses_to_chat(self, tmp_path):
        p = LocalEmbeddingProvider(self._settings(tmp_path), model=_FakeEncoder())
        with pytest.raises(ProviderError, match="no chat model"):
            await p.chat_json("s", "u")

    async def test_a_width_mismatch_is_refused_rather_than_indexed(self, tmp_path):
        p = LocalEmbeddingProvider(self._settings(tmp_path), model=_FakeEncoder(dim=8))
        with pytest.raises(ProviderError, match="FACETMARK_EMBED_DIM=8"):
            await p.embed(["anything"])

    async def test_vectors_come_back_normalised_at_the_declared_width(self, tmp_path):
        enc = _FakeEncoder()
        p = LocalEmbeddingProvider(self._settings(tmp_path), model=enc)
        vecs = await p.embed(["alpha", "中文 检索"])
        assert [len(v) for v in vecs] == [64, 64]
        for v in vecs:
            assert math.isclose(math.sqrt(sum(x * x for x in v)), 1.0, rel_tol=1e-9)
        assert enc.kwargs["normalize_embeddings"] is True

    async def test_no_texts_means_no_encoder_call(self, tmp_path):
        enc = _FakeEncoder()
        p = LocalEmbeddingProvider(self._settings(tmp_path), model=enc)
        assert await p.embed([]) == []
        assert enc.calls == 0

    async def test_a_local_call_is_counted_but_billed_at_zero_tokens(self, tmp_path):
        p = LocalEmbeddingProvider(self._settings(tmp_path), model=_FakeEncoder())
        await p.embed(["x" * 4000])
        u = p.usage.as_dict()
        assert u["calls"] == 1 and u["embed_tokens"] == 0

    def test_get_provider_splits_when_the_backend_is_local(self, tmp_path):
        p = get_provider(self._settings(tmp_path))
        assert isinstance(p, SplitProvider)
        assert isinstance(p.chat_provider, OpenAICompatibleProvider)
        assert isinstance(p.embed_provider, LocalEmbeddingProvider)

    def test_the_offline_mock_can_also_borrow_a_local_encoder(self, tmp_path):
        p = get_provider(self._settings(tmp_path, use_mock_provider=True))
        assert isinstance(p, SplitProvider)
        assert isinstance(p.chat_provider, MockProvider)

    def test_the_default_backend_leaves_the_single_endpoint_alone(self, tmp_path):
        s = Settings(data_dir=tmp_path, api_key="sk-x")
        assert isinstance(get_provider(s), OpenAICompatibleProvider)

    @respx.mock
    async def test_chat_goes_out_and_embeddings_stay_in(self, tmp_path):
        # No /embeddings route is registered. If the split leaked, respx would
        # fail the request rather than let it reach the network.
        route = respx.post("https://api.example/v1/chat/completions").mock(
            return_value=httpx.Response(200, json={
                "choices": [{"message": {"content": '{"summary":"s"}'}}],
                "usage": {"prompt_tokens": 11, "completion_tokens": 3},
            })
        )
        enc = _FakeEncoder()
        s = self._settings(tmp_path)
        p = SplitProvider(OpenAICompatibleProvider(s), LocalEmbeddingProvider(s, model=enc), s)
        assert await p.chat_json("sys", "usr") == {"summary": "s"}
        assert len((await p.embed(["one", "two"]))[0]) == 64
        assert route.called and enc.seen == ["one", "two"]
        u = p.usage.as_dict()
        assert u["prompt_tokens"] == 11 and u["embed_tokens"] == 0 and u["calls"] == 2
        await p.aclose()

    @respx.mock
    async def test_the_failover_chain_stays_visible_through_the_split(self, tmp_path):
        seen: list[str] = []
        respx.post("https://api.example/v1/chat/completions").mock(
            side_effect=TestTheModelChainIsNotOneModel._endpoint(
                {"works": TestTheModelChainIsNotOneModel._ok('{"summary":"s"}')}, seen)
        )
        s = self._settings(tmp_path, chat_model="gone", chat_model_fallbacks="works")
        p = SplitProvider(OpenAICompatibleProvider(s), LocalEmbeddingProvider(s, model=_FakeEncoder()), s)
        await p.chat_json("sys", "usr")
        assert p.chat_model_in_use == "works"
        assert p.chat_model_mix() == {"answered": {"works": 1}, "failed": {"gone": 1}}
        await p.aclose()

    def test_a_chat_only_provider_reports_an_empty_mix_rather_than_crashing(self, tmp_path):
        s = self._settings(tmp_path, use_mock_provider=True)
        p = get_provider(s)
        assert p.chat_model_mix() == {"answered": {}, "failed": {}}
        assert p.chat_model_in_use == s.chat_model

    def test_the_truncation_default_is_the_one_that_reproduced(self, tmp_path):
        # 512 tokens reproduced this project's own bge-m3 content vectors at a
        # minimum self-cosine of 0.9769; 1024 at 0.99995. The gap was
        # truncation of the longest documents, not a different encoder, so the
        # default has to sit on the side that reproduces -- and the measurement
        # has to stay next to it, or the next person will "optimise" it back.
        assert Settings(data_dir=tmp_path).local_embed_max_seq == 1024
        src = Path(facetmark.config.__file__).read_text(encoding="utf-8")
        assert "0.9769" in src

    def test_the_wrong_encoder_trap_is_written_down_where_it_is_opened(self):
        # A vector from another encoder is structurally valid, so nothing in
        # the code can catch it. The only defence is the reader.
        doc = LocalEmbeddingProvider.__doc__ or ""
        assert "cosine" in doc and "vec_intent" in doc


class TestJsonRecovery:
    @pytest.mark.parametrize("text", [
        '<think>Consider {"draft": true}</think>{"a": 1}',
        '<think>```json\n{"a": 0}\n```</think>```json\n{"a": 1}\n```',
        '  <THINK>Consider an unmatched {</THINK>\n{"a": 1}',
        '<think>first</think>\n<think>second {}</think>Here is the result: {"a": 1}',
    ])
    def test_inline_thinking_never_becomes_the_answer(self, text):
        assert parse_json_object(text) == {"a": 1}

    @pytest.mark.parametrize("text", [
        '<think>{"a": 0}</think>',
        '<think>```json\n{"a": 0}\n```',
    ])
    def test_thinking_without_a_final_answer_is_an_error(self, text):
        with pytest.raises(ProviderError):
            parse_json_object(text)

    def test_literal_thinking_tags_in_saved_content_are_preserved(self):
        text = '{"summary": "The <think>example</think> tag is described here."}'
        assert parse_json_object(text) == {"summary": "The <think>example</think> tag is described here."}

    @pytest.mark.parametrize("text", [
        '{"a": 1}',
        '```json\n{"a": 1}\n```',
        '```\n{"a": 1}\n```',
        'Sure! Here you go:\n{"a": 1}\nHope that helps.',
    ])
    def test_common_model_wrappers_are_unwrapped(self, text):
        assert parse_json_object(text) == {"a": 1}

    @pytest.mark.parametrize("text", ["", "no json here", "[1, 2, 3]"])
    def test_a_reply_with_no_object_is_an_error(self, text):
        with pytest.raises(ProviderError):
            parse_json_object(text)


# ---------------------------------------------------------------------------
# output coercion
# ---------------------------------------------------------------------------


class TestCoerce:
    def test_a_clean_reply_survives_intact(self):
        e = coerce({
            "summary": "A guide.", "key_points": ["p1", "p2"], "entities": ["Kubernetes"],
            "topics": ["devops"], "utility": "tutorial", "content_type": "docs",
            "intent_queries": ["how do i deploy", "rollback a bad release"],
        })
        assert e.utility == "tutorial" and e.content_type == "docs"
        assert e.entities == ["Kubernetes"]
        assert len(e.intent_queries) == 2

    def test_the_summary_is_capped_not_rejected(self):
        assert len(coerce({"summary": "x" * 500}).summary) == SUMMARY_MAX

    def test_translated_sentences_never_print_a_provider_object_as_prose(self):
        summary = ["预约后借阅。", {"internal": "metadata"}, "周二领取。"]
        assert coerce({"summary": summary}).summary == "预约后借阅。 周二领取。"

    def test_a_string_where_a_list_was_asked_for_is_split(self):
        e = coerce({"summary": "s", "topics": "python; kubernetes; devops"})
        assert e.topics == ["python", "kubernetes", "devops"]

    def test_objects_inside_a_list_are_reduced_to_their_name(self):
        e = coerce({"summary": "s",
                    "entities": [{"name": "Qdrant", "type": "product"}, {"text": "Milvus"}]})
        assert e.entities == ["Qdrant", "Milvus"]

    def test_a_freeform_enum_is_snapped_to_the_allowed_set(self):
        assert coerce({"summary": "s", "utility": "Tutorial/guide"}).utility == "tutorial"
        assert coerce({"summary": "s", "utility": "vibes"}).utility == "other"

    def test_alternative_key_names_are_accepted(self):
        e = coerce({"abstract": "s", "tags": ["a"], "questions": ["how do i do the thing"]})
        assert e.summary == "s" and e.topics == ["a"]
        assert e.intent_queries == ["how do i do the thing"]

    def test_duplicate_entities_are_collapsed_case_insensitively(self):
        e = coerce({"summary": "s", "entities": ["Redis", "redis", "REDIS", "Valkey"]})
        assert e.entities == ["Redis", "Valkey"]

    def test_entity_casing_is_preserved_because_the_user_will_type_it(self):
        e = coerce({"summary": "s", "entities": ["sqlite-vec", "FastAPI", "gRPC"]})
        assert e.entities == ["sqlite-vec", "FastAPI", "gRPC"]

    def test_query_count_is_capped_at_the_configured_budget(self):
        e = coerce({"summary": "s", "intent_queries": [f"query number {i}" for i in range(30)]},
                   max_queries=8)
        assert len(e.intent_queries) == 8

    def test_a_reply_with_neither_summary_nor_queries_is_a_failure(self):
        with pytest.raises(EnrichmentInvalid):
            coerce({"topics": ["a"]})

    def test_a_non_object_is_a_failure(self):
        with pytest.raises(EnrichmentInvalid):
            coerce(["not", "an", "object"])


# ---------------------------------------------------------------------------
# pipeline
# ---------------------------------------------------------------------------


class TestEnrichPipeline:
    async def test_a_first_pass_enriches_indexable_pages_with_source_text(self, loaded, mock_settings):
        rep = await enrich_all(loaded, settings=mock_settings)
        n = loaded.execute("SELECT COUNT(*) c FROM bookmark b JOIN content c ON c.bookmark_id=b.id "
                           "WHERE b.indexable=1 AND c.body_hash IS NOT NULL").fetchone()["c"]
        assert rep.enriched == n and rep.failed == 0
        assert rep.queries_generated == n * mock_settings.intent_generate_n
        row = loaded.execute("SELECT * FROM enrichment LIMIT 1").fetchone()
        assert row["summary"] and row["source_hash"] and row["model"] == "mock-chat"
        assert isinstance(jload(row["topics"], []), list)

    async def test_a_second_pass_costs_nothing(self, loaded, mock_settings):
        await enrich_all(loaded, settings=mock_settings)
        prov = MockProvider(mock_settings)
        rep = await enrich_all(loaded, provider=prov, settings=mock_settings)
        assert rep.considered == 0 and rep.enriched == 0
        assert prov.usage.calls == 0
        assert rep.skipped_unchanged > 0

    async def test_a_changed_body_re_enriches_only_that_page(self, loaded, mock_settings):
        await enrich_all(loaded, settings=mock_settings)
        bid = loaded.execute("SELECT id FROM bookmark ORDER BY id LIMIT 1").fetchone()["id"]
        store_body(loaded, bid, body="Something completely different now. " * 20)
        assert [t.bookmark_id for t in targets(loaded, require_body=True)] == [bid]
        prov = MockProvider(mock_settings)
        rep = await enrich_all(loaded, provider=prov, settings=mock_settings)
        assert rep.enriched == 1 and prov.usage.calls == 1

    async def test_force_re_enriches_regardless(self, loaded, mock_settings):
        await enrich_all(loaded, settings=mock_settings)
        rep = await enrich_all(loaded, settings=mock_settings, force=True)
        assert rep.enriched > 0

    async def test_a_privacy_excluded_page_never_reaches_a_model(self, loaded, mock_settings):
        bid = loaded.execute("SELECT id FROM bookmark ORDER BY id LIMIT 1").fetchone()["id"]
        loaded.execute("UPDATE bookmark SET privacy_skipped=1 WHERE id=?", (bid,))
        await enrich_all(loaded, settings=mock_settings)
        assert loaded.execute(
            "SELECT COUNT(*) c FROM enrichment WHERE bookmark_id=?", (bid,)
        ).fetchone()["c"] == 0

    async def test_pages_without_source_text_skip_chat_but_can_still_be_indexed(
        self, conn, mock_settings
    ):
        from tests.conftest import NETSCAPE_SAMPLE

        import_bookmarks(conn, content=NETSCAPE_SAMPLE)
        prov = MockProvider(mock_settings)
        rep = await enrich_all(conn, provider=prov, settings=mock_settings)
        assert rep.considered == rep.enriched == 0
        assert prov.usage.calls == 0
        assert (await embed_content(conn, settings=mock_settings)).content_written > 0

    async def test_the_basis_column_says_which_kind_of_summary_each_row_is(
        self, loaded, mock_settings
    ):
        """New summaries record the source even in a partially fetched library."""
        await enrich_all(loaded, settings=mock_settings)
        got = {
            (r["basis"], r["has_body"])
            for r in loaded.execute(
                "SELECT e.basis AS basis, c.body_hash IS NOT NULL AS has_body "
                "FROM enrichment e LEFT JOIN content c ON c.bookmark_id = e.bookmark_id"
            )
        }
        assert got == {("body", 1)}

    async def test_enrichment_text_reaches_both_lexical_indexes(self, loaded, mock_settings):
        await enrich_all(loaded, settings=mock_settings)
        row = loaded.execute("SELECT bookmark_id, summary FROM enrichment "
                             "WHERE summary != '' LIMIT 1").fetchone()
        word = next(w for w in row["summary"].split() if len(w) > 4)
        hits = loaded.execute("SELECT rowid FROM fts_seg WHERE fts_seg MATCH ?",
                              (f'"{word}"',)).fetchall()
        assert row["bookmark_id"] in {r["rowid"] for r in hits}

    async def test_a_failing_model_is_counted_not_raised(self, loaded, mock_settings):
        class Broken(Provider):
            name = "broken"

            async def chat_json(self, system, user):
                raise ProviderError("upstream is on fire")

            async def embed(self, texts):
                return []

        rep = await enrich_all(loaded, provider=Broken(mock_settings), settings=mock_settings)
        assert rep.failed == rep.considered and rep.enriched == 0
        assert rep.errors and "on fire" in rep.errors[0]

    async def test_a_reply_that_ran_out_of_room_is_retried_on_a_shorter_body(
        self, long_page, mock_settings
    ):
        """The failure mode a real 2,376-page run actually hit.

        The endpoint's per-slot context has to hold the prompt *and* the
        completion; a long page leaves too little for the reply and the object
        arrives cut in half. Halving the body is the only lever a client has,
        since it cannot see the server's slot size.
        """
        seen: list[int] = []

        class RunsOutOfRoom(Provider):
            name = "cramped"

            async def chat_json(self, system, user):
                # Count the body, not the prompt: the assertion should not move
                # every time the prompt template gains a line.
                seen.append(user.count("paragraph."))
                if seen[-1] > 500:
                    raise ProviderError(
                        'model did not return a JSON object: \'```json\\n{\\n "summary": "th\''
                    )
                return {"title": "Recovered title", "summary": "recovered", "intent_queries": ["q"]}

            async def embed(self, texts):
                return []

        s = mock_settings.model_copy(update={"body_truncate_chars": 8000})
        rep = await enrich_all(long_page, provider=RunsOutOfRoom(s), settings=s)
        assert rep.failed == 0 and rep.enriched == 1
        # Every page that needed the second call is counted, not just logged:
        # a climbing number means the budget is wrong for this endpoint.
        assert rep.rescued_by_shorter_body == 1
        assert len(seen) == 2 and seen[0] > 500 >= seen[1]

    async def test_the_shorter_retry_reports_both_failures_when_it_also_fails(
        self, long_page, mock_settings
    ):
        class AlwaysCut(Provider):
            name = "cut"

            async def chat_json(self, system, user):
                raise ProviderError(f"truncated at {len(user)}")

            async def embed(self, texts):
                return []

        s = mock_settings.model_copy(update={"body_truncate_chars": 4000})
        rep = await enrich_all(long_page, provider=AlwaysCut(s), settings=s)
        assert rep.failed == 1 and rep.rescued_by_shorter_body == 0
        assert "retry@2000" in rep.errors[0], rep.errors[0]

    async def test_missing_source_is_reported_without_calling_chat(self, conn, mock_settings):
        from tests.conftest import NETSCAPE_SAMPLE

        import_bookmarks(conn, content=NETSCAPE_SAMPLE)
        conn.commit()
        calls = 0

        class Broken(Provider):
            name = "broken"

            async def chat_json(self, system, user):
                nonlocal calls
                calls += 1
                raise ProviderError("nope")

            async def embed(self, texts):
                return []

        rep = await enrich_all(conn, provider=Broken(mock_settings), settings=mock_settings, report_missing_body=True)
        assert calls == 0 and rep.considered == rep.failed > 0
        assert "No source text available to summarize" in rep.errors[0]

    async def test_re_enriching_replaces_candidate_queries_wholesale(self, loaded, mock_settings):
        await enrich_all(loaded, settings=mock_settings)
        before = loaded.execute("SELECT COUNT(*) c FROM intent_query").fetchone()["c"]
        await enrich_all(loaded, settings=mock_settings, force=True)
        after = loaded.execute("SELECT COUNT(*) c FROM intent_query").fetchone()["c"]
        assert before == after > 0

    def test_the_title_only_hash_is_stable_and_distinct(self):
        assert title_only_hash("a", "u") == title_only_hash("a", "u")
        assert title_only_hash("a", "u") != title_only_hash("b", "u")


# ---------------------------------------------------------------------------
# vectors
# ---------------------------------------------------------------------------


class TestVectors:
    def test_the_embedded_text_leads_with_the_title(self):
        t = content_text(title="T", summary="S", topics=["a"], entities=["B"], body="body text")
        assert t.startswith("T\nS\n")
        assert "a · B" in t

    def test_embedded_text_includes_contextual_metadata_when_present(self):
        t = content_text(
            title="T", summary="S", topics=["a"], entities=["B"], body="body text",
            folder="Reading/DB", domain="postgres.org", content_type="docs", utility="reference",
        )
        assert t.startswith("T\nS\n")
        assert "folder: Reading/DB · domain: postgres.org · type: docs · utility: reference" in t

    async def test_content_vectors_are_written_once_per_bookmark(self, loaded, mock_settings):
        await enrich_all(loaded, settings=mock_settings)
        rep = await embed_content(loaded, settings=mock_settings)
        n = loaded.execute(
            "SELECT COUNT(*) c FROM bookmark WHERE indexable=1 AND privacy_skipped=0"
        ).fetchone()["c"]
        assert rep.content_written == n
        assert count_vectors(loaded)[0] == n

    async def test_a_second_embedding_pass_skips_what_exists(self, loaded, mock_settings):
        await enrich_all(loaded, settings=mock_settings)
        await embed_content(loaded, settings=mock_settings)
        prov = MockProvider(mock_settings)
        rep = await embed_content(loaded, provider=prov, settings=mock_settings)
        assert rep.content_written == 0 and prov.usage.calls == 0

    async def test_knn_finds_the_page_its_own_text_came_from(self, loaded, mock_settings):
        await enrich_all(loaded, settings=mock_settings)
        await embed_content(loaded, settings=mock_settings)
        prov = MockProvider(mock_settings)
        bid, title = loaded.execute(
            "SELECT b.id, b.title FROM bookmark b JOIN vec_content v ON v.bookmark_id=b.id LIMIT 1"
        ).fetchone()
        vec = (await prov.embed([title]))[0]
        assert knn_content(loaded, vec, 3)[0][0] == bid

    async def test_a_privacy_excluded_page_is_never_embedded(self, loaded, mock_settings):
        bid = loaded.execute("SELECT id FROM bookmark ORDER BY id LIMIT 1").fetchone()["id"]
        loaded.execute("UPDATE bookmark SET privacy_skipped=1 WHERE id=?", (bid,))
        await enrich_all(loaded, settings=mock_settings)
        await embed_content(loaded, settings=mock_settings)
        assert loaded.execute(
            "SELECT COUNT(*) c FROM vec_content WHERE bookmark_id=?", (bid,)
        ).fetchone()["c"] == 0

    async def test_a_model_or_dimension_change_is_refused_not_silently_mixed(
        self, loaded, mock_settings
    ):
        from facetmark.db import SchemaMismatch

        await embed_content(loaded, settings=mock_settings)
        with pytest.raises(SchemaMismatch):
            ensure_vec_tables(loaded, mock_settings.embed_dim, "some-other-model")
        with pytest.raises(SchemaMismatch):
            ensure_vec_tables(loaded, 999, mock_settings.embed_model)


class TestContentVectorFreshness:
    """A vector that exists is not the same as a vector that is right.

    The original rule -- embed the bookmarks that have no vector -- is correct
    exactly once. Index a library before its pages are fetched and every vector
    is a title-only embedding that no later pass will ever revisit: the body
    arrives, the summary arrives, and the thing search ranks on does not move.
    """

    @staticmethod
    def _blob(conn, bid: int) -> bytes:
        return conn.execute(
            "SELECT embedding FROM vec_content WHERE bookmark_id=?", (bid,)
        ).fetchone()[0]

    @staticmethod
    async def _titles_only(conn, settings):
        from tests.conftest import NETSCAPE_SAMPLE

        import_bookmarks(conn, content=NETSCAPE_SAMPLE)
        conn.commit()
        await embed_content(conn, settings=settings)
        return conn

    async def test_a_body_arriving_later_rebuilds_the_vector(self, conn, mock_settings):
        await self._titles_only(conn, mock_settings)
        bid = conn.execute("SELECT id FROM bookmark WHERE indexable=1 ORDER BY id").fetchone()["id"]
        before = self._blob(conn, bid)

        title, body = next(iter(PAGES.values()))
        conn.execute("UPDATE bookmark SET title=? WHERE id=?", (title, bid))
        store_body(conn, bid, body=body, title=title, extractor="trafilatura")
        conn.commit()

        rep = await embed_content(conn, settings=mock_settings)
        assert rep.content_written >= 1
        assert self._blob(conn, bid) != before

    async def test_enrichment_arriving_later_rebuilds_the_vector(self, loaded, mock_settings):
        await embed_content(loaded, settings=mock_settings)
        bid = loaded.execute("SELECT id FROM bookmark ORDER BY id LIMIT 1").fetchone()["id"]
        before = self._blob(loaded, bid)
        await enrich_all(loaded, settings=mock_settings)
        rep = await embed_content(loaded, settings=mock_settings)
        assert rep.content_written >= 1
        assert self._blob(loaded, bid) != before

    async def test_nothing_changed_means_nothing_is_re_embedded(self, loaded, mock_settings):
        await enrich_all(loaded, settings=mock_settings)
        await embed_content(loaded, settings=mock_settings)
        prov = MockProvider(mock_settings)
        rep = await embed_content(loaded, provider=prov, settings=mock_settings)
        assert rep.content_written == 0 and prov.usage.calls == 0
        assert rep.content_current == count_vectors(loaded)[0]

    async def test_a_vector_of_unknown_provenance_counts_as_stale(self, loaded, mock_settings):
        await enrich_all(loaded, settings=mock_settings)
        await embed_content(loaded, settings=mock_settings)
        loaded.execute("DELETE FROM vec_content_meta")
        loaded.commit()
        assert stale_content_count(loaded) == count_vectors(loaded)[0]

    async def test_a_provenance_row_without_its_vector_is_not_current(self, loaded, mock_settings):
        """The hand-repair we actually performed: `DELETE FROM vec_content`."""
        await enrich_all(loaded, settings=mock_settings)
        await embed_content(loaded, settings=mock_settings)
        n = count_vectors(loaded)[0]
        loaded.execute("DELETE FROM vec_content")
        loaded.commit()
        assert loaded.execute("SELECT COUNT(*) c FROM vec_content_meta").fetchone()["c"] == n
        rep = await embed_content(loaded, settings=mock_settings)
        assert rep.content_written == n

    async def test_changing_the_recipe_invalidates_every_vector(
        self, loaded, mock_settings, monkeypatch
    ):
        await enrich_all(loaded, settings=mock_settings)
        n = (await embed_content(loaded, settings=mock_settings)).content_written
        monkeypatch.setattr(vectors, "CONTENT_RECIPE", "99")
        assert stale_content_count(loaded) == n

    async def test_writing_a_vector_without_saying_what_it_encodes_drops_provenance(
        self, loaded, mock_settings
    ):
        await enrich_all(loaded, settings=mock_settings)
        await embed_content(loaded, settings=mock_settings)
        bid = loaded.execute("SELECT bookmark_id FROM vec_content LIMIT 1").fetchone()[0]
        upsert_content_vector(loaded, bid, [0.0] * (mock_settings.embed_dim - 1) + [1.0])
        assert loaded.execute(
            "SELECT COUNT(*) c FROM vec_content_meta WHERE bookmark_id=?", (bid,)
        ).fetchone()["c"] == 0
        assert stale_content_count(loaded) >= 1

    async def test_deleting_the_bookmark_takes_the_provenance_with_it(
        self, loaded, mock_settings
    ):
        await enrich_all(loaded, settings=mock_settings)
        await embed_content(loaded, settings=mock_settings)
        bid = loaded.execute("SELECT bookmark_id FROM vec_content LIMIT 1").fetchone()[0]
        loaded.execute("DELETE FROM bookmark WHERE id=?", (bid,))
        loaded.commit()
        assert loaded.execute(
            "SELECT COUNT(*) c FROM vec_content_meta WHERE bookmark_id=?", (bid,)
        ).fetchone()["c"] == 0

    async def test_force_re_embeds_even_what_is_current(self, loaded, mock_settings):
        await enrich_all(loaded, settings=mock_settings)
        n = (await embed_content(loaded, settings=mock_settings)).content_written
        rep = await embed_content(loaded, settings=mock_settings, force=True)
        assert rep.content_written == n and rep.content_current == 0

    async def test_the_library_report_names_the_stale_count(self, loaded, mock_settings):
        from facetmark import service

        await enrich_all(loaded, settings=mock_settings)
        await embed_content(loaded, settings=mock_settings)
        assert service.library_stats(loaded)["content_vectors_stale"] == 0
        loaded.execute("DELETE FROM vec_content_meta")
        loaded.commit()
        assert service.library_stats(loaded)["content_vectors_stale"] > 0


# ---------------------------------------------------------------------------
# the intent filter
# ---------------------------------------------------------------------------


class TestIntentFilter:
    @pytest.fixture
    async def enriched(self, loaded, mock_settings):
        await enrich_all(loaded, settings=mock_settings)
        await embed_content(loaded, settings=mock_settings)
        return loaded

    async def test_the_probe_uses_content_and_lexical_only(self, enriched, mock_settings):
        # If the probe consulted the intent facet it would be scoring a query
        # against itself. Assert it works before any intent vector exists.
        assert count_vectors(enriched)[1] == 0
        prov = MockProvider(mock_settings)
        bid, title = enriched.execute(
            "SELECT id, title FROM bookmark WHERE title!='' LIMIT 1").fetchone()
        vec = (await prov.embed([title]))[0]
        assert bid in probe(enriched, title, vec, top_k=10)

    async def test_no_more_than_keep_n_survive_per_bookmark(self, enriched, mock_settings):
        rep = await filter_intents(enriched, settings=mock_settings)
        assert rep.candidates > 0
        per = enriched.execute(
            "SELECT bookmark_id, SUM(kept) k FROM intent_query GROUP BY bookmark_id").fetchall()
        assert all(r["k"] <= mock_settings.intent_keep_n for r in per)
        assert rep.kept + rep.dropped == rep.candidates

    async def test_every_candidate_gets_a_recorded_probe_rank_or_an_honest_null(
        self, enriched, mock_settings
    ):
        await filter_intents(enriched, settings=mock_settings)
        rows = enriched.execute("SELECT kept, probe_rank FROM intent_query").fetchall()
        assert rows
        for r in rows:
            if r["kept"]:
                assert r["probe_rank"] is not None
                assert r["probe_rank"] <= mock_settings.intent_probe_top_k

    async def test_a_query_that_cannot_find_its_own_page_is_dropped(
        self, mock_settings
    ):
        # Needs a library larger than the probe depth; see the next test for
        # why, and for what the filter does when that is not true.
        db = await _big_library(mock_settings, n=80)
        bid = db.execute("SELECT id FROM bookmark ORDER BY id LIMIT 1").fetchone()["id"]
        db.executemany(
            "INSERT INTO intent_query(bookmark_id, text, kept, created_at) VALUES(?,?,0,0)",
            [(bid, "zzzz qqqq unrelated gibberish token"),
             (bid, "xxxx wwww nothing here at all"),
             (bid, "topic 0 filler subject 0")],       # this one should survive
        )
        await filter_intents(db, settings=mock_settings, ids=[bid])
        rows = db.execute(
            "SELECT text, kept, probe_rank FROM intent_query WHERE bookmark_id=?", (bid,)
        ).fetchall()
        kept = {r["text"] for r in rows if r["kept"]}
        assert "zzzz qqqq unrelated gibberish token" not in kept
        assert "xxxx wwww nothing here at all" not in kept
        assert "topic 0 filler subject 0" in kept

    async def test_on_a_library_smaller_than_the_probe_depth_nothing_can_be_rejected(
        self, enriched, mock_settings
    ):
        # Documented degeneracy, asserted so it cannot regress into a surprise:
        # a KNN index has no distance floor, so in a three-document library
        # every query "finds" every document.
        n_docs = enriched.execute("SELECT COUNT(*) c FROM vec_content").fetchone()["c"]
        assert n_docs < mock_settings.intent_probe_top_k * 3
        bid = enriched.execute("SELECT id FROM bookmark LIMIT 1").fetchone()["id"]
        enriched.execute("DELETE FROM intent_query WHERE bookmark_id=?", (bid,))
        enriched.execute(
            "INSERT INTO intent_query(bookmark_id, text, kept, created_at) VALUES(?,?,0,0)",
            (bid, "zzzz qqqq unrelated gibberish token"))
        await filter_intents(enriched, settings=mock_settings, ids=[bid])
        assert enriched.execute(
            "SELECT kept FROM intent_query WHERE bookmark_id=?", (bid,)).fetchone()["kept"] == 1

    async def test_keep_n_is_a_hyperparameter_the_ablation_can_sweep(
        self, enriched, mock_settings
    ):
        counts = {}
        for n in (2, 4, 6):
            rep = await filter_intents(enriched, settings=mock_settings, keep_n=n)
            counts[n] = rep.kept
        assert counts[2] <= counts[4] <= counts[6]
        assert counts[2] < counts[6]

    async def test_only_survivors_get_vectors(self, enriched, mock_settings):
        await filter_intents(enriched, settings=mock_settings)
        await embed_intents(enriched, settings=mock_settings)
        kept = enriched.execute("SELECT COUNT(*) c FROM intent_query WHERE kept=1").fetchone()["c"]
        assert count_vectors(enriched)[1] == kept

    async def test_re_filtering_more_strictly_removes_the_now_rejected_vectors(
        self, enriched, mock_settings
    ):
        await filter_intents(enriched, settings=mock_settings, keep_n=6)
        await embed_intents(enriched, settings=mock_settings)
        wide = count_vectors(enriched)[1]
        await filter_intents(enriched, settings=mock_settings, keep_n=2)
        narrow = count_vectors(enriched)[1]
        assert narrow < wide
        assert narrow == enriched.execute(
            "SELECT COUNT(*) c FROM intent_query WHERE kept=1").fetchone()["c"]

    async def test_the_report_explains_where_the_candidates_went(
        self, enriched, mock_settings
    ):
        rep = (await filter_intents(enriched, settings=mock_settings)).as_dict()
        assert sum(rep["rank_histogram"].values()) == rep["candidates"]
        assert 0.0 <= rep["keep_rate"] <= 1.0

    async def test_filtering_an_empty_table_is_not_an_error(self, conn, mock_settings):
        rep = await filter_intents(conn, settings=mock_settings)
        assert rep.candidates == 0 and rep.kept == 0


class TestTheProbeIsBoughtOnce:
    """The cost of an index run should track the change, not the library.

    Probing is a model call per candidate; selecting the best `keep_n` of them
    is a sort over numbers already in the file. Conflating the two made adding
    twenty bookmarks to a 2,376-page library re-embed all ~19,000 candidates.
    """

    @pytest.fixture
    async def scored(self, loaded, mock_settings):
        await enrich_all(loaded, settings=mock_settings)
        await embed_content(loaded, settings=mock_settings)
        await filter_intents(loaded, settings=mock_settings)
        return loaded

    async def test_a_second_run_over_the_same_library_buys_nothing(
        self, scored, mock_settings
    ):
        prov = MockProvider(mock_settings)
        rep = await filter_intents(scored, provider=prov, settings=mock_settings)
        assert rep.candidates > 0
        assert rep.probed == 0
        assert rep.already_scored == rep.candidates
        assert prov.usage.calls == 0

    async def test_only_the_candidates_that_arrived_since_are_probed(
        self, scored, mock_settings
    ):
        bid = scored.execute("SELECT id FROM bookmark LIMIT 1").fetchone()["id"]
        scored.executemany(
            "INSERT INTO intent_query(bookmark_id, text, kept, created_at) VALUES(?,?,0,0)",
            [(bid, "a query nobody has scored yet"),
             (bid, "another one that just arrived")],
        )
        scored.commit()
        before = scored.execute("SELECT COUNT(*) c FROM intent_query").fetchone()["c"]
        rep = await filter_intents(scored, settings=mock_settings)
        assert rep.probed == 2
        assert rep.candidates == before
        assert rep.already_scored == before - 2

    async def test_force_pays_for_the_whole_library_again(self, scored, mock_settings):
        # Not paranoia: a query that retrieved its own page out of 2,000
        # competitors can lose against 20,000, so the rank does go stale.
        rep = await filter_intents(scored, settings=mock_settings, force=True)
        assert rep.probed == rep.candidates > 0
        assert rep.already_scored == 0

    async def test_a_bookmark_named_outright_is_still_only_probed_once(
        self, scored, mock_settings
    ):
        """`ids` says where to look; `force` says whether to redo. Orthogonal."""
        bid = scored.execute("SELECT bookmark_id FROM enrichment ORDER BY bookmark_id LIMIT 1").fetchone()[0]
        rep = await filter_intents(scored, settings=mock_settings, ids=[bid])
        assert rep.bookmarks == 1
        assert rep.probed == 0
        forced = await filter_intents(scored, settings=mock_settings, ids=[bid], force=True)
        assert forced.probed == forced.candidates > 0

    async def test_re_deciding_keep_n_costs_nothing(self, scored, mock_settings):
        prov = MockProvider(mock_settings)
        wide = await filter_intents(scored, provider=prov, settings=mock_settings, keep_n=6)
        narrow = await filter_intents(scored, provider=prov, settings=mock_settings, keep_n=2)
        assert narrow.kept < wide.kept
        assert prov.usage.calls == 0

    async def test_widening_keep_n_leaves_the_new_survivors_for_the_embed_step(
        self, scored, mock_settings
    ):
        # The filter can only store vectors it happens to hold. Candidates
        # promoted from a rank recorded on an earlier run were never embedded
        # here, so `embed_intents` -- which runs next in `index_all` -- buys
        # them. The invariant that matters is the one after both steps.
        await filter_intents(scored, settings=mock_settings, keep_n=2)
        await embed_intents(scored, settings=mock_settings)
        await filter_intents(scored, settings=mock_settings, keep_n=6)
        out = await embed_intents(scored, settings=mock_settings)
        assert out.intent_written > 0
        kept = scored.execute("SELECT COUNT(*) c FROM intent_query WHERE kept=1").fetchone()["c"]
        assert count_vectors(scored)[1] == kept

    async def test_an_unprobed_candidate_is_not_silently_treated_as_rejected(
        self, scored, mock_settings
    ):
        # kept=0 with a NULL rank is what both a rejection and an omission look
        # like. If the marker were ignored the new row would keep its default 0
        # and never be looked at again.
        bid = scored.execute("SELECT id FROM bookmark LIMIT 1").fetchone()["id"]
        scored.execute("DELETE FROM intent_query WHERE bookmark_id=?", (bid,))
        scored.execute(
            "INSERT INTO intent_query(bookmark_id, text, kept, created_at) VALUES(?,?,0,0)",
            (bid, scored.execute(
                "SELECT title FROM bookmark WHERE id=?", (bid,)).fetchone()["title"]),
        )
        scored.commit()
        await filter_intents(scored, settings=mock_settings)
        row = scored.execute(
            "SELECT kept, scored_at FROM intent_query WHERE bookmark_id=?", (bid,)
        ).fetchone()
        assert row["scored_at"] is not None
        assert row["kept"] == 1


# ---------------------------------------------------------------------------
# lexical facet + fusion (used by the probe, exercised again in P4)
# ---------------------------------------------------------------------------


class TestLexicalFacet:
    def test_a_two_character_cjk_query_is_answered_by_the_segmented_path_only(self, conn):
        from facetmark.text import sync_fts

        conn.execute(
            "INSERT INTO bookmark(id, url, url_norm, url_hash, title, created_at, updated_at) "
            "VALUES(1,'u','u','h','效率工具与提示词', 0, 0)")
        sync_fts(conn, 1, title="效率工具与提示词", body="一些关于效率工具的讨论")
        lists = lexical_lists(conn, "工具")
        assert lists.get("lex_seg") == [1]
        assert "lex_tri" not in lists          # trigram cannot see a 2-char query

    def test_a_three_character_cjk_query_is_answered_by_both(self, conn):
        from facetmark.text import sync_fts

        conn.execute(
            "INSERT INTO bookmark(id, url, url_norm, url_hash, title, created_at, updated_at) "
            "VALUES(1,'u','u','h','提示词工程', 0, 0)")
        sync_fts(conn, 1, title="提示词工程", body="提示词的写法")
        lists = lexical_lists(conn, "提示词")
        assert lists.get("lex_seg") == [1] and lists.get("lex_tri") == [1]

    def test_an_unmatched_query_yields_no_lists_rather_than_raising(self, conn):
        assert lexical_lists(conn, "nothingmatchesthis") == {}

    def test_punctuation_only_input_is_survivable(self, conn):
        assert lexical_lists(conn, "??? *** ^^^") == {}


class TestRRF:
    def test_a_document_ranked_by_two_facets_beats_one_ranked_higher_by_one(self):
        fused = rrf({"a": [10, 20], "b": [20, 30]})
        assert fused[0].doc_id == 20
        assert fused[0].facets == ["a", "b"]

    def test_the_score_matches_the_definition(self):
        fused = rrf({"a": [7]}, k=60)
        assert math.isclose(fused[0].score, 1 / 61)

    def test_duplicates_inside_one_list_do_not_double_count(self):
        assert math.isclose(rrf({"a": [5, 5, 5]})[0].score, 1 / 61)

    def test_a_zero_weight_facet_is_excluded_entirely(self):
        fused = rrf({"a": [1], "b": [2]}, weights={"b": 0.0})
        assert [f.doc_id for f in fused] == [1]

    def test_contributions_are_reported_so_a_result_can_explain_itself(self):
        f = rrf({"content": [3], "lex_seg": [3]})[0]
        assert set(f.contributions) == {"content", "lex_seg"}
        assert math.isclose(sum(f.contributions.values()), f.score)

    def test_empty_input_is_an_empty_ranking(self):
        assert rrf({}) == [] and rrf({"a": []}) == []


class TestTheFilterKeepsTheVectorsItPaidFor:
    """Probing and storing are the same embedding, so buy it once.

    `filter_intents` embeds every candidate to probe with; `embed_intents` used
    to embed the survivors all over again. Same text, same model, twice the
    bill -- on a real library that is thousands of redundant calls against a
    metered endpoint.
    """

    @pytest.fixture
    async def filtered(self, loaded, mock_settings):
        await enrich_all(loaded, settings=mock_settings)
        await embed_content(loaded, settings=mock_settings)
        return loaded, await filter_intents(loaded, settings=mock_settings)

    async def test_survivors_come_out_of_the_filter_already_embedded(self, filtered):
        conn, rep = filtered
        assert rep.kept > 0
        missing = conn.execute(
            "SELECT COUNT(*) c FROM intent_query q WHERE q.kept=1 "
            "AND q.id NOT IN (SELECT intent_id FROM vec_intent)"
        ).fetchone()["c"]
        assert missing == 0
        assert rep.vectors_written == rep.kept

    async def test_the_dropped_ones_are_not_paid_for(self, filtered):
        conn, rep = filtered
        assert rep.dropped > 0
        stray = conn.execute(
            "SELECT COUNT(*) c FROM vec_intent WHERE intent_id IN "
            "(SELECT id FROM intent_query WHERE kept=0)"
        ).fetchone()["c"]
        assert stray == 0

    async def test_the_embed_step_after_it_makes_no_calls(self, filtered, mock_settings):
        conn, rep = filtered
        prov = MockProvider(mock_settings)
        before = dict(prov.usage.as_dict())
        out = await embed_intents(conn, provider=prov, settings=mock_settings)
        assert out.intent_written == 0
        assert prov.usage.as_dict() == before

    async def test_a_forced_re_embed_still_works(self, filtered, mock_settings):
        conn, rep = filtered
        out = await embed_intents(conn, settings=mock_settings, force=True)
        assert out.intent_written == rep.kept

    async def test_the_stored_vector_is_the_one_that_was_probed_with(
        self, filtered, mock_settings
    ):
        conn, _rep = filtered
        row = conn.execute(
            "SELECT id, text FROM intent_query WHERE kept=1 ORDER BY id LIMIT 1"
        ).fetchone()
        prov = MockProvider(mock_settings)
        expected = (await prov.embed([row["text"]]))[0]
        stored = conn.execute(
            "SELECT embedding FROM vec_intent WHERE intent_id=?", (row["id"],)
        ).fetchone()["embedding"]
        import struct
        got = list(struct.unpack(f"{len(stored) // 4}f", stored))
        norm = sum(v * v for v in expected) ** 0.5
        assert got == pytest.approx([v / norm for v in expected], abs=1e-6)


class TestFullIndexingPass:
    async def test_the_documented_order_runs_end_to_end_offline(self, loaded, mock_settings):
        e = await enrich_all(loaded, settings=mock_settings)
        c = await embed_content(loaded, settings=mock_settings)
        f = await filter_intents(loaded, settings=mock_settings)
        i = await embed_intents(loaded, settings=mock_settings)
        assert c.content_written >= e.enriched > 0
        assert f.candidates == e.queries_generated
        # The filter already stored the vectors it probed with, so the embed
        # step that follows it has nothing left to buy.
        assert f.vectors_written == f.kept
        assert i.intent_written == 0
        n_content, n_intent = count_vectors(loaded)
        assert n_content == c.content_written and n_intent == f.kept

    async def test_it_is_fully_idempotent(self, loaded, mock_settings):
        for _ in range(2):
            await enrich_all(loaded, settings=mock_settings)
            await embed_content(loaded, settings=mock_settings)
            await filter_intents(loaded, settings=mock_settings)
            await embed_intents(loaded, settings=mock_settings)
        prov = MockProvider(mock_settings)
        assert (await enrich_all(loaded, provider=prov, settings=mock_settings)).enriched == 0
        assert (await embed_content(loaded, provider=prov,
                                    settings=mock_settings)).content_written == 0
        assert prov.usage.calls == 0

    async def test_it_runs_on_an_empty_library_without_complaint(self, mock_settings):
        empty = open_db(":memory:")
        assert (await enrich_all(empty, settings=mock_settings)).considered == 0
        assert (await embed_content(empty, settings=mock_settings)).content_written == 0
        assert (await filter_intents(empty, settings=mock_settings)).candidates == 0
