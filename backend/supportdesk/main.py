import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, cast

from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from .database import Database, parse_document
from .models import DraftWork, SaveDraft, Ticket
from .provider import DemoProvider, GroqProvider, Provider, ProviderError, SAMPLES
from .retrieval import Mode, RetrievalError, Retriever

MAX_UPLOAD = 256 * 1024
DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def create_app(
    database_path: Path | None = None,
    provider: Provider | None = None,
    *,
    retrieval_mode: Mode | None = None,
):
    load_dotenv()
    db = Database(database_path or Path(os.getenv("SUPPORTDESK_DB", "data/supportdesk.sqlite3")))
    mode = retrieval_mode or cast(Mode, os.getenv("RETRIEVAL_MODE", "keyword"))
    retriever = Retriever(db, mode)
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if provider is None:
        provider = GroqProvider(api_key, os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")) if api_key else DemoProvider()

    @asynccontextmanager
    async def lifespan(_app):
        db.initialize()
        yield

    app = FastAPI(title="SupportDesk Copilot", lifespan=lifespan)

    @app.get("/api/config")
    def config():
        return {
            "mode": "demo" if isinstance(provider, DemoProvider) else "groq",
            "retrieval_mode": retriever.mode,
            "samples": SAMPLES,
        }

    @app.get("/api/samples/monthly-only", response_class=PlainTextResponse)
    def monthly_sample():
        text = ("# Subscription refunds\n\n## Monthly subscriptions\n"
                "Monthly subscription payments are non-refundable after the billing period begins. "
                "Customers can cancel before their next billing date to prevent future charges.\n")
        return PlainTextResponse(text, headers={
            "Content-Disposition": 'attachment; filename="monthly-only.md"',
        })

    @app.get("/api/documents")
    def documents():
        return db.list_documents()

    @app.get("/api/documents/{document_id}")
    def document(document_id: int):
        item = db.document(document_id)
        if item is None:
            raise HTTPException(404, "Policy document not found.")
        return item

    async def upload(file: UploadFile, document_id: int | None = None):
        name = Path((file.filename or "").replace("\\", "/")).name
        if len(name) > 255 or Path(name).suffix.lower() not in {".txt", ".md"}:
            raise HTTPException(400, "Upload a Markdown (.md) or plain-text (.txt) file.")
        raw = await file.read(MAX_UPLOAD + 1)
        if len(raw) > MAX_UPLOAD:
            raise HTTPException(413, "Policy files must be 256 KiB or smaller.")
        try:
            content = raw.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise HTTPException(400, "Save the policy file as UTF-8 and upload it again.") from error
        title, passages = parse_document(name, content)
        if not passages or "\x00" in content:
            raise HTTPException(400, "The file must contain readable policy text.")
        result = await run_in_threadpool(db.write_document, name, title, passages, document_id)
        if result is None:
            raise HTTPException(404, "Policy document not found.")
        return await run_in_threadpool(document, result)

    @app.post("/api/documents", status_code=201)
    async def create_document(file: Annotated[UploadFile, File()]):
        return await upload(file)

    @app.put("/api/documents/{document_id}")
    async def replace_document(document_id: int, file: Annotated[UploadFile, File()]):
        return await upload(file, document_id)

    def record(work: DraftWork):
        return db.get_draft(db.record_draft(work))

    def retrieve(ticket: str):
        try:
            return retriever.search(ticket)
        except RetrievalError as error:
            raise HTTPException(503, str(error)) from error

    @app.post("/api/policies/search")
    def search_policies(ticket: Ticket):
        return {"sources": retrieve(ticket.ticket)}

    @app.post("/api/drafts/generate")
    def generate(ticket: Ticket):
        sources = retrieve(ticket.ticket)
        if not sources:
            return record(DraftWork(ticket=ticket.ticket, draft="", status="manual_review",
                                    reason="No relevant policy passages were found.", sources=[]))
        try:
            reply = provider.generate(ticket.ticket, sources)
            source_map = {source.id: source for source in sources}
            cited_ids = list(dict.fromkeys(reply.source_ids))
            if any(source_id not in source_map for source_id in cited_ids):
                raise ProviderError("The draft contained an invalid citation. Try again or write a reply manually.")
            if reply.status == "draft_ready" and (not reply.draft.strip() or not cited_ids):
                raise ProviderError("The draft was missing a reply or citations. Try again or write a reply manually.")
        except ProviderError as error:
            raise HTTPException(502, str(error)) from error
        manual_review = reply.status == "manual_review"
        return record(DraftWork(
            ticket=ticket.ticket,
            draft="" if manual_review else reply.draft.strip(),
            status=reply.status,
            reason=(reply.reason.strip() or "The available policies need manual review.") if manual_review else "",
            sources=([source_map[source_id] for source_id in cited_ids]
                     if cited_ids else sources),
        ))

    @app.post("/api/drafts/manual")
    def manual(ticket: Ticket):
        try:
            sources = retriever.search(ticket.ticket)
        except RetrievalError:
            sources = db.search(ticket.ticket)
        return record(DraftWork(ticket=ticket.ticket, draft="", status="manual_review",
                                reason="The agent started a manual reply.", sources=sources))

    @app.get("/api/drafts")
    def drafts():
        return db.list_drafts()

    @app.get("/api/drafts/{draft_id}")
    def draft(draft_id: int):
        item = db.get_draft(draft_id)
        if item is None:
            raise HTTPException(404, "Reply not found.")
        return item

    @app.put("/api/drafts/{draft_id}")
    def save(draft_id: int, reply: SaveDraft):
        if not reply.draft.strip():
            raise HTTPException(400, "Enter a reply before saving.")
        item = db.save_draft(draft_id, reply.draft)
        if item is None:
            raise HTTPException(404, "Reply not found.")
        return item

    if DIST.is_dir():
        app.mount("/", StaticFiles(directory=DIST, html=True), name="frontend")
    return app


app = create_app()
