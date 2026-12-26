from fastapi.testclient import TestClient

from supportdesk.database import Database
from supportdesk.main import create_app
from supportdesk.models import Source
from supportdesk.provider import GeneratedReply
from supportdesk.retrieval import DIMENSIONS, MODEL, Retriever, fuse

RECEIPTS = "I need receipts for bookkeeping"


class InvoiceEmbedder:
    def __init__(self):
        self.encoded = []

    @staticmethod
    def vector(dimension):
        vector = [0.0] * DIMENSIONS
        vector[dimension] = 1.0
        return vector

    def query_embed(self, ticket):
        yield self.vector(0 if ticket == RECEIPTS else 2)

    def passage_embed(self, texts):
        for text in texts:
            self.encoded.append(text)
            yield self.vector(0 if "Download PDF" in text else 1)


def test_rank_fusion_combines_signals_limits_results_and_breaks_ties():
    def source(id):
        return Source(id=id, title="Policy", section="Section", text="Passage")

    ranked = fuse([source(2), source(3), source(4), source(7)], [source(1), source(3), source(5), source(8)])
    assert [(item.id, item.retrieval) for item in ranked] == [
        (3, "both"), (1, "semantic"), (2, "keyword"), (4, "keyword"), (5, "semantic"),
    ]


def test_semantic_filter_and_persistent_cache_after_replacement(tmp_path):
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    first_embedder = InvoiceEmbedder()
    search = Retriever(database, "hybrid", embedder=first_embedder)
    assert database.search(RECEIPTS) == []
    sources = search.search(RECEIPTS)
    assert [(source.title, source.retrieval) for source in sources] == [("Invoice guide", "semantic")]
    assert len(first_embedder.encoded) == 8

    second_embedder = InvoiceEmbedder()
    search = Retriever(Database(database.path), "hybrid", embedder=second_embedder)
    assert search.search(RECEIPTS) == sources
    assert second_embedder.encoded == []

    document = next(item for item in database.list_documents() if item["title"] == "Invoice guide")
    database.write_document("new.md", "Invoice guide", [("Updates", "Use the billing contact.")], document["id"])
    assert search.search(RECEIPTS) == []
    assert second_embedder.encoded == ["Invoice guide\nUpdates\nUse the billing contact."]
    with database.connect() as connection:
        assert connection.execute(
            "SELECT vector FROM passage_embeddings WHERE passage_id = ? AND model = ?",
            (sources[0].id, MODEL),
        ).fetchone() is None


def test_preview_and_draft_share_results_without_calling_provider_in_preview(tmp_path, monkeypatch):
    calls = []

    class Provider:
        def generate(self, ticket, sources):
            calls.append((ticket, [source.model_dump() for source in sources]))
            return GeneratedReply(status="draft_ready", draft="Open Billing to download your invoice.",
                                  reason="", source_ids=[sources[0].id])

    monkeypatch.setattr(Retriever, "embedder", InvoiceEmbedder())
    app = create_app(tmp_path / "test.sqlite3", Provider(), retrieval_mode="hybrid")
    with TestClient(app) as client:
        assert client.get("/api/config").json()["retrieval_mode"] == "hybrid"
        query = {"ticket": RECEIPTS}
        preview = client.post("/api/policies/search", json=query)
        assert preview.status_code == 200
        assert preview.json()["sources"][0]["retrieval"] == "semantic"
        assert calls == []
        draft = client.post("/api/drafts/generate", json=query).json()
        assert calls == [(RECEIPTS, preview.json()["sources"])]
        assert draft["sources"] == preview.json()["sources"]
        saved = client.put(f'/api/drafts/{draft["id"]}', json={"draft": "Edited reply"}).json()
        assert saved["sources"] == client.get("/api/drafts").json()[0]["sources"]


def test_model_error_keeps_manual_reply_available(tmp_path, monkeypatch):
    class BrokenEmbedder:
        def query_embed(self, _ticket):
            raise OSError("Model unavailable")

    monkeypatch.setattr(Retriever, "embedder", BrokenEmbedder())
    app = create_app(tmp_path / "test.sqlite3", retrieval_mode="hybrid")
    with TestClient(app) as client:
        payload = {"ticket": "Annual renewal refunds"}
        for path in ("/api/policies/search", "/api/drafts/generate"):
            response = client.post(path, json=payload)
            assert response.status_code == 503
            assert "local embedding model" in response.json()["detail"]
        manual = client.post("/api/drafts/manual", json=payload)
        assert manual.status_code == 200
        assert manual.json()["sources"][0]["retrieval"] == "keyword"
