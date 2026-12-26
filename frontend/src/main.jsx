import { StrictMode, useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import {
  AlertCircle, ArrowDownToLine, ArrowRight, BookOpen, Check, ChevronDown,
  CircleHelp, ClipboardCopy, Clock3, FileText, Headphones, Layers3, PenLine,
  Plus, RotateCw, Save, Search, Sparkles, Upload,
} from 'lucide-react';
import { request, send } from './api';
import './style.css';

const navigation = [
  { id: 'workspace', title: 'Draft workspace', icon: PenLine },
  { id: 'library', title: 'Knowledge library', icon: BookOpen },
  { id: 'history', title: 'Review history', icon: Clock3 },
];

function Notice({ children, type = 'error' }) {
  return (
    <div className={'notice ' + type} role={type === 'error' ? 'alert' : 'status'}>
      <AlertCircle size={17} aria-hidden="true" /> <div>{children}</div>
    </div>
  );
}

function PageHeading({ title, children }) {
  return <header className="page-heading"><h1>{title}</h1><p>{children}</p></header>;
}

const retrievalLabels = {
  keyword: 'Keyword match',
  semantic: 'Semantic match',
  both: 'Keyword and semantic match',
};

function Sources({ result, searchResult, showSearch, setShowSearch, config }) {
  const displayed = showSearch ? searchResult : result;
  const sources = displayed?.sources ?? [];
  const generated = displayed?.status === 'draft_ready';
  return (
    <aside className="source-column">
      <section className="card sources" aria-label="Policy sources">
        <div className="card-header">
          <span className="icon-tile"><BookOpen size={18} /></span>
          <div><h2>Policy sources</h2><p>{generated ? 'Citations for this reply'
            : showSearch ? (config?.retrieval_mode === 'hybrid' ? 'Hybrid search results' : 'Keyword search results')
              : 'Excerpts from your knowledge library'}</p></div>
          {!!sources.length && <span className="count">{sources.length}</span>}
        </div>
        {result && searchResult && <div className="source-switch" role="group" aria-label="Policy source view">
          <button type="button" className="sample-button" aria-pressed={showSearch}
            onClick={() => setShowSearch(true)}>Search results</button>
          <button type="button" className="sample-button" aria-pressed={!showSearch}
            onClick={() => setShowSearch(false)}>Reply sources</button>
        </div>}
        {sources.length ? (
          <div className="source-list">
            {sources.map((source, index) => (
              <details className="source" key={source.id}>
                <summary>
                  <span className="source-index">{index + 1}</span>
                  <span><strong>{source.title}</strong><small>{source.section}</small></span>
                  <ChevronDown size={16} className="chevron" />
                </summary>
                <div className="excerpt">
                  {source.retrieval && <div className="retrieval-label">{retrievalLabels[source.retrieval]}</div>}
                  {source.text}
                </div>
              </details>
            ))}
          </div>
        ) : (
          <div className="source-empty">
            <span className="empty-icon"><Layers3 size={26} strokeWidth={1.55} /></span>
            <strong>{displayed ? 'No matching passages' : 'Sources will appear here'}</strong>
            <p>{displayed ? 'Review the ticket and add any applicable policy to the library.'
              : 'Search policies or generate a draft to see relevant excerpts.'}</p>
          </div>
        )}
      </section>
      <div className="source-tip">
        <CircleHelp size={18} /><div><strong>Review before sharing</strong>
          <p>{config?.mode === 'groq' ? 'Generating a draft sends the ticket and retrieved excerpts to Groq. Check the excerpts before sharing a reply.'
            : 'Check the policy excerpts and edit the reply before sharing it with a customer.'}</p>
        </div>
      </div>
    </aside>
  );
}

function Workspace({ config, ticket, setTicket, result, setResult, reply, setReply, startNew }) {
  const [pending, setPending] = useState('');
  const [error, setError] = useState('');
  const [feedback, setFeedback] = useState('');
  const [failed, setFailed] = useState(false);
  const [searchResult, setSearchResult] = useState(null);
  const [showSearch, setShowSearch] = useState(false);
  const draftArea = useRef(null);
  const active = useRef(false);
  useEffect(() => {
    active.current = true;
    return () => { active.current = false; };
  }, []);
  const canSave = Boolean(result && reply.trim() && (!result.saved || reply !== result.draft));

  async function searchPolicies() {
    setError('');
    setPending('search');
    try {
      const item = await send('/policies/search', 'POST', { ticket });
      if (!active.current) return;
      setSearchResult(item);
      setShowSearch(true);
    } catch (err) {
      setError(err.message);
    } finally {
      setPending('');
    }
  }

  async function generate(manual = false) {
    setError('');
    setFeedback('');
    setPending(manual ? 'manual' : 'generate');
    try {
      const item = await send('/drafts/' + (manual ? 'manual' : 'generate'), 'POST', { ticket });
      if (!active.current) return;
      setResult(item);
      setReply(item.draft);
      setShowSearch(false);
      setFailed(false);
      requestAnimationFrame(() => draftArea.current?.focus({ preventScroll: true }));
    } catch (err) {
      setError(err.message);
      setFailed(true);
    } finally {
      setPending('');
    }
  }

  async function save() {
    setError('');
    setFeedback('');
    setPending('save');
    try {
      const item = await send('/drafts/' + result.id, 'PUT', { draft: reply });
      if (!active.current) return;
      setResult(item);
      setFeedback('Reply saved to review history.');
    } catch (err) {
      setError(err.message);
    } finally {
      setPending('');
    }
  }

  async function copy() {
    setError('');
    setFeedback('');
    try {
      await navigator.clipboard.writeText(reply);
      setFeedback('Reply copied to the clipboard.');
    } catch {
      setError('Clipboard access is unavailable. Select and copy the reply from the editor.');
    }
  }

  function loadSample(sample) {
    setError('');
    setFeedback('');
    setFailed(false);
    setSearchResult(null);
    setShowSearch(false);
    setTicket(sample.ticket);
    setResult(null);
    setReply('');
  }

  return (
    <>
      <PageHeading title="Draft workspace">Turn a support ticket into a reply grounded in your policies.</PageHeading>
      <div className="workspace-grid">
        <div className="work-column">
          <section className="card">
            <div className="card-header">
              <span className="icon-tile"><FileText size={18} /></span>
              <div><h2>Support ticket</h2><p>Paste the customer’s message to get started.</p></div>
              {(ticket || result) && <button className="quiet-button push" disabled={!!pending} type="button"
                onClick={() => { startNew(); setError(''); setFailed(false); setFeedback(''); }}>
                <RotateCw size={15} /> Reset
              </button>}
            </div>
            <div className="ticket-body">
              <label className="field-label" htmlFor="ticket">Customer message</label>
              <textarea id="ticket" maxLength={6000} value={ticket} disabled={!!pending}
                placeholder="Paste a customer message here…"
                onChange={(event) => {
                  setTicket(event.target.value);
                  setSearchResult(null);
                  setShowSearch(false);
                  setFailed(false);
                  setError('');
                }} />
              <div className="char-count">{ticket.length.toLocaleString()} / 6,000</div>
              <div className="sample-row">
                {Object.entries(config?.samples ?? {}).map(([key, sample]) => (
                  <button className="sample-button" type="button" onClick={() => loadSample(sample)}
                    disabled={!!pending} key={key}>{sample.label}</button>
                ))}
              </div>
            </div>
            <div className="card-footer">
              <button className="primary-button" type="button" disabled={!ticket.trim() || !!pending} onClick={() => generate()}>
                <Sparkles size={17} /> {pending === 'generate' ? 'Generating…' : 'Generate draft'}
              </button>
              <button className="secondary-button" type="button" disabled={!ticket.trim() || !!pending} onClick={searchPolicies}>
                <Search size={16} /> {pending === 'search' ? 'Searching…' : 'Search policies'}
              </button>
              {failed && <button className="secondary-button" type="button" disabled={!!pending || !ticket.trim()}
                onClick={() => generate(true)}>Write manually</button>}
            </div>
          </section>
          {error && <Notice>{error}</Notice>}
          {result && (
            <section className="card" aria-label="Customer reply">
              <div className="card-header">
                <span className="icon-tile"><PenLine size={18} /></span>
                <div><h2>Customer reply</h2><p>Edit the reply before saving or copying it.</p></div>
                <span className={'status push ' + result.status}>
                  {result.status === 'draft_ready' ? 'Draft ready' : 'Manual review'}
                </span>
              </div>
              <div className="reply-body">
                {result.reason && <Notice type="warning">{result.reason}</Notice>}
                {ticket.trim() !== result.ticket && <Notice type="warning">
                  This reply and its sources belong to the previous ticket. Generate again to use the current message.
                </Notice>}
                <label className="sr-only" htmlFor="reply">Customer reply</label>
                <textarea id="reply" ref={draftArea} maxLength={12000} value={reply} disabled={!!pending}
                  onChange={(event) => { setReply(event.target.value); setFeedback(''); }}
                  placeholder="Write your reply here…" />
                {feedback && <div className="feedback" role="status"><Check size={16} /> {feedback}</div>}
              </div>
              <div className="card-footer">
                <button className="primary-button" type="button" onClick={save} disabled={!canSave || !!pending}>
                  <Save size={16} /> {pending === 'save' ? 'Saving…' : 'Save reply'}
                </button>
                <button className="secondary-button" type="button" onClick={copy} disabled={!reply.trim() || !!pending}>
                  <ClipboardCopy size={16} /> Copy reply
                </button>
              </div>
            </section>
          )}
        </div>
        <Sources result={result} searchResult={searchResult} showSearch={showSearch}
          setShowSearch={setShowSearch} config={config} />
      </div>
    </>
  );
}

function Library() {
  const [documents, setDocuments] = useState(null);
  const [selected, setSelected] = useState(null);
  const [error, setError] = useState('');
  const [feedback, setFeedback] = useState('');
  const [busy, setBusy] = useState(false);
  const uploadInput = useRef(null);
  const replaceInput = useRef(null);
  const replaceId = useRef(null);

  useEffect(() => {
    let active = true;
    request('/documents').then((items) => { if (active) setDocuments(items); })
      .catch((err) => { if (active) setError(err.message); });
    return () => { active = false; };
  }, []);

  async function upload(event, id) {
    const file = event.target.files[0];
    event.target.value = '';
    if (!file) return;
    setBusy(true);
    setError('');
    setFeedback('');
    const data = new FormData();
    data.append('file', file);
    try {
      const item = await send(id ? '/documents/' + id : '/documents', id ? 'PUT' : 'POST', data);
      setSelected(item);
      setDocuments(await request('/documents'));
      setFeedback(id ? 'Policy replaced and indexed.' : 'Policy uploaded and indexed.');
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function open(id) {
    setBusy(true);
    setError('');
    try {
      setSelected(await request('/documents/' + id));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeading title="Knowledge library">Manage the policies and troubleshooting guides your drafts draw from.</PageHeading>
      <div className="work-column">
        {error && <Notice>{error}</Notice>}
        {feedback && <div className="feedback" role="status"><Check size={16} /> {feedback}</div>}
        <section className="card">
          <div className="card-header">
            <span className="icon-tile"><BookOpen size={18} /></span>
            <div><h2>Policy documents</h2><p>Markdown or plain text, up to 256 KiB per file.</p></div>
            <button className="primary-button push" type="button" disabled={busy} onClick={() => uploadInput.current.click()}>
              <Upload size={16} /> Upload policy
            </button>
          </div>
          <input hidden ref={uploadInput} type="file" accept=".md,.txt" onChange={(event) => upload(event, null)} />
          <input hidden ref={replaceInput} type="file" accept=".md,.txt" onChange={(event) => upload(event, replaceId.current)} />
          <div className="records">
            {!documents && !error && <p className="muted">Loading policies…</p>}
            {documents?.map((document) => (
              <div className="record" key={document.id}>
                <button className="record-link" type="button" disabled={busy}
                  aria-expanded={selected?.id === document.id} onClick={() => open(document.id)}>
                  <FileText size={20} />
                  <span><strong>{document.title}</strong>
                    <small>{document.filename} · {document.passage_count} {document.passage_count === 1 ? 'passage' : 'passages'}</small>
                  </span>
                </button>
                <button className="secondary-button" type="button" disabled={busy}
                  aria-label={'Replace ' + document.title}
                  onClick={() => { replaceId.current = document.id; replaceInput.current.click(); }}>Replace</button>
              </div>
            ))}
          </div>
          <div className="card-footer">
            <a className="quiet-button" href="/api/samples/monthly-only"><ArrowDownToLine size={16} /> Download monthly-only sample</a>
          </div>
        </section>
        {selected && (
          <section className="card" aria-label="Document passages">
            <div className="card-header"><div><h2>{selected.title}</h2><p>{selected.filename}</p></div></div>
            <div className="records">
              {selected.passages.map((passage) => (
                <article className="policy-passage" key={passage.id}>
                  <h3>{passage.section}</h3><p>{passage.text}</p>
                </article>
              ))}
            </div>
          </section>
        )}
      </div>
    </>
  );
}

function History({ onOpen }) {
  const [drafts, setDrafts] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    request('/drafts').then((items) => { if (active) setDrafts(items); })
      .catch((err) => { if (active) setError(err.message); });
    return () => { active = false; };
  }, []);

  return (
    <>
      <PageHeading title="Review history">Reopen saved replies and the policy excerpts you reviewed.</PageHeading>
      {error && <Notice>{error}</Notice>}
      <section className="card">
        <div className="card-header">
          <span className="icon-tile"><Clock3 size={18} /></span><div><h2>Saved replies</h2></div>
        </div>
        <div className="records">
          {!drafts && !error && <p className="muted">Loading replies…</p>}
          {drafts?.length === 0 && <div className="source-empty">
            <span className="empty-icon"><FileText size={24} strokeWidth={1.55} /></span>
            <strong>No saved replies yet</strong><p>Replies you save in the workspace will appear here.</p>
          </div>}
          {drafts?.map((draft) => (
            <button className="history-record" type="button" key={draft.id} onClick={() => onOpen(draft)}>
              <FileText size={19} /><span className="history-name">
                <strong>{draft.ticket}</strong><small>{new Date(draft.updated_at).toLocaleString()}</small>
              </span>
              <span className={'status ' + draft.status}>{draft.status === 'draft_ready' ? 'Draft ready' : 'Manual review'}</span>
              <ArrowRight size={16} />
            </button>
          ))}
        </div>
      </section>
    </>
  );
}

function App() {
  const [page, setPage] = useState('workspace');
  const [session, setSession] = useState(0);
  const [config, setConfig] = useState(null);
  const [error, setError] = useState('');
  const [ticket, setTicket] = useState('');
  const [result, setResult] = useState(null);
  const [reply, setReply] = useState('');

  useEffect(() => {
    let active = true;
    request('/config').then((item) => { if (active) setConfig(item); })
      .catch((err) => { if (active) setError(err.message); });
    return () => { active = false; };
  }, []);

  function startNew() {
    setTicket('');
    setResult(null);
    setReply('');
    setSession((value) => value + 1);
    setPage('workspace');
  }

  function openDraft(draft) {
    setTicket(draft.ticket);
    setResult(draft);
    setReply(draft.draft);
    setSession((value) => value + 1);
    setPage('workspace');
  }

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-mark"><Headphones size={22} strokeWidth={2.2} /></span>
          <div><strong>SupportDesk</strong><span>Copilot</span></div>
        </div>
        <button className="new-button" type="button" onClick={startNew}><Plus size={18} /> New draft</button>
        <nav aria-label="Main navigation">
          {navigation.map(({ id, title, icon: Icon }) => (
            <button type="button" key={id} onClick={() => setPage(id)} aria-current={page === id ? 'page' : undefined}>
              <Icon size={18} /> {title}
            </button>
          ))}
        </nav>
        {config && <div className="mode"><span className="mode-dot" /> {config.mode === 'groq' ? 'Groq mode' : 'Local demo mode'}</div>}
      </aside>
      <main>
        <div className="main-inner">
          {error && <Notice>{error}</Notice>}
          <div hidden={page !== 'workspace'}>
            <Workspace key={session} config={config} ticket={ticket} setTicket={setTicket}
              result={result} setResult={setResult} reply={reply} setReply={setReply} startNew={startNew} />
          </div>
          {page === 'library' && <Library />}
          {page === 'history' && <History onOpen={openDraft} />}
        </div>
      </main>
    </div>
  );
}

createRoot(document.getElementById('root')).render(<StrictMode><App /></StrictMode>);
