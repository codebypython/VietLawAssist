
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Event, get_ident

import pytest

from research.v3.unified.retrieval_parallel import SpeculativeAcademic, fingerprint


class Academic:
    def __init__(self):
        self.started = Event()
        self.release = Event()
        self.calls = []

    def search(self, query, *, limit):
        self.calls.append((query, limit, get_ident()))
        self.started.set()
        if query == "blocked":
            assert self.release.wait(3)
        elif query == "failed":
            raise ValueError("source unavailable")
        return [{"doc_id": query}]


def test_uses_independent_thread_before_gated_search_and_consumes_one_result():
    source = Academic()
    main = get_ident()
    with ThreadPoolExecutor(max_workers=1) as pool:
        lookup = SpeculativeAcademic(source, pool, capacity=1)
        with lookup.prefetch("blocked", eligible=True):
            try:
                assert source.started.wait(3)
                assert source.calls == [("blocked", 5, source.calls[0][2])]
                assert source.calls[0][2] != main
            finally:
                source.release.set()
            assert lookup.search("blocked", limit=5) == [{"doc_id": "blocked"}]
        assert len(source.calls) == 1


def test_gated_and_unused_failed_prefetch_preserves_main_control_flow():
    source = Academic()
    with ThreadPoolExecutor(max_workers=1) as pool:
        lookup = SpeculativeAcademic(source, pool, capacity=1)
        with lookup.prefetch("blocked", eligible=False):
            assert not source.started.is_set()
        with lookup.prefetch("failed", eligible=True):
            assert source.started.wait(3)
        with lookup.prefetch("failed", eligible=True):
            with pytest.raises(ValueError, match="source unavailable"):
                lookup.search("failed", limit=5)


def test_busy_pool_falls_back_without_queueing_an_unused_lookahead():
    source = Academic()
    origin = get_ident()
    with ThreadPoolExecutor(max_workers=1) as pool:
        lookup = SpeculativeAcademic(source, pool, capacity=1)
        try:
            with lookup.prefetch("blocked", eligible=True):
                assert source.started.wait(3)
            with lookup.prefetch("new", eligible=True):
                assert lookup.search("new", limit=5) == [{"doc_id": "new"}]
            assert source.calls[1] == ("new", 5, origin)
        finally:
            source.release.set()


def test_request_context_does_not_share_results_between_inflight_calls():
    source = Academic()
    with ThreadPoolExecutor(max_workers=2) as search_pool, ThreadPoolExecutor(max_workers=2) as requests:
        adapter = SpeculativeAcademic(source, search_pool, capacity=2)

        def run(query):
            with adapter.prefetch(query, eligible=True):
                return adapter.search(query, limit=5)

        first = requests.submit(run, "blocked")
        try:
            assert source.started.wait(3)
            assert requests.submit(run, "next").result(timeout=3) == [{"doc_id": "next"}]
        finally:
            source.release.set()
        assert first.result(timeout=3) == [{"doc_id": "blocked"}]
    assert sorted(c[0] for c in source.calls) == ["blocked", "next"]


def test_fingerprint_preserves_source_order_citation_scope_and_exact_text():
    class Bundle:
        def __init__(self, ids, *, delay=1, clause=2, passage="Nội dung"):
            self.values = dict(
                evidence=[{"doc_id": item} for item in ids],
                formatted_context=passage, abstain={"as_of": date(2026, 12, 14).isoformat()},
                telemetry=dict(latency_ms={"total": delay}, resolved_explicit_refs=[{"clause_number": clause}]),
            )

        def model_dump(self, *, mode):
            from copy import deepcopy
            return deepcopy(self.values)

    former = fingerprint(Bundle(["x", "y"]))
    assert former == fingerprint(Bundle(["x", "y"], delay=5))
    assert former != fingerprint(Bundle(["y", "x"]))
    assert former != fingerprint(Bundle(["x", "y"], clause=3))
    assert former != fingerprint(Bundle(["x", "y"], passage="Thay đổi"))
