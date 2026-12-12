import React, { useState, useEffect, useCallback } from 'react';
import { useNavigate, useParams, useLocation, Link } from 'react-router-dom';
import DashboardLayout from '../components/DashboardLayout';
import { MapPin, ArrowLeft, Star, CheckCircle, LockKey, ShieldCheck } from '@phosphor-icons/react';
import { MapContainer, TileLayer, Marker, Popup } from 'react-leaflet';
import 'leaflet/dist/leaflet.css';
import L from 'leaflet';

delete L.Icon.Default.prototype._getIconUrl;
L.Icon.Default.mergeOptions({
  iconRetinaUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.7.1/images/marker-icon-2x.png',
  iconUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.7.1/images/marker-icon.png',
  shadowUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.7.1/images/marker-shadow.png',
});

// Relative on purpose: /api is served by the same origin (CRA proxy in dev, Vercel rewrite in production).
const BACKEND_URL = '';

const createColorIcon = (color) => L.divIcon({
  className: 'custom-marker',
  html: `<div style="background-color: ${color}; width: 22px; height: 22px; border-radius: 50%; border: 3px solid white; box-shadow: 0 2px 6px rgba(0,0,0,0.3);"></div>`,
  iconSize: [22, 22],
  iconAnchor: [11, 11]
});

const api = (path, opts = {}) => fetch(`${BACKEND_URL}/api${path}`, { credentials: 'include', ...opts });
const post = (path, body) => api(path, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: body ? JSON.stringify(body) : undefined
});

// Same canonical string as backend/sealed.py: JSON array, compact, UTF-8, then SHA-256.
export const recomputeFingerprint = async (contractId, b) => {
  const cents = Math.round(b.amount * 100);
  const canonical = JSON.stringify(['operon-bid-v1', contractId, b.supplier_id, cents, b.timeline, b.notes, b.salt]);
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(canonical));
  return Array.from(new Uint8Array(digest)).map((x) => x.toString(16).padStart(2, '0')).join('');
};

const money = (v) => (v == null ? '' : `$${Number(v).toLocaleString('en-US', { minimumFractionDigits: 2 })}`);
const statusColor = { passed: '#059669', failed: '#DC2626', unverified: '#6B7280', info: '#2563EB' };

