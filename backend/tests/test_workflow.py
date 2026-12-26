import httpx
import pytest
from fastapi.testclient import TestClient

from supportdesk.main import create_app
from supportdesk.provider import DemoProvider, GeneratedReply, GroqProvider, ProviderError, SAMPLES

ANNUAL = SAMPLES["annual"]["ticket"]


class FakeProvider:
    def __init__(self, mode="valid"):
        self.mode = mode
        self.calls = []

    def generate(self, ticket, sources):
        self.calls.append((ticket, sources))
        if self.mode == "failure":
            raise ProviderError("Provider unavailable. Try again or write a reply manually.")
        return GeneratedReply(
            status="draft_ready",
            draft="We can help with your refund request.",
            reason="",
            source_ids=[99999 if self.mode == "invalid" else sources[0].id],
        )


@pytest.fixture
def demo(tmp_path):
    with TestClient(create_app(tmp_path / "demo.sqlite3", DemoProvider(), retrieval_mode="keyword")) as client:
        yield client


def test_demo_annual_refund_and_snapshots(demo):
    result = demo.post("/api/drafts/generate", json={"ticket": ANNUAL})
    assert result.status_code == 200
    reply = result.json()
    assert reply["status"] == "draft_ready"
    assert "14 calendar days" in reply["draft"]
    assert reply["sources"][0]["section"] == "Annual renewals"
    assert demo.get("/api/drafts").json() == []

    edited = "Thanks for contacting us about your annual renewal."
    saved = demo.put(f'/api/drafts/{reply["id"]}', json={"draft": edited})
    assert saved.json()["saved"]
    assert demo.get("/api/drafts").json()[0]["draft"] == edited

    document = next(item for item in demo.get("/api/documents").json()
                    if item["filename"] == "subscription-refunds.md")
    sample = demo.get("/api/samples/monthly-only").content
    replaced = demo.put(f'/api/documents/{document["id"]}', files={"file": ("monthly-only.md", sample)})
    assert replaced.status_code == 200
    second = demo.post("/api/drafts/generate", json={"ticket": ANNUAL}).json()
    assert second["status"] == "manual_review"
    assert second["draft"] == ""
    assert second["sources"]
    assert all(source["section"] != "Annual renewals" for source in second["sources"])

    reopened = demo.get(f'/api/drafts/{reply["id"]}').json()
    assert reopened["draft"] == edited
    assert reopened["sources"] == reply["sources"]


def test_search_indexes_upload_and_replace(tmp_path):
    provider = FakeProvider()
    with TestClient(create_app(tmp_path / "search.sqlite3", provider, retrieval_mode="keyword")) as client:
        upload = client.post("/api/documents", files={"file": ("guide.md", b"# Add-ons\n\n## Router\nKitesurf telemetry")})
        assert upload.status_code == 201
        document_id = upload.json()["id"]
        reply = client.post("/api/drafts/generate", json={"ticket": 'How does "kitesurf" telemetry work?'}).json()
        assert reply["sources"][0]["section"] == "Router"
        assert reply["sources"][0]["title"] == "Add-ons"

        updated = client.put(f"/api/documents/{document_id}", files={"file": ("new.txt", b"Glaciology sensor packaging")})
        assert updated.status_code == 200
        assert client.post("/api/drafts/generate", json={"ticket": "kitesurf telemetry"}).json()["status"] == "manual_review"
        assert len(provider.calls) == 1
        refreshed = client.post("/api/drafts/generate", json={"ticket": "Glaciology sensor"}).json()
        assert refreshed["sources"][0]["text"] == "Glaciology sensor packaging"
        assert refreshed["sources"][0]["id"] != reply["sources"][0]["id"]


def test_uncovered_ticket_skips_provider(tmp_path):
    provider = FakeProvider()
    with TestClient(create_app(tmp_path / "uncovered.sqlite3", provider, retrieval_mode="keyword")) as client:
        response = client.post("/api/drafts/generate", json={"ticket": SAMPLES["uncovered"]["ticket"]})
        assert response.json()["status"] == "manual_review"
        assert response.json()["sources"] == []
        assert provider.calls == []


@pytest.mark.parametrize("mode, expected", [("invalid", "invalid citation"), ("failure", "Provider unavailable")])
def test_provider_errors_preserve_manual_review_path(tmp_path, mode, expected):
    provider = FakeProvider(mode)
    with TestClient(create_app(tmp_path / "errors.sqlite3", provider, retrieval_mode="keyword")) as client:
        response = client.post("/api/drafts/generate", json={"ticket": ANNUAL})
        assert response.status_code == 502
        assert expected in response.json()["detail"]
        assert client.get("/api/drafts").json() == []

        manual = client.post("/api/drafts/manual", json={"ticket": ANNUAL}).json()
        assert manual["ticket"] == ANNUAL
        assert manual["status"] == "manual_review"
        assert manual["sources"]
        assert client.put(f'/api/drafts/{manual["id"]}', json={"draft": "Manual reply"}).status_code == 200
        assert len(provider.calls) == 1


@pytest.mark.parametrize("filename, payload, expected", [
    ("policy.pdf", b"Text", 400),
    ("policy.md", b"# Only a heading\n", 400),
    ("policy.txt", b"\xff", 400),
    ("policy.txt", b"a" * (256 * 1024 + 1), 413),
])
def test_rejected_uploads(demo, filename, payload, expected):
    response = demo.post("/api/documents", files={"file": (filename, payload)})
    assert response.status_code == expected
    assert len(demo.get("/api/documents").json()) == 5


def test_groq_request_and_schema(tmp_path, monkeypatch):
    def fake_post(url, *, json, headers, timeout):
        assert url == "https://api.groq.com/openai/v1/chat/completions"
        assert headers["Authorization"] == "Bearer test-key"
        assert json["model"] == "openai/gpt-oss-120b"
        assert json["response_format"]["json_schema"]["strict"]
        assert ANNUAL in json["messages"][1]["content"]
        return httpx.Response(
            200, request=httpx.Request("POST", url),
            json={"choices": [{"message": {"content": '{"status":"manual_review","draft":"","reason":"Check policy","source_ids":[]}'}}]},
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    with TestClient(create_app(tmp_path / "groq.sqlite3", GroqProvider("test-key", "openai/gpt-oss-120b"), retrieval_mode="keyword")) as client:
        reply = client.post("/api/drafts/generate", json={"ticket": ANNUAL}).json()
        assert reply["status"] == "manual_review"
        assert reply["reason"] == "Check policy"
        assert reply["sources"]
