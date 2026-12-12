import React, { useEffect, useState, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import { CheckCircle } from '@phosphor-icons/react';

const get = async (path) => {
  const r = await fetch(`/api${path}`, { credentials: 'include' });
  if (r.status === 404) return { missing: true };
  if (!r.ok) throw new Error(`${path}: ${r.status}`);
  return { data: await r.json() };
};

// The seven buyer steps, in order. The first step that is not done is the current one.
// Everything is derived from what the API returns; nothing is assumed.
const GuidedFlow = ({ user, contracts, contractsState, refreshKey, onSubscribe }) => {
  const navigate = useNavigate();
  const latest = contracts && contracts.length ? [...contracts].sort((a, b) => (b.created_at || '').localeCompare(a.created_at || ''))[0] : null;
  const [detail, setDetail] = useState({ state: 'idle' });
  const cid = latest?.contract_id;

  const load = useCallback(async () => {
    if (!cid) { setDetail({ state: 'idle' }); return; }
    setDetail((d) => ({ ...d, state: d.data ? 'ready' : 'loading' }));
    try {
      const [prop, bids, award] = await Promise.all([
        get(`/contracts/${cid}/outreach/proposal`), get(`/bids?contract_id=${cid}`), get(`/contracts/${cid}/award`)]);
      setDetail({ state: 'ready', data: {
        approved: prop.data ? (prop.data.approvals || []).length > 0 : false,
        providers: prop.data ? prop.data.providers.length : 0,
        bids: bids.data ? bids.data.length : 0,
        award: award.data || null } });
    } catch (e) {
      setDetail({ state: 'error', error: String(e.message || e) });
    }
  }, [cid]);

  useEffect(() => { load(); }, [load, refreshKey]);

  const subscribed = user?.subscription_status === 'active';
  const d = detail.data;
  const award = d?.award;
  const invoice = award?.invoice;
  const steps = [
    { key: 'subscribe', title: 'Subscribe', done: subscribed,
      hint: subscribed ? 'Buyer Pro is active' : 'Start the $99/month test-mode plan',
      action: !subscribed ? { label: 'Subscribe', run: onSubscribe } : null },
    { key: 'post', title: 'Post request', done: !!latest,
      hint: latest ? latest.product : 'Describe what you need, where, and your reach',
      action: !latest ? { label: 'Post a request', run: () => navigate('/create-contract') } : null },
    { key: 'choose', title: 'Choose suppliers', done: !!d?.approved,
      hint: !latest ? 'After you post a request' : d?.approved ? 'Outreach approved' : `${d?.providers ?? '...'} matched; approve who may be contacted`,
      action: latest && !d?.approved ? { label: 'Choose suppliers', run: () => navigate(`/bids/${cid}`) } : null },
    { key: 'bids', title: 'Bids', done: !!d && d.bids > 0,
      hint: !latest ? 'Sealed bids arrive here' : d?.bids ? `${d.bids} sealed bid(s) received` : 'Waiting for sealed bids',
      action: latest && d && !d.bids ? { label: 'Open request', run: () => navigate(`/bids/${cid}`) } : null },
    { key: 'close', title: 'Close and verify', done: !!latest?.revealed_at,
      hint: latest?.revealed_at ? 'Revealed; verify the hashes on the bids page' : 'Close the request to reveal amounts, then press Verify',
      action: latest && !latest.revealed_at ? { label: 'Close / verify', run: () => navigate(`/bids/${cid}`) } : null },
    { key: 'award', title: 'Award', done: !!award,
      hint: award ? `Awarded to ${award.supplier_name}` : 'Pick a winner with a PO number and tax ID',
      action: latest?.revealed_at && !award ? { label: 'Award', run: () => navigate(`/bids/${cid}`) } : null },
    { key: 'invoice', title: 'Invoice', done: !!invoice?.invoice_id,
      hint: invoice?.invoice_id ? `Stripe invoice ${invoice.invoice_status || 'created'}` : (invoice?.error ? `Stripe: ${invoice.error}` : 'Created when you award'),
      error: !!invoice?.error && !invoice?.invoice_id,
      action: invoice?.hosted_invoice_url ? { label: 'View invoice', run: () => window.open(invoice.hosted_invoice_url, '_blank', 'noopener') } : null },
  ];
  const current = steps.findIndex((s) => !s.done);

  return (
    <section className="card p-5" data-testid="guided-flow" aria-label="Guided buyer flow">
      <div className="flex items-center justify-between mb-3">
        <h3 className="text-base font-semibold" style={{ color: 'var(--text)' }}>Your procurement flow</h3>
        {detail.state === 'loading' && <span className="text-xs" style={{ color: 'var(--muted)' }} data-testid="flow-loading">Loading...</span>}
      </div>
      {(contractsState === 'error' || detail.state === 'error') && (
        <div className="text-sm mb-3" role="alert" data-testid="flow-error" style={{ color: '#B91C1C' }}>
          Could not load this flow ({contractsState === 'error' ? 'requests' : detail.error}). <button className="underline" onClick={load}>Retry</button>
        </div>
      )}
      {contractsState === 'loading' && !contracts ? (
        <div className="grid grid-cols-1 sm:grid-cols-7 gap-2" data-testid="flow-skeleton">
          {steps.map((s) => <div key={s.key} className="h-16 rounded animate-pulse" style={{ background: 'var(--surface)' }} />)}
        </div>
      ) : (
        <ol className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-7 gap-2">
          {steps.map((s, i) => {
            const isCurrent = i === current;
            return (
              <li key={s.key} data-testid={`step-${s.key}`} data-state={s.done ? 'done' : isCurrent ? 'current' : 'todo'}
                aria-current={isCurrent ? 'step' : undefined}
                className="p-3 rounded-lg border text-sm flex flex-col"
                style={{ borderColor: isCurrent ? 'var(--primary)' : 'var(--border)', borderWidth: isCurrent ? 2 : 1,
                         background: isCurrent ? '#EFF6FF' : s.done ? '#F0FDF4' : 'transparent', opacity: !s.done && !isCurrent ? 0.75 : 1 }}>
                <div className="flex items-center gap-1.5 font-medium" style={{ color: 'var(--text)' }}>
                  {s.done ? <CheckCircle size={16} weight="fill" style={{ color: '#16A34A' }} /> : <span className="mono text-xs" style={{ color: isCurrent ? 'var(--primary)' : 'var(--muted)' }}>{i + 1}</span>}
                  {s.title}
                </div>
                <div className="text-xs mt-1 flex-1 break-words" style={{ color: s.error ? '#B91C1C' : 'var(--muted)' }}>{s.hint}</div>
                {s.action && (isCurrent || s.key === 'invoice') && (
                  <button onClick={s.action.run} data-testid={`step-${s.key}-action`}
                    className="mt-2 px-3 py-1.5 rounded-lg text-xs font-medium text-white" style={{ backgroundColor: 'var(--primary)' }}>{s.action.label}</button>
                )}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
};

export default GuidedFlow;
