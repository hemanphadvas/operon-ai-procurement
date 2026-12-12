import React, { useEffect, useState } from 'react';
import { useParams, Link } from 'react-router-dom';

// Relative on purpose: /api is served by the same origin (CRA proxy in dev, Vercel rewrite in production).
const BACKEND_URL = '';

// Public page: no login needed. The server recomputes the chain on every load.
const ChainView = () => {
  const { contractId } = useParams();
  const [data, setData] = useState(null);
  const [error, setError] = useState('');

  const load = async () => {
    const r = await fetch(`${BACKEND_URL}/api/public/requests/${contractId}/chain`);
    if (!r.ok) { setError('Request not found'); return; }
    setData(await r.json());
  };
  useEffect(() => { load(); }, [contractId]); // eslint-disable-line

  if (error) return <div className="p-8">{error}</div>;
  if (!data) return <div className="p-8">Loading…</div>;
  const v = data.verification || data;
  const intact = v.intact;

  return (
    <div className="p-8 max-w-4xl mx-auto" style={{ color: 'var(--text)' }}>
      <Link to={`/bids/${contractId}`} className="text-sm underline">Back to request</Link>
      <h1 className="text-2xl font-bold mt-3 mb-2">Event log for request {contractId}</h1>
      <div data-testid="chain-status" className="p-4 rounded mb-4"
        style={{ background: intact ? '#ECFDF5' : '#FEF2F2', color: intact ? '#065F46' : '#991B1B', border: `1px solid ${intact ? '#10B981' : '#DC2626'}` }}>
        {intact ? 'Chain intact' : `Chain BROKEN${v.first_break != null ? ` at event ${v.first_break}` : ''}`}
        {' '}({v.length} events, recomputed by the server just now)
        <div className="mono text-xs mt-1" style={{ wordBreak: 'break-all' }}>Head hash: {v.head}</div>
        {v.bids_match_chain === false && <div>Bid fingerprints in the chain do not match stored bids.</div>}
      </div>
      <p className="text-xs mb-4" style={{ color: 'var(--muted)' }}>
        Each event hash covers the previous hash, so editing or deleting any event breaks every later link.
        Limit: the server operator holds the database and could rebuild the whole chain. The anchor emails sent at each close are your outside copy of the head hash: compare it with the hash at the same event number here.
      </p>
      <table className="w-full text-sm">
        <thead><tr className="text-left"><th>#</th><th>Event</th><th>Time</th><th>Hash</th></tr></thead>
        <tbody>
          {(data.events || v.events || []).map((e) => (
            <tr key={e.seq} className="border-t" data-testid={`chain-event-${e.seq}`}>
              <td>{e.seq}</td><td>{e.type}</td><td>{e.ts}</td>
              <td className="mono text-xs" style={{ wordBreak: "break-all" }}>{e.hash}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <button onClick={load} className="mt-4 underline text-sm" data-testid="chain-reverify">Re-verify</button>
    </div>
  );
};

export default ChainView;