const BidsView = () => {
  const navigate = useNavigate();
  const { contractId } = useParams();
  const location = useLocation();
  const [contract, setContract] = useState(location.state?.contract || null);
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [bids, setBids] = useState([]);
  const [matches, setMatches] = useState([]);
  const [vendors, setVendors] = useState([]);
  const [award, setAward] = useState(null);
  const [verify, setVerify] = useState(null);
  const [trust, setTrust] = useState({});
  const [suggestion, setSuggestion] = useState(null);
  const [form, setForm] = useState({ bidId: '', po: '', tax: '' });
  const [msg, setMsg] = useState('');
  const [now, setNow] = useState(Date.now());
  const [proposal, setProposal] = useState(null);
  const [outreachState, setOutreachState] = useState(null);
  const [picked, setPicked] = useState({});
  const [roundHours, setRoundHours] = useState('24');
  const userRef = React.useRef(null);

  const load = useCallback(async () => {
    const [cRes, bRes, mRes, vRes, aRes] = await Promise.all([
      api(`/contracts/${contractId}`),
      api(`/bids?contract_id=${contractId}`),
      api(`/matches?contract_id=${contractId}`),
      api(`/map/vendors?contract_id=${contractId}`),
      api(`/contracts/${contractId}/award`)
    ]);
    const cData = cRes.ok ? await cRes.json() : null;
    if (cData) setContract(cData);
    if (bRes.ok) setBids(await bRes.json());
    if (mRes.ok) setMatches(await mRes.json());
    if (vRes.ok) setVendors((await vRes.json()).vendors);
    setAward(aRes.ok ? await aRes.json() : null);
    const me = userRef.current;
    if (me && cData) {
      if (cData.buyer_id === me.user_id) {
        const [p, o] = await Promise.all([api(`/contracts/${contractId}/outreach/proposal`), api(`/contracts/${contractId}/outreach`)]);
        if (p.ok) setProposal(await p.json());
        if (o.ok) setOutreachState(await o.json());
      }
    }
  }, [contractId]);

  useEffect(() => {
    (async () => {
      const u = await api('/auth/me');
      if (!u.ok) { navigate('/'); return; }
      const me = await u.json();
      userRef.current = me;
      setUser(me);
      await load();
      setLoading(false);
    })();
    const poll = setInterval(load, 5000);
    const tick = setInterval(() => setNow(Date.now()), 1000);
    return () => { clearInterval(poll); clearInterval(tick); };
  }, [load, navigate]);

  const handleLogout = async () => {
    await api('/auth/logout', { method: 'POST' }).catch(() => {});
    navigate('/');
  };

  const revealed = !!contract?.revealed_at;
  const isOwner = user && contract && user.user_id === contract.buyer_id;
  const msLeft = contract ? new Date(contract.close_at).getTime() - now : 0;
  const countdown = msLeft > 0
    ? `${Math.floor(msLeft / 86400000)}d ${Math.floor((msLeft % 86400000) / 3600000)}h ${Math.floor((msLeft % 3600000) / 60000)}m ${Math.floor((msLeft % 60000) / 1000)}s`
    : 'closed';

  const closeNow = async () => {
    const r = await post(`/contracts/${contractId}/close`);
    setMsg(r.ok ? 'Closed. Bids revealed.' : 'Could not close');
    load();
  };
  const simulate = async () => {
    const taken = new Set(bids.map((b) => b.supplier_id).filter(Boolean));
    const sorted = [...matches].sort((x, y) => y.score - x.score);
    const idx = sorted.findIndex((m) => !taken.has(m.supplier_id));
    if (idx < 0) { setMsg('Every matched supplier already has a bid'); return; }
    await post(`/simulate/bid/${contractId}?vendor_index=${idx}`);
    load();
  };
  const approveOutreach = async () => {
    const ids = Object.keys(picked).filter((k) => picked[k]);
    if (!ids.length) { setMsg('Tick at least one provider'); return; }
    const r = await post(`/contracts/${contractId}/outreach/approve`, { supplier_ids: ids });
    const d = await r.json();
    setMsg(r.ok ? `Approved ${ids.length}: ${d.results.map((x) => x.status).join(', ')}` : (d.detail || 'Could not send'));
    setPicked({});
    load();
  };
  const openRoundTwo = async () => {
    const close_at = new Date(Date.now() + parseFloat(roundHours) * 3600 * 1000).toISOString();
    const r = await post(`/contracts/${contractId}/round-two`, { close_at });
    const d = await r.json();
    setMsg(r.ok ? 'Best-and-final round opened. Every round-1 bidder got the same notice.' : (typeof d.detail === 'string' ? d.detail : 'Could not open round two'));
    load();
  };
  const runVerify = async () => {
    const out = {};
    for (const b of bids.filter((x) => !x.sealed)) {
      try { out[b.bid_id] = (await recomputeFingerprint(contractId, b)) === b.fingerprint; } catch (e) { out[b.bid_id] = false; }
    }
    setVerify(out);
  };
  const openTrust = async (supplierId) => {
    if (trust[supplierId]?.open) {
      setTrust((p) => ({ ...p, [supplierId]: { ...p[supplierId], open: false } }));
      return;
    }
    const r = await api(`/suppliers/${supplierId}/trust-card?contract_id=${contractId}`);
    if (r.ok) {
      const d = await r.json();
      setTrust((p) => ({ ...p, [supplierId]: { ...d, open: true } }));
    } else {
      setMsg('No trust card available (supplier has no profile).');
    }
  };
  const suggest = async () => {
    const r = await api(`/ai/buyer-price-suggestion/${contractId}`);
    if (r.ok) setSuggestion(await r.json());
  };
  const doAward = async (e) => {
    e.preventDefault();
    const r = await post(`/contracts/${contractId}/award`, { bid_id: form.bidId, po_number: form.po, tax_id: form.tax });
    const d = await r.json();
    setMsg(r.ok ? 'Awarded.' : (typeof d.detail === 'string' ? d.detail : 'Check PO number and tax ID'));
    load();
  };
  const retryInvoice = async () => { await post(`/awards/${award.award_id}/invoice`); load(); };

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center" style={{ backgroundColor: 'var(--background)' }}>
        <div className="animate-spin rounded-full h-12 w-12 border-4 border-t-transparent" style={{ borderColor: 'var(--primary)' }}></div>
      </div>
    );
  }

  const centre = contract?.buyer_latitude != null ? [contract.buyer_latitude, contract.buyer_longitude] : [30, 10];
  const sortedMatches = [...matches].sort((x, y) => y.score - x.score);

  return (
    <DashboardLayout user={user} onLogout={handleLogout}>
      <div className="p-6 space-y-6">
        <div>
          <button onClick={() => navigate('/contracts')} className="flex items-center gap-2 text-sm font-medium mb-4"
            style={{ color: 'var(--primary)' }} data-testid="back-to-contracts-button">
            <ArrowLeft size={16} /> Back to Requests
          </button>
          <h2 className="text-2xl font-bold mb-1" style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
            {contract?.product}
          </h2>
          <p className="text-sm" style={{ color: 'var(--muted)' }}>
            {contract?.type} | {contract?.location} | Timeline: {contract?.timeline} | Reach: {contract?.reach?.type}
            {contract?.reach?.radius_km ? ` ${contract.reach.radius_km} km` : ''}
            {isOwner && contract?.target_price != null ? ` | Your private target: ${money(contract.target_price)}` : ''}
          </p>
          <p className="text-sm mt-1" data-testid="close-countdown" style={{ color: 'var(--text)' }}>
            <LockKey size={14} style={{ display: 'inline', marginRight: 4 }} />
            {contract?.round === 2 && <strong>Best-and-final round (2). </strong>}
            {revealed ? 'Closed. Bids revealed.' : `Bids sealed. Closes ${new Date(contract.close_at).toLocaleString()} (${countdown})`}
          </p>
          <p className="text-sm mt-1">
            <Link to={`/chain/${contractId}`} style={{ color: 'var(--primary)' }} data-testid="chain-link">
              <ShieldCheck size={14} style={{ display: 'inline', marginRight: 4 }} />
              Open the tamper-evident event log
            </Link>
          </p>
        </div>

        {msg && <div className="card p-3 text-sm" data-testid="status-message" style={{ color: 'var(--text)' }}>{msg}</div>}

        {isOwner && (
          <div className="flex flex-wrap gap-3">
            {!revealed && (
              <>
                {user && user.role === 'admin' && (
                  <button onClick={simulate} data-testid="simulated-supplier-button"
                    className="px-4 py-2 rounded-xl text-sm font-medium border" style={{ borderColor: 'var(--border)', color: 'var(--text)' }}>
                    Simulated supplier (admin)
                  </button>
                )}
                <button onClick={closeNow} data-testid="close-now-button"
                  className="px-4 py-2 rounded-xl text-sm font-medium border" style={{ borderColor: 'var(--border)', color: 'var(--text)' }}>
                  Close now and reveal (demo)
                </button>
              </>
            )}
            <button onClick={suggest} data-testid="ai-price-button"
              className="px-4 py-2 rounded-xl text-sm font-medium border" style={{ borderColor: 'var(--border)', color: 'var(--text)' }}>
              AI price suggestion
            </button>
          </div>
        )}

        {suggestion && (
          <div className="card p-4 text-sm" data-testid="ai-price-result" style={{ color: 'var(--text)' }}>
            <div className="font-semibold mb-1">Price suggestion (uses the request text and past real awards only)</div>
            {suggestion.suggestion
              ? <div>About {money(suggestion.suggestion.total_usd)} ({suggestion.suggestion.basis}; {suggestion.past_awards_used} past awards used)</div>
              : <div>No market data for this category.</div>}
            {suggestion.market && <div style={{ color: 'var(--muted)' }}>Public range: {money(suggestion.market.total_low_usd)} to {money(suggestion.market.total_high_usd)} ({suggestion.market.source})</div>}
            {suggestion.label && <div className="text-xs mt-1" data-testid="ai-label" style={{ color: '#92400E' }}>{suggestion.label}</div>}
            {suggestion.ai_text && <div className="mt-1">{suggestion.ai_text}</div>}
            {suggestion.ai_withheld_by_firewall && <div className="mt-1" style={{ color: '#B45309' }}>AI text withheld: the prompt would have contained private data.</div>}
          </div>
        )}

        {/* OUTREACH: buyer approves the list, then (and only then) emails go out */}
        {isOwner && proposal && !contract?.closed_at && contract?.round === 1 && (
          <div className="card p-5" data-testid="outreach-panel">
            <h3 className="text-base font-semibold mb-1" style={{ color: 'var(--text)' }}>Proposed providers to contact</h3>
            <p className="text-xs mb-3" style={{ color: 'var(--muted)' }}>
              Nothing is sent until you approve. One email per provider, with an opt-out link and a one-time sealed-bid link.
              {proposal.mode === 'shown_on_screen' ? ' No email key is set, so emails are shown below instead of sent.' : ` Sends only to the ${proposal.allowlist_size} allowlisted address(es).`}
            </p>
            <table className="w-full text-sm" style={{ color: 'var(--text)' }}>
              <tbody>
                {proposal.providers.map((p, i) => (
                  <tr key={p.supplier_id} className="border-t" style={{ borderColor: 'var(--border)' }} data-testid={`outreach-row-${i}`}>
                    <td className="py-1"><input type="checkbox" disabled={!p.selectable} checked={!!picked[p.supplier_id]}
                      onChange={(e) => setPicked({ ...picked, [p.supplier_id]: e.target.checked })} data-testid={`outreach-pick-${i}`} /></td>
                    <td>{p.name}{p.seeded ? <span className="text-xs ml-1 px-1 rounded" style={{ background: '#FEF3C7', color: '#92400E' }} title="Sample supplier shipped with the app, not a real company">Sample data</span> : null}</td><td>{p.location}</td>
                    <td>{p.has_email ? p.email_masked : 'no email on file'}{p.demo_inbox ? ' (Simulated demo inbox)' : ''}</td>
                    <td>{p.contact_status ? `contacted: ${p.contact_status}` : (p.opted_out ? 'opted out, will be skipped' : '')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <button onClick={approveOutreach} data-testid="outreach-approve-button" className="mt-3 px-4 py-2 rounded-xl text-sm font-medium text-white"
              style={{ backgroundColor: 'var(--primary)' }}>Approve and send</button>
          </div>
        )}

        {isOwner && revealed && contract?.round === 1 && !award && bids.length > 0 && (
          <div className="card p-5" data-testid="round-two-panel">
            <h3 className="text-base font-semibold mb-1" style={{ color: 'var(--text)' }}>Best-and-final round</h3>
            <p className="text-xs mb-3" style={{ color: 'var(--muted)' }}>
              One extra round, once. Every round-1 bidder gets identical information (including the lowest round-1 bid) and the new close time.
              Round-2 bids are sealed and fingerprinted the same way.
            </p>
            <label className="text-sm" style={{ color: 'var(--muted)' }}>Hours until round 2 closes </label>
            <input type="number" min="0.01" step="any" value={roundHours} onChange={(e) => setRoundHours(e.target.value)} data-testid="round-hours-input" style={{ width: 90 }} />
            <button onClick={openRoundTwo} data-testid="round-two-button" className="ml-3 px-4 py-2 rounded-xl text-sm font-medium border"
              style={{ borderColor: 'var(--border)', color: 'var(--text)' }}>Open round 2</button>
          </div>
        )}

        {isOwner && outreachState && (outreachState.outreach.length > 0 || outreachState.anchors.length > 0) && (
          <div className="card p-5 text-sm" data-testid="email-log" style={{ color: 'var(--text)' }}>
            <h3 className="text-base font-semibold mb-2">Emails</h3>
            {outreachState.outreach.map((o) => (
              <div key={o.outreach_id} className="mb-2">
                <strong>{o.kind}{o.round > 1 ? ` r${o.round}` : ''}</strong> to {o.to_masked}: {o.status}
                {o.invite_link && (
                  <button type="button" data-testid={`copy-invite-${o.outreach_id}`} className="ml-2 px-2 py-0.5 text-xs border rounded"
                    style={{ borderColor: 'var(--border)' }}
                    onClick={async () => { try { await navigator.clipboard.writeText(o.invite_link); setMsg('Invite link copied. It works once, for one sealed bid.'); } catch (e) { window.prompt('Copy this invite link', o.invite_link); } }}>
                    Copy invite link
                  </button>
                )}
                {o.screen_email && (
                  <pre className="text-xs p-2 mt-1 border" style={{ whiteSpace: 'pre-wrap', borderColor: 'var(--border)' }}>
{`To: ${o.screen_email.to}\nSubject: ${o.screen_email.subject}\n\n${o.screen_email.text}`}</pre>
                )}
              </div>
            ))}
            {outreachState.anchors.map((a) => (
              <div key={a.anchor_id} className="mb-2">
                <strong>anchor r{a.round}</strong> to {a.to_masked}: {a.status} (chain event #{a.anchor_seq}, hash {a.anchor_hash.slice(0, 16)}...)
                {a.screen_email && (
                  <pre className="text-xs p-2 mt-1 border" style={{ whiteSpace: 'pre-wrap', borderColor: 'var(--border)' }}>
{`To: ${a.screen_email.to}\nSubject: ${a.screen_email.subject}\n\n${a.screen_email.text}`}</pre>
                )}
              </div>
            ))}
          </div>
        )}

        {/* SEALED BIDS */}
        <div className="card p-5" data-testid="bids-table-section">
          <div className="flex items-center justify-between mb-3">
            <h3 className="text-base font-semibold" style={{ color: 'var(--text)' }}>Bids ({bids.length})</h3>
            {bids.some((x) => !x.sealed) && (
              <button onClick={runVerify} data-testid="verify-button"
                className="px-3 py-1 rounded-sm text-sm border" style={{ borderColor: 'var(--primary)', color: 'var(--primary)' }}>
                Verify
              </button>
            )}
          </div>
          {bids.length === 0 && <p className="text-sm" style={{ color: 'var(--muted)' }}>No bids yet.</p>}
          <div className="overflow-x-auto">
            <table className="w-full text-sm" style={{ color: 'var(--text)' }}>
              <thead>
                <tr style={{ color: 'var(--muted)' }} className="text-left">
                  <th className="py-1">Fingerprint (SHA-256)</th><th>Round</th><th>Submitted</th><th>Supplier</th><th>Amount</th><th>Timeline</th><th>Verify</th><th></th>
                </tr>
              </thead>
              <tbody>
                {bids.map((b, i) => (
                  <tr key={b.bid_id} className="border-t" style={{ borderColor: 'var(--border)' }} data-testid={`bid-row-${i}`}>
                    <td className="py-2 mono text-xs" title={b.fingerprint} data-testid={`bid-fingerprint-${i}`}>{b.fingerprint.slice(0, 16)}…{b.fingerprint.slice(-6)}</td>
                    <td>{b.round}</td>
                    <td>{new Date(b.created_at).toLocaleTimeString()}</td>
                    <td>{b.supplier_name || 'hidden'}{b.simulated ? <span className="text-xs ml-1 px-1 rounded" style={{ background: '#FEE2E2', color: '#991B1B' }}>Simulated bid</span> : null}{b.supplier_seeded ? <span className="text-xs ml-1 px-1 rounded" style={{ background: '#FEF3C7', color: '#92400E' }} title="Sample supplier shipped with the app, not a real company">Sample data</span> : null}</td>
                    <td className="mono" data-testid={`bid-amount-${i}`}>{b.sealed ? 'sealed' : money(b.amount)}</td>
                    <td>{b.sealed ? 'sealed' : b.timeline}</td>
                    <td>
                      {verify && verify[b.bid_id] !== undefined
                        ? (verify[b.bid_id] ? <span style={{ color: statusColor.passed }}>hash matches</span> : <span style={{ color: statusColor.failed }}>MISMATCH</span>)
                        : (b.sealed ? '' : '')}
                    </td>
                    <td>
                      {revealed && !b.sealed && isOwner && !award && (
                        <label className="text-xs">
                          <input type="radio" name="winner" value={b.bid_id} checked={form.bidId === b.bid_id}
                            onChange={() => setForm({ ...form, bidId: b.bid_id })} data-testid={`pick-winner-${i}`} /> Pick
                        </label>
                      )}
                      {b.status === 'awarded' && <span style={{ color: statusColor.passed }}> winner</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {verify && (
            <p className="text-xs mt-2" style={{ color: 'var(--muted)' }}>
              Recomputed in your browser from contract id, supplier id, amount in cents, timeline, notes and salt, and compared with the fingerprint published before close.
            </p>
          )}
        </div>

        {/* AWARD */}
        {revealed && isOwner && !award && bids.length > 0 && (
          <form onSubmit={doAward} className="card p-5 space-y-3" data-testid="award-form">
            <h3 className="text-base font-semibold" style={{ color: 'var(--text)' }}>Award</h3>
            <p className="text-xs" style={{ color: 'var(--muted)' }}>
              Pick a bid above. Award fee: 1% of the award, capped at $500, invoiced net 30.
            </p>
            <div className="grid-2">
              <div><label style={{ color: 'var(--muted)' }}>PO number</label>
                <input data-testid="po-input" required maxLength={140} value={form.po} onChange={(e) => setForm({ ...form, po: e.target.value })} /></div>
              <div><label style={{ color: 'var(--muted)' }}>Tax ID</label>
                <input data-testid="taxid-input" required maxLength={140} value={form.tax} onChange={(e) => setForm({ ...form, tax: e.target.value })} /></div>
            </div>
            <button type="submit" disabled={!form.bidId} data-testid="award-button"
              className="px-4 py-2 rounded-xl text-sm font-medium text-white flex items-center gap-2"
              style={{ backgroundColor: 'var(--primary)', opacity: form.bidId ? 1 : 0.5 }}>
              <CheckCircle size={16} weight="bold" /> Award selected bid
            </button>
          </form>
        )}

        {award && (
          <div className="card p-5 text-sm space-y-1" data-testid="contract-record" style={{ color: 'var(--text)' }}>
            <h3 className="text-base font-semibold">Contract record</h3>
            <div>Winner: {award.supplier_name}{award.simulated_supplier ? ' (Simulated supplier / Sample data)' : ''}</div>
            <div>Awarded amount: {money(award.amount_cents / 100)}</div>
            <div>Award fee: {money(award.fee_cents / 100)} ({award.fee_rule}), terms: Net 30</div>
            {award.po_number && <div>PO number: {award.po_number} | Tax ID: {award.tax_id}</div>}
            {award.invoice && (
              <div data-testid="invoice-status">
                Invoice: {award.invoice.status === 'created'
                  ? <>{award.invoice.invoice_id} ({award.invoice.invoice_status}) {award.invoice.hosted_invoice_url && <a href={award.invoice.hosted_invoice_url} target="_blank" rel="noreferrer" style={{ color: 'var(--primary)' }}>view</a>}</>
                  : <>not created: {award.invoice.error || award.invoice.status} {isOwner && <button onClick={retryInvoice} className="underline">retry</button>}</>}
              </div>
            )}
          </div>
        )}

        {/* MAP */}
        <div className="card p-4" data-testid="bids-map-section">
          <div className="flex items-center gap-2 mb-3">
            <MapPin size={20} weight="fill" style={{ color: 'var(--primary)' }} />
            <h3 className="text-base font-semibold" style={{ color: 'var(--text)' }}>Matched suppliers</h3>
          </div>
          <div style={{ height: '320px', borderRadius: '12px', overflow: 'hidden' }}>
            <MapContainer center={centre} zoom={contract?.reach?.type === 'radius' ? 5 : 3} style={{ height: '100%', width: '100%' }}>
              <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" attribution="&copy; OpenStreetMap" />
              {vendors.map((v) => (
                <Marker key={v.user_id} position={[v.latitude, v.longitude]}
                  icon={createColorIcon({ green: '#10B981', yellow: '#FBBF24' }[v.color] || '#3B82F6')}>
                  <Popup><div style={{ color: '#000' }}><strong>{v.name}</strong><br />{v.location}</div></Popup>
                </Marker>
              ))}
            </MapContainer>
          </div>
        </div>

        {/* MATCHED SUPPLIERS + TRUST CARDS */}
        <div data-testid="vendor-list-section">
          <h3 className="text-base font-semibold mb-4" style={{ color: 'var(--text)' }}>Matched suppliers ({matches.length})</h3>
          {matches.length === 0 && <p className="text-sm" style={{ color: 'var(--muted)' }}>No suppliers within this request's reach and category.</p>}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {sortedMatches.map((m, index) => {
              const v = vendors.find((x) => x.user_id === m.supplier_id) || {};
              const card = trust[m.supplier_id];
              return (
                <div key={m.match_id} className="card p-5" data-testid={`vendor-card-${index}`}>
                  <div className="flex items-start justify-between mb-2">
                    <div>
                      <h4 className="text-base font-semibold" style={{ color: 'var(--text)' }}>{m.supplier_name}{m.seeded ? <span className="text-xs ml-1 px-1 rounded" style={{ background: '#FEF3C7', color: '#92400E' }} title="Sample supplier shipped with the app, not a real company">Sample data</span> : null}</h4>
                      <p className="text-xs" style={{ color: 'var(--muted)' }}>{v.location}</p>
                    </div>
                    <div className="flex items-center gap-1 text-xs" style={{ color: 'var(--muted)' }} title="self-declared or demo value, unverified">
                      <Star size={14} weight="fill" style={{ color: '#FBBF24' }} /> {m.seeded ? 'Sample data' : (v.rating ?? 'n/a') + ' (unverified)'}
                    </div>
                  </div>
                  <div className="text-sm mb-2" style={{ color: 'var(--muted)' }}>
                    Match score {m.score} | {m.distance_km != null ? `${Math.round(m.distance_km)} km away` : 'distance n/a'}
                  </div>
                  {isOwner && (
                    <button onClick={() => openTrust(m.supplier_id)} className="text-sm underline" data-testid={`trust-button-${index}`}
                      style={{ color: 'var(--primary)' }}>
                      {card?.open ? 'Hide trust card' : 'Trust card'}
                    </button>
                  )}
                  {card?.open && (
                    <ul className="mt-3 space-y-1 text-xs" data-testid={`trust-card-${index}`}>
                      {card.checks.map((c) => (
                        <li key={c.check} style={{ color: statusColor[c.status] }}>
                          <strong>{c.check}</strong>: {c.status}{c.status === 'unverified' ? ' (not checked)' : ''} <span style={{ color: 'var(--muted)' }}>{c.detail}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </DashboardLayout>
  );
};

export default BidsView;
