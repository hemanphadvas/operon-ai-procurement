import React, { useState, useEffect } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import DashboardLayout from '../components/DashboardLayout';
import { TrendUp, Users, CheckCircle, CurrencyDollar, Sparkle, Clock } from '@phosphor-icons/react';
import { MapContainer, TileLayer, Marker, Popup, Circle } from 'react-leaflet';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';

// Fix Leaflet icon issue
delete L.Icon.Default.prototype._getIconUrl;
L.Icon.Default.mergeOptions({
  iconRetinaUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.7.1/images/marker-icon-2x.png',
  iconUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.7.1/images/marker-icon.png',
  shadowUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.7.1/images/marker-shadow.png',
});

// Custom marker icons for different statuses
const createColorIcon = (color) => {
  return L.divIcon({
    className: 'custom-marker',
    html: `<div style="background-color: ${color}; width: 20px; height: 20px; border-radius: 50%; border: 3px solid white; box-shadow: 0 2px 4px rgba(0,0,0,0.3);"></div>`,
    iconSize: [20, 20],
    iconAnchor: [10, 10]
  });
};

// Relative on purpose: /api is served by the same origin (CRA proxy in dev, Vercel rewrite in production).
const BACKEND_URL = '';

const BuyerDashboard = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const [user, setUser] = useState(location.state?.user || null);
  const [loading, setLoading] = useState(!user);
  
  // REAL DATA STATE (no mocks)
  const [liveMetrics, setLiveMetrics] = useState(null);
  const [mapVendors, setMapVendors] = useState([]);
  const [bestSupplier, setBestSupplier] = useState(null);
  const [activityFeed, setActivityFeed] = useState([]);
  const [contracts, setContracts] = useState([]);
  const [billingBusy, setBillingBusy] = useState(false);
  const [billingMsg, setBillingMsg] = useState('');
  const [summary, setSummary] = useState(null);
  const [slaResult, setSlaResult] = useState({});

  useEffect(() => {
    if (!user) {
      checkAuth();
    } else {
      loadAllRealData();
      // Refresh data every 10 seconds for real-time updates
      const interval = setInterval(loadAllRealData, 10000);
      return () => clearInterval(interval);
    }
  }, []);

  const checkAuth = async () => {
    try {
      const response = await fetch(`${BACKEND_URL}/api/auth/me`, {
        credentials: 'include'
      });

      if (!response.ok) {
        navigate('/');
        return;
      }

      const userData = await response.json();
      setUser(userData);
      setLoading(false);
      loadAllRealData();
    } catch (error) {
      navigate('/');
    }
  };

  const loadAllRealData = async () => {
    try {
      fetch(`${BACKEND_URL}/api/billing/summary`, { credentials: 'include' })
        .then(r => r.ok ? r.json() : null).then(d => d && setSummary(d)).catch(() => {});
      const [metricsRes, vendorsRes, activityRes, contractsRes] = await Promise.all([
        fetch(`${BACKEND_URL}/api/metrics/live`, { credentials: 'include' }),
        fetch(`${BACKEND_URL}/api/map/vendors`, { credentials: 'include' }),
        fetch(`${BACKEND_URL}/api/activity/feed?limit=10`, { credentials: 'include' }),
        fetch(`${BACKEND_URL}/api/contracts`, { credentials: 'include' })
      ]);

      if (metricsRes.ok) {
        const metricsData = await metricsRes.json();
        setLiveMetrics(metricsData);
      }

      if (vendorsRes.ok) {
        const vendorsData = await vendorsRes.json();
        setMapVendors(vendorsData.vendors);
      }

      if (activityRes.ok) {
        const activityData = await activityRes.json();
        setActivityFeed(activityData.activities);
      }

      if (contractsRes.ok) {
        const contractsData = await contractsRes.json();
        setContracts(contractsData);
        
        // Get best supplier for first active contract
        const activeContract = contractsData.find(c => c.status === 'bidding');
        if (activeContract) {
          const bestRes = await fetch(`${BACKEND_URL}/api/ai/best-supplier/${activeContract.contract_id}`, {
            credentials: 'include'
          });
          if (bestRes.ok) {
            const bestData = await bestRes.json();
            setBestSupplier(bestData);
          }
        }
      }
    } catch (error) {
      console.error('Failed to load real data:', error);
    }
  };

  const runSlaCheck = async (contractId) => {
    const r = await fetch(`${BACKEND_URL}/api/contracts/${contractId}/sla-check?demo=true`, { method: 'POST', credentials: 'include' });
    const d = await r.json().catch(() => ({}));
    setSlaResult((p) => ({ ...p, [contractId]: r.ok ? d : { status: 'error', error: d.detail } }));
    loadAllRealData();
  };

  const money = (cents) => (cents == null ? 'n/a' : `$${(cents / 100).toLocaleString('en-US', { minimumFractionDigits: 2 })}`);

  const startCheckout = async () => {
    setBillingBusy(true);
    setBillingMsg('');
    try {
      const r = await fetch(`${BACKEND_URL}/api/billing/checkout`, { method: 'POST', credentials: 'include' });
      const data = await r.json();
      if (r.ok && data.url) {
        window.location.href = data.url;
        return;
      }
      setBillingMsg(data.detail || 'Could not start checkout');
    } catch (e) {
      setBillingMsg('Could not reach the server');
    } finally {
      setBillingBusy(false);
    }
  };

  useEffect(() => {
    // After returning from Stripe the webhook may land a moment later: poll briefly.
    if (new URLSearchParams(window.location.search).get('checkout') !== 'success') return;
    setBillingMsg('Payment received. Waiting for confirmation...');
    let tries = 0;
    const t = setInterval(async () => {
      tries += 1;
      const r = await fetch(`${BACKEND_URL}/api/auth/me`, { credentials: 'include' });
      if (r.ok) {
        const u = await r.json();
        if (u.subscription_status === 'active') {
          setUser(u);
          setBillingMsg('Subscription active.');
          clearInterval(t);
        }
      }
      if (tries >= 20) { setBillingMsg('Still waiting for Stripe confirmation. Refresh in a moment.'); clearInterval(t); }
    }, 1500);
    return () => clearInterval(t);
  }, []);

  const handleLogout = async () => {
    try {
      await fetch(`${BACKEND_URL}/api/auth/logout`, {
        method: 'POST',
        credentials: 'include'
      });
      navigate('/');
    } catch (error) {
      navigate('/');
    }
  };

  const formatTimeAgo = (timestamp) => {
    const date = new Date(timestamp);
    const seconds = Math.floor((new Date() - date) / 1000);
    if (seconds < 60) return 'Just now';
    const minutes = Math.floor(seconds / 60);
    if (minutes < 60) return `${minutes}m ago`;
    const hours = Math.floor(minutes / 60);
    if (hours < 24) return `${hours}h ago`;
    return `${Math.floor(hours / 24)}d ago`;
  };

  const getActivityIcon = (eventType) => {
    switch (eventType) {
      case 'contract_created': return '📄';
      case 'bid_submitted': return '💰';
      case 'vendor_invited': return '📨';
      default: return '•';
    }
  };

  if (loading) {
    return (
      <div className='min-h-screen flex items-center justify-center' style={{ backgroundColor: 'var(--background)' }}>
        <div className='animate-spin rounded-full h-12 w-12 border-4 border-t-transparent' style={{ borderColor: 'var(--primary)' }}></div>
      </div>
    );
  }

  return (
    <DashboardLayout user={user} onLogout={handleLogout}>
      <div className='p-6 space-y-6'>
        {/* LIVE METRICS - REAL DATA ONLY */}
        <div className='grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4'>
          <div className='card p-5' data-testid='metric-total-invites'>
            <div className='flex items-center justify-between mb-3'>
              <Users size={28} style={{ color: 'var(--primary)' }} weight='fill' />
            </div>
            <div className='text-3xl font-bold mb-1 mono' style={{ color: 'var(--text)' }}>
              {liveMetrics?.total_invites || 0}
            </div>
            <div className='text-sm uppercase tracking-wider' style={{ color: 'var(--muted)' }}>
              Vendors Invited
            </div>
          </div>

          <div className='card p-5' data-testid='metric-total-bids'>
            <div className='flex items-center justify-between mb-3'>
              <CheckCircle size={28} style={{ color: 'var(--primary)' }} weight='fill' />
            </div>
            <div className='text-3xl font-bold mb-1 mono' style={{ color: 'var(--text)' }}>
              {liveMetrics?.total_bids || 0}
            </div>
            <div className='text-sm uppercase tracking-wider' style={{ color: 'var(--muted)' }}>
              Bids Received
            </div>
          </div>

          <div className='card p-5' data-testid='metric-response-rate'>
            <div className='flex items-center justify-between mb-3'>
              <TrendUp size={28} style={{ color: '#FBBF24' }} weight='fill' />
            </div>
            <div className='text-3xl font-bold mb-1 mono' style={{ color: 'var(--text)' }}>
              {liveMetrics?.response_rate || 0}%
            </div>
            <div className='text-sm uppercase tracking-wider' style={{ color: 'var(--muted)' }}>
              Response Rate
            </div>
          </div>

          <div className='card p-5' data-testid='metric-avg-bid'>
            <div className='flex items-center justify-between mb-3'>
              <CurrencyDollar size={28} style={{ color: 'var(--primary)' }} weight='fill' />
            </div>
            <div className='text-3xl font-bold mb-1 mono' style={{ color: 'var(--text)' }}>
              ${liveMetrics?.avg_bid_price?.toLocaleString('en-US') || 0}
            </div>
            <div className='text-sm uppercase tracking-wider' style={{ color: 'var(--muted)' }}>
              Avg Bid Price
            </div>
          </div>
        </div>

        {/* PLAN AND CREDITS */}
        <div className='card p-5 flex flex-wrap items-center justify-between gap-4' data-testid='billing-card'>
          <div className='flex gap-10'>
            <div>
              <div className='text-sm uppercase tracking-wider' style={{ color: 'var(--muted)' }}>Plan</div>
              <div className='text-xl font-bold' style={{ color: 'var(--text)' }} data-testid='plan-name'>
                {user?.subscription_status === 'active' ? 'Buyer Pro ($99/month)' : 'Free'}
              </div>
            </div>
            <div>
              <div className='text-sm uppercase tracking-wider' style={{ color: 'var(--muted)' }}>Credits</div>
              <div className='text-xl font-bold mono' style={{ color: 'var(--text)' }} data-testid='credits-balance'>
                {summary?.credits ? summary.credits.available_credits : 'n/a'}
              </div>
              <div className='text-xs' style={{ color: 'var(--muted)' }}>
                {summary?.credits ? 'from Stripe' : (summary?.credits_error ? `Stripe: ${summary.credits_error}` : 'subscribe to get credits')}
              </div>
            </div>
          </div>
          <div className='flex items-center gap-3'>
            {billingMsg && <span className='text-sm' style={{ color: 'var(--muted)' }}>{billingMsg}</span>}
            {user?.subscription_status !== 'active' && (
              <button
                onClick={startCheckout}
                disabled={billingBusy}
                className='px-4 py-2 rounded-xl text-sm font-medium text-white'
                style={{ backgroundColor: 'var(--primary)', opacity: billingBusy ? 0.6 : 1 }}
                data-testid='subscribe-button'
              >
                {billingBusy ? 'Opening Stripe...' : 'Subscribe: $99/month (test mode)'}
              </button>
            )}
          </div>
        </div>

        {summary?.usage && (
          <div className='card p-5' data-testid='usage-card'>
            <div className='flex flex-wrap gap-10 mb-4'>
              <div>
                <div className='text-sm uppercase tracking-wider' style={{ color: 'var(--muted)' }}>Requests posted (metered)</div>
                <div className='text-2xl font-bold mono' data-testid='count-requests' style={{ color: 'var(--text)' }}>{summary.usage.requests_posted}</div>
                <div className='text-xs' style={{ color: 'var(--muted)' }}>{money(summary.unit_prices_cents.requests_posted)} each</div>
              </div>
              <div>
                <div className='text-sm uppercase tracking-wider' style={{ color: 'var(--muted)' }}>Valid quotes (metered)</div>
                <div className='text-2xl font-bold mono' data-testid='count-quotes' style={{ color: 'var(--text)' }}>{summary.usage.valid_quotes}</div>
                <div className='text-xs' style={{ color: 'var(--muted)' }}>{money(summary.unit_prices_cents.valid_quotes)} each</div>
              </div>
              {(summary.usage.failed_to_send > 0 || summary.usage.not_billed > 0) && (
                <div className='text-xs self-end' style={{ color: 'var(--muted)' }}>
                  {summary.usage.failed_to_send} waiting to send, {summary.usage.not_billed} not billed (no active subscription)
                </div>
              )}
            </div>
            <div className='text-sm uppercase tracking-wider mb-2' style={{ color: 'var(--muted)' }}>Upcoming invoice (Stripe preview)</div>
            {summary.invoice_preview ? (
              <div data-testid='invoice-preview'>
                {summary.invoice_preview.lines.map((l, i) => (
                  <div key={i} className='flex justify-between text-sm py-1' style={{ color: 'var(--text)' }}>
                    <span>{l.description}</span><span className='mono'>{money(l.amount_cents)}</span>
                  </div>
                ))}
                <div className='flex justify-between text-sm font-bold pt-2 border-t' style={{ borderColor: 'var(--border)', color: 'var(--text)' }}>
                  <span>Amount due</span><span className='mono'>{money(summary.invoice_preview.amount_due_cents)}</span>
                </div>
              </div>
            ) : (
              <div className='text-sm' style={{ color: 'var(--muted)' }}>
                {summary.invoice_preview_error ? `Unavailable: ${summary.invoice_preview_error}` : 'Subscribe to see an invoice preview'}
              </div>
            )}
          </div>
        )}

        <div className='grid grid-cols-1 lg:grid-cols-3 gap-6'>
          {/* MAP-FIRST OPERATIONAL VIEW - REAL VENDOR LOCATIONS */}
          <div className='lg:col-span-2 card p-6'>
            <h3 className='text-lg font-semibold mb-4' style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
              Live Vendor Map
            </h3>
            <div className='mb-4 flex gap-4 text-sm' style={{ color: 'var(--muted)' }}>
              <div className='flex items-center gap-2'>
                <div style={{ width: 12, height: 12, borderRadius: '50%', backgroundColor: '#10B981' }}></div>
                Bid Submitted
              </div>
              <div className='flex items-center gap-2'>
                <div style={{ width: 12, height: 12, borderRadius: '50%', backgroundColor: '#FBBF24' }}></div>
                Invited
              </div>
              <div className='flex items-center gap-2'>
                <div style={{ width: 12, height: 12, borderRadius: '50%', backgroundColor: '#3B82F6' }}></div>
                Matched
              </div>
            </div>
            <div style={{ height: '500px', borderRadius: '16px', overflow: 'hidden' }}>
              <MapContainer
                center={[30, 10]}
                zoom={2}
                style={{ height: '100%', width: '100%' }}
              >
                <TileLayer
                  url='https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png'
                  attribution='&copy; OpenStreetMap'
                />
                {mapVendors.map((vendor, index) => {
                  const markerColor = { green: '#10B981', yellow: '#FBBF24' }[vendor.color] || '#3B82F6';
                  return (
                    <Marker 
                      key={index} 
                      position={[vendor.latitude, vendor.longitude]}
                      icon={createColorIcon(markerColor)}
                    >
                      <Popup>
                        <div style={{ color: '#000' }}>
                          <strong>{vendor.name}</strong><br />
                          {vendor.location}<br />
                          {vendor.seeded ? 'Sample data supplier' : `Rating: ${vendor.rating}/5`}
                        </div>
                      </Popup>
                    </Marker>
                  );
                })}
              </MapContainer>
            </div>
          </div>

          {/* RIGHT COLUMN */}
          <div className='space-y-6'>
            {/* AI BEST SUPPLIER - REAL CALCULATION */}
            {bestSupplier?.best_supplier && (
              <div className='card p-6' style={{ borderColor: 'var(--primary)' }}>
                <div className='flex items-center gap-2 mb-4'>
                  <Sparkle size={24} weight='fill' style={{ color: 'var(--primary)' }} />
                  <h3 className='text-lg font-semibold' style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
                    Best Supplier Right Now
                  </h3>
                </div>
                <div className='mb-4'>
                  <div className='text-xl font-bold mb-2' style={{ color: 'var(--text)' }}>
                    {bestSupplier.best_supplier.supplier_name}
                  </div>
                  <div className='text-3xl font-bold mono mb-2' style={{ color: 'var(--primary)' }}>
                    {bestSupplier.score}%
                  </div>
                  <div className='text-sm' style={{ color: 'var(--muted)' }}>
                    {bestSupplier.reason}
                  </div>
                </div>
                <div className='pt-3 border-t' style={{ borderColor: 'var(--border)' }}>
                  <div className='text-sm text-right' style={{ color: 'var(--muted)' }}>
                    Bid: <span className='font-bold mono' style={{ color: 'var(--text)' }}>
                      {bestSupplier.best_supplier.amount != null ? `$${bestSupplier.best_supplier.amount.toLocaleString('en-US')}` : 'sealed'}
                    </span>
                  </div>
                </div>
              </div>
            )}

            {/* LIVE ACTIVITY FEED - REAL EVENTS */}
            <div className='card p-6'>
              <div className='flex items-center gap-2 mb-4'>
                <Clock size={20} weight='fill' style={{ color: 'var(--primary)' }} />
                <h3 className='text-lg font-semibold' style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
                  Live Activity
                </h3>
              </div>
              <div className='space-y-3 max-h-96 overflow-y-auto'>
                {activityFeed.map((activity, index) => (
                  <div
                    key={activity.activity_id || index}
                    className='p-3 rounded-sm border'
                    style={{ borderColor: 'var(--border)' }}
                    data-testid={`activity-${index}`}
                  >
                    <div className='flex items-start gap-3'>
                      <span className='text-xl'>{getActivityIcon(activity.event_type)}</span>
                      <div className='flex-1 min-w-0'>
                        <div className='text-sm font-medium' style={{ color: 'var(--text)' }}>
                          {activity.event_type === 'contract_created' && `New contract: ${activity.details.product}`}
                          {activity.event_type === 'bid_submitted' && `${activity.details.simulated ? 'Simulated sealed bid' : 'Sealed bid submitted'}${activity.details.amount != null ? `: $${activity.details.amount.toLocaleString()}` : ''}`}
                          {activity.event_type === 'vendor_invited' && 'Vendor invited to contract'}
                        </div>
                        <div className='text-xs mt-1' style={{ color: 'var(--muted)' }}>
                          {formatTimeAgo(activity.timestamp)}
                        </div>
                      </div>
                    </div>
                  </div>
                ))}
                {activityFeed.length === 0 && (
                  <div className='text-center py-8 text-sm' style={{ color: 'var(--muted)' }}>
                    Create a contract to see live activity
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>

        {/* RECENT CONTRACTS - REAL DATA */}
        <div className='card p-6'>
          <div className='flex items-center justify-between mb-4'>
            <h3 className='text-lg font-semibold' style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
              Recent Contracts
            </h3>
            <button
              onClick={() => navigate('/contracts')}
              className='text-sm font-medium'
              style={{ color: 'var(--primary)' }}
            >
              View All →
            </button>
          </div>
          <div className='space-y-3'>
            {contracts.slice(0, 5).map((contract) => (
              <div
                key={contract.contract_id}
                className='p-4 rounded-sm border hover:shadow-sm transition-shadow'
                style={{ borderColor: 'var(--border)' }}
              >
                <div className='flex items-center justify-between'>
                  <div className='flex-1'>
                    <div className='font-medium mb-1' style={{ color: 'var(--text)' }}>{contract.product}</div>
                    <div className='text-sm' style={{ color: 'var(--muted)' }}>
                      {contract.type} | {contract.quantity_or_hours} {contract.type === 'service' ? 'hours' : 'units'} | {contract.location} | ${contract.target_price != null ? contract.target_price.toLocaleString('en-US') : 'n/a'}
                    </div>
                    {slaResult[contract.contract_id] && (
                      <div className='text-xs mt-1' style={{ color: 'var(--muted)' }} data-testid={`sla-result-${contract.contract_id}`}>
                        {slaResult[contract.contract_id].status === 'issued' && `Credit note ${slaResult[contract.contract_id].credit_note_id} issued (${slaResult[contract.contract_id].valid_quotes} valid quotes)`}
                        {slaResult[contract.contract_id].status === 'met' && `Guarantee met (${slaResult[contract.contract_id].valid_quotes} valid quotes), no credit`}
                        {slaResult[contract.contract_id].status === 'owed_not_issued' && `Credit owed but not issued: ${slaResult[contract.contract_id].error}`}
                        {slaResult[contract.contract_id].status === 'error' && `Error: ${slaResult[contract.contract_id].error}`}
                      </div>
                    )}
                  </div>
                  <div className='flex items-center gap-3'>
                    <button
                      onClick={() => runSlaCheck(contract.contract_id)}
                      className='text-xs px-2 py-1 rounded-sm border'
                      style={{ borderColor: 'var(--border)', color: 'var(--text)' }}
                      data-testid={`sla-demo-${contract.contract_id}`}
                      title='Demo: treat the 7-day window as elapsed and credit the request fee if fewer than 3 valid quotes'
                    >
                      Demo: 7-day quote check
                    </button>
                    <span className={`badge badge-${contract.status}`}>{contract.status}</span>
                  </div>
                </div>
              </div>
            ))}
            {contracts.length === 0 && (
              <div className='text-center py-8'>
                <p className='text-sm mb-3' style={{ color: 'var(--muted)' }}>Post your first contract to get started</p>
                <button
                  onClick={() => navigate('/create-contract')}
                  className='px-4 py-2 rounded-xl text-sm font-medium text-white'
                  style={{ backgroundColor: 'var(--primary)' }}
                  data-testid='create-first-contract-button'
                >
                  + Create Contract
                </button>
              </div>
            )}
          </div>
        </div>
      </div>
    </DashboardLayout>
  );
};

export default BuyerDashboard;
