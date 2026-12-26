# SupportDesk Copilot

A single-user portfolio app for drafting customer support replies from company policies. An agent pastes a ticket, checks the policy excerpts, edits the reply, and saves or copies it. Tickets with insufficient evidence go to manual review.

## Run locally

Install Python 3.11 or newer with SQLite FTS5, [uv](https://docs.astral.sh/uv/), and Node.js 22.12 or newer.

```bash
git clone https://github.com/Nandavardhan-git/SupportDesk-copilot.git
cd SupportDesk-copilot
git switch supportdesk-copilot
uv sync --locked
npm --prefix frontend ci
npm --prefix frontend run build
uv run --locked uvicorn supportdesk.main:app --app-dir backend --port 8000
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). FastAPI serves the compiled React app and the API on the same origin. On first startup the app seeds five fictional policies. SQLite stores policies and replies in `data/supportdesk.sqlite3`. Set `SUPPORTDESK_DB` to a separate path to start with a fresh seeded library and history.

For frontend development, keep FastAPI running on port 8000 and run `npm --prefix frontend run dev` in a second terminal. Use the URL Vite prints.

## Demo walkthrough

1. Open **Draft workspace** and select **Annual renewal refund**. Generate a draft, expand **Subscription refunds** under **Policy sources**, and compare the reply with the **Annual renewals** excerpt.
2. Edit the reply and click **Save reply**. Open **Review history** and select the saved reply to see your edit and its original policy excerpts.
3. Open **Knowledge library** and click **Download monthly-only sample**. Use **Replace** on **Subscription refunds** and choose the downloaded file. Start a new draft with the same annual renewal ticket. The app routes it to **Manual review** because the remaining refund policy covers monthly subscriptions.
4. Restore the first example by replacing the document with `backend/supportdesk/policies/subscription-refunds.md`. Try **Password reset** for another cited example or **Uncovered request** to see what happens when search finds no relevant policy.

## Groq configuration

The app starts in a local demo mode when `GROQ_API_KEY` is empty. It uses deterministic replies for the seeded annual refund and password reset tickets when the relevant passages are available. Configure Groq to generate drafts for arbitrary tickets and uploaded policies.

1. Get an API key from the [Groq console](https://console.groq.com/keys).
2. Copy `.env.example` to `.env` in the repository root and set `GROQ_API_KEY`. The default model is `openai/gpt-oss-120b`. Model overrides must support Groq strict structured outputs.
3. Restart FastAPI. Use fictional data because Groq receives the ticket and retrieved excerpts.

At implementation time, Groq listed the default model with strict structured output support and free-tier limits of 10 requests per minute, 100 requests per day, 8,000 tokens per minute, and 200,000 tokens per day. Check the limits on your account before use. [Groq rate limits](https://console.groq.com/docs/rate-limits) · [Structured outputs](https://console.groq.com/docs/structured-outputs)

## Hybrid policy search

**Search policies** shows up to five passages for the current ticket without contacting Groq or creating a draft. Open an excerpt to see whether keyword search, semantic search, or both found it. **Generate draft** uses the same retrieval and validates the model's citation IDs against the retrieved passages. Search results and a saved reply's original sources can be viewed independently.

Keyword search is the default. To enable hybrid search, set `RETRIEVAL_MODE=hybrid` in `.env` or the server environment and restart FastAPI. Select **Bookkeeping receipts** or enter `I need receipts for bookkeeping` and click **Search policies**. Keyword search finds no passage for this ticket. Hybrid search finds **Invoice guide → Download invoices**.

FastEmbed downloads the English `BAAI/bge-small-en-v1.5` model on the first hybrid search. ONNX Runtime runs inference locally. Model files live in the `models/` folder next to the SQLite database. If your home directory is read-only, set `HF_XET_CACHE` to a writable directory for the first download. Subsequent searches reuse stored passage embeddings, and replacement removes cached vectors for the old passages. Search uses no hosted API.

### Run the retrieval benchmark

From the repository root, run the same 10 labeled demo tickets against both modes:

```bash
PYTHONPATH=backend uv run --locked python -m benchmarks.retrieval
```

The benchmark uses a fresh temporary database and caches model files in `data/models/`. It reports the matching section's rank and the first result for each ticket. No Groq key is needed.

| Metric | Keyword | Hybrid |
| --- | ---: | ---: |
| Correct section ranked first | 6 of 8 | 7 of 8 |
| Correct section in the top three | 7 of 8 | 8 of 8 |
| Out-of-scope tickets with no passages | 2 of 2 | 2 of 2 |

Hybrid ranked **Turn off auto-renewal** first for “How can I stop automatic yearly billing?” The remaining first-place miss was “The sign-in link never showed up in my inbox.” **Missing reset emails** ranked second behind **Password resets**. The benchmark measures retrieval on the demo policies. Reply accuracy requires a separate evaluation.

## How it works

- `frontend/` contains the React workspace, policy library, and history, built with Vite and Tailwind CSS.
- `backend/supportdesk/database.py` splits Markdown and plain-text documents into excerpts. SQLite FTS5 ranks keyword matches with BM25, giving titles and section headings extra weight.
- `backend/supportdesk/retrieval.py` filters semantic matches at a cosine similarity of 0.65 and combines the keyword and semantic rankings with reciprocal rank fusion. Both modes return up to five passages.
- `backend/supportdesk/provider.py` holds the Groq request and the built-in demo provider. FastAPI validates each citation against the retrieved IDs before showing a generated draft. After a provider error, the editor keeps the ticket available for retry or manual drafting.
- Saved replies include a snapshot of their ticket and excerpts. Replacing a policy updates search while keeping prior reviews traceable to the original text.
- `backend/tests/` covers rank fusion, the embedding cache, policy replacement, citation validation, provider failure, and the review workflow.

```bash
uv run --locked pytest
npm --prefix frontend run build
```
