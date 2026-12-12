import React, { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';

// Relative on purpose: /api is served by the same origin (CRA proxy in dev, Vercel rewrite in production).
const BACKEND_URL = '';

// Public page opened from an invitation email. No account. One link = one sealed bid.
const InviteBid = () => {
  const { token } = useParams();
  const [info, setInfo] = useState(null);
  const [error, setError] = useState('');
  const [f, setF] = useState({ amount: '', timeline: '', notes: '' });
  const [receipt, setReceipt] = useState(null);

  const load = async () => {
    const r = await fetch(`${BACKEND_URL}/api/invite/${token}`);
    if (!r.ok) { setError('This link is not valid.'); return; }
    setInfo(await r.json());
  };
  useEffect(() => { load(); }, [token]); // eslint-disable-line

  const submit = async (e) => {
    e.preventDefault();
    setError('');
    const r = await fetch(`${BACKEND_URL}/api/invite/${token}/bid`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ amount: parseFloat(f.amount), timeline: f.timeline, notes: f.notes })
    });
    const d = await r.json().catch(() => ({}));
    if (r.ok) { setReceipt(d); load(); } else setError(typeof d.detail === 'string' ? d.detail : 'Check the form');
  };

  if (error && !info) return <div className="p-8" data-testid="invite-error">{error}</div>;
  if (!info) return <div className="p-8">Loading…</div>;
  const q = info.request;
  const msg = { used: 'This link was already used for a sealed bid.', closed: 'Bidding is closed for this link.', opted_out: 'This address opted out. The link is disabled.' }[info.state];

  return (
    <div className="max-w-xl mx-auto p-8" style={{ color: 'var(--text)' }} data-testid="invite-page">
      <h1 className="text-2xl font-bold mb-1">{q.product}</h1>
      <p className="text-sm mb-4">{q.type}{q.category ? `, ${q.category}` : ''} | {q.quantity_or_hours} {q.unit} | {q.timeline} | {q.location}</p>
      <p className="text-sm mb-4">{q.scope}</p>
      <p className="text-sm mb-4">Round {info.round}. Closes {new Date(q.close_at).toLocaleString()}. Your bid is sealed: only a SHA-256 fingerprint is visible until then.</p>
      {receipt && (
        <div className="p-3 mb-4 border" data-testid="invite-receipt">
          Bid received. Keep this fingerprint:<div className="mono text-xs" style={{ wordBreak: 'break-all' }}>{receipt.fingerprint}</div>
        </div>
      )}
      {info.my_bid && !info.my_bid.sealed && (
        <div className="p-3 mb-4 border text-sm">Revealed: ${info.my_bid.amount.toLocaleString()}, {info.my_bid.timeline}. Salt <span className="mono">{info.my_bid.salt}</span></div>
      )}
      {info.state === 'open' ? (
        <form onSubmit={submit} className="space-y-3">
          <div><label>Amount (USD, total)</label><input data-testid="invite-amount" type="number" step="any" min="0.01" required value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} /></div>
          <div><label>Timeline</label><input data-testid="invite-timeline" required maxLength={200} value={f.timeline} onChange={(e) => setF({ ...f, timeline: e.target.value })} /></div>
          <div><label>Notes</label><textarea data-testid="invite-notes" maxLength={2000} value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} /></div>
          {error && <div style={{ color: '#DC2626' }}>{error}</div>}
          <button type="submit" data-testid="invite-submit" className="px-4 py-2 rounded-xl text-white" style={{ backgroundColor: 'var(--primary)' }}>Submit sealed bid (one time)</button>
        </form>
      ) : <p data-testid="invite-state">{msg}</p>}
      <p className="text-xs mt-6"><a href={`${info.chain_url}`} style={{ color: 'var(--primary)' }}>Tamper-evident event log for this request</a></p>
    </div>
  );
};

export default InviteBid;
