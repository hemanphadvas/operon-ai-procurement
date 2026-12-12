import React, { useState, useEffect } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import { SignOut, Package, Plus, Bell, BellSlash } from '@phosphor-icons/react';

// Relative on purpose: /api is served by the same origin (CRA proxy in dev, Vercel rewrite in production).
const BACKEND_URL = '';

const SupplierDashboard = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const [user, setUser] = useState(location.state?.user || null);
  const [loading, setLoading] = useState(!user);
  const [matches, setMatches] = useState([]);
  const [myBids, setMyBids] = useState([]);
  const [inbox, setInbox] = useState({ unread: 0, items: [] });
  const [suggestion, setSuggestion] = useState(null);
  const [bidError, setBidError] = useState('');
  const [hasProfile, setHasProfile] = useState(false);
  const [showProfileForm, setShowProfileForm] = useState(false);
  const [showBidForm, setShowBidForm] = useState(false);
  const [selectedMatch, setSelectedMatch] = useState(null);
  const [notificationMode, setNotificationMode] = useState('real-time');

  const [profileData, setProfileData] = useState({
    goods: '',
    services: '',
    city: '',
    region: '',
    country: '',
    latitude: '',
    longitude: '',
    capacity: '',
    unit_cost: '',
    margin_pct: '',
    company_name: ''
  });

  const [bidData, setBidData] = useState({
    amount: '',
    timeline: '',
    notes: ''
  });

  useEffect(() => {
    if (!user) {
      checkAuth();
    } else {
      loadSupplierData();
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
      loadSupplierData();
    } catch (error) {
      navigate('/');
    }
  };

  const loadSupplierData = async () => {
    try {
      // Check if profile exists
      const profileRes = await fetch(`${BACKEND_URL}/api/suppliers/profile`, {
        credentials: 'include'
      });

      if (profileRes.ok) {
        setHasProfile(true);
        loadMatches();
        loadBids();
        loadInbox();
        loadNotificationPreferences();
      } else {
        setHasProfile(false);
        setShowProfileForm(true);
      }
    } catch (error) {
      console.error('Failed to load supplier data:', error);
    }
  };

  const loadMatches = async () => {
    try {
      const response = await fetch(`${BACKEND_URL}/api/matches`, {
        credentials: 'include'
      });

      if (response.ok) {
        const data = await response.json();
        setMatches(data);
      }
    } catch (error) {
      console.error('Failed to load matches:', error);
    }
  };

  const loadInbox = async () => {
    try {
      const r = await fetch(`${BACKEND_URL}/api/inbox`, { credentials: 'include' });
      if (r.ok) setInbox(await r.json());
    } catch (e) { /* ignore */ }
  };

  const markRead = async (id) => {
    await fetch(`${BACKEND_URL}/api/inbox/${id}/read`, { method: 'POST', credentials: 'include' });
    loadInbox();
  };

  const getSuggestion = async (contractId) => {
    const r = await fetch(`${BACKEND_URL}/api/ai/supplier-bid-suggestion/${contractId}`, { credentials: 'include' });
    if (r.ok) setSuggestion(await r.json());
  };

  const loadBids = async () => {
    try {
      const response = await fetch(`${BACKEND_URL}/api/bids`, {
        credentials: 'include'
      });

      if (response.ok) {
        const data = await response.json();
        setMyBids(data);
      }
    } catch (error) {
      console.error('Failed to load bids:', error);
    }
  };

  const loadNotificationPreferences = async () => {
    try {
      const response = await fetch(`${BACKEND_URL}/api/notifications/preferences`, {
        credentials: 'include'
      });

      if (response.ok) {
        const data = await response.json();
        setNotificationMode(data.mode);
      }
    } catch (error) {
      console.error('Failed to load notification preferences:', error);
    }
  };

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

  const handleCreateProfile = async (e) => {
    e.preventDefault();
    try {
      const response = await fetch(`${BACKEND_URL}/api/suppliers/profile`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({
          offers: {
            goods_categories: profileData.goods.split(',').map(c => c.trim()).filter(Boolean),
            service_categories: profileData.services.split(',').map(c => c.trim()).filter(Boolean)
          },
          city: profileData.city,
          region: profileData.region || null,
          country: profileData.country,
          latitude: parseFloat(profileData.latitude),
          longitude: parseFloat(profileData.longitude),
          capacity: parseInt(profileData.capacity),
          company_name: profileData.company_name,
          unit_cost: profileData.unit_cost ? parseFloat(profileData.unit_cost) : null,
          margin_pct: profileData.margin_pct ? parseFloat(profileData.margin_pct) : null
        })
      });

      if (response.ok) {
        setHasProfile(true);
        setShowProfileForm(false);
        loadSupplierData();
      }
    } catch (error) {
      console.error('Failed to create profile:', error);
    }
  };

  const handleSubmitBid = async (e) => {
    e.preventDefault();
    try {
      const response = await fetch(`${BACKEND_URL}/api/bids`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({
          contract_id: selectedMatch.contract_id,
          amount: parseFloat(bidData.amount),
          timeline: bidData.timeline,
          notes: bidData.notes
        })
      });

      if (!response.ok) {
        const d = await response.json().catch(() => ({}));
        setBidError(typeof d.detail === 'string' ? d.detail : 'Bid was not accepted. Check the amount and timeline.');
        return;
      }
      if (response.ok) {
        setBidError('');
        setShowBidForm(false);
        setBidData({ amount: '', timeline: '', notes: '' });
        setSelectedMatch(null);
        setSuggestion(null);
        loadBids();
      }
    } catch (error) {
      console.error('Failed to submit bid:', error);
    }
  };

  const toggleNotificationMode = async () => {
    const newMode = notificationMode === 'real-time' ? 'batch' : 'real-time';
    try {
      const response = await fetch(`${BACKEND_URL}/api/notifications/preferences`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ mode: newMode })
      });

      if (response.ok) {
        setNotificationMode(newMode);
      }
    } catch (error) {
      console.error('Failed to update notification preferences:', error);
    }
  };

  const startBid = (match) => {
    setSelectedMatch(match);
    setShowBidForm(true);
  };

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-white">
        <div className="animate-spin rounded-full h-12 w-12 border-4 border-[#002FA7] border-t-transparent"></div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[#F8F9FA]">
      {/* Header */}
      <header className="bg-white border-b border-[#E4E4E7] sticky top-0 z-50">
        <div className="max-w-7xl mx-auto px-6 py-4 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <Package size={32} weight="bold" className="text-[#002FA7]" />
            <h1 className="text-2xl font-bold text-[#002FA7]" style={{ fontFamily: 'Cabinet Grotesk, sans-serif' }}>
              Operon Supplier
            </h1>
          </div>
          <div className="flex items-center gap-4">
            <button
              data-testid="notification-toggle-button"
              onClick={toggleNotificationMode}
              className="flex items-center gap-2 px-4 py-2 border border-[#E4E4E7] hover:border-[#002FA7] rounded-sm transition-all"
            >
              {notificationMode === 'real-time' ? <Bell size={18} /> : <BellSlash size={18} />}
              <span className="text-sm">{notificationMode === 'real-time' ? 'Real-time' : 'Batch'}</span>
            </button>
            <span className="text-sm text-[#52525B]">{user?.name}</span>
            <button
              data-testid="logout-button"
              onClick={handleLogout}
              className="flex items-center gap-2 px-4 py-2 border border-[#E4E4E7] hover:border-[#002FA7] rounded-sm transition-all"
            >
              <SignOut size={18} />
              <span className="text-sm">Logout</span>
            </button>
          </div>
        </div>
      </header>

      <div className="max-w-7xl mx-auto px-6 py-8">
        {/* Profile Form */}
        {showProfileForm && (
          <div className="bg-white border border-[#E4E4E7] rounded-sm p-8 mb-8">
            <h2 className="text-2xl font-semibold mb-6" style={{ fontFamily: 'Cabinet Grotesk, sans-serif' }}>
              Create Supplier Profile
            </h2>
            <form onSubmit={handleCreateProfile} className="space-y-4">
              <div>
                <label>Company Name</label>
                <input
                  data-testid="profile-company-input"
                  type="text"
                  value={profileData.company_name}
                  onChange={(e) => setProfileData({ ...profileData, company_name: e.target.value })}
                />
              </div>
              <div>
                <label>Goods categories (comma-separated)</label>
                <input data-testid="profile-goods-input" type="text" placeholder="e.g., Steel & Metals, Electronics"
                  value={profileData.goods} onChange={(e) => setProfileData({ ...profileData, goods: e.target.value })} />
              </div>
              <div>
                <label>Service categories (comma-separated)</label>
                <input data-testid="profile-services-input" type="text" placeholder="e.g., Logistics & Freight"
                  value={profileData.services} onChange={(e) => setProfileData({ ...profileData, services: e.target.value })} />
              </div>
              <div className="grid grid-cols-3 gap-4">
                <div><label>City</label>
                  <input data-testid="profile-city-input" required value={profileData.city}
                    onChange={(e) => setProfileData({ ...profileData, city: e.target.value })} /></div>
                <div><label>Region</label>
                  <input data-testid="profile-region-input" value={profileData.region}
                    onChange={(e) => setProfileData({ ...profileData, region: e.target.value })} /></div>
                <div><label>Country</label>
                  <input data-testid="profile-country-input" required value={profileData.country}
                    onChange={(e) => setProfileData({ ...profileData, country: e.target.value })} /></div>
              </div>
              <div className="grid grid-cols-2 gap-4">
                <div><label>Latitude</label>
                  <input data-testid="profile-lat-input" type="number" step="any" required value={profileData.latitude}
                    onChange={(e) => setProfileData({ ...profileData, latitude: e.target.value })} /></div>
                <div><label>Longitude</label>
                  <input data-testid="profile-lon-input" type="number" step="any" required value={profileData.longitude}
                    onChange={(e) => setProfileData({ ...profileData, longitude: e.target.value })} /></div>
              </div>
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label>Capacity (units, or hours for services)</label>
                  <input
                    data-testid="profile-capacity-input"
                    type="number"
                    required
                    value={profileData.capacity}
                    onChange={(e) => setProfileData({ ...profileData, capacity: e.target.value })}
                  />
                </div>
                <div>
                  <label>Your unit cost, USD per unit or hour (private, optional)</label>
                  <input data-testid="profile-unit-cost-input" type="number" step="any" min="0" value={profileData.unit_cost}
                    onChange={(e) => setProfileData({ ...profileData, unit_cost: e.target.value })} />
                </div>
                <div>
                  <label>Target margin % (private, optional)</label>
                  <input data-testid="profile-margin-input" type="number" step="any" min="0" value={profileData.margin_pct}
                    onChange={(e) => setProfileData({ ...profileData, margin_pct: e.target.value })} />
                </div>
              </div>
              <button
                data-testid="submit-profile-button"
                type="submit"
                className="bg-[#002FA7] text-white px-6 py-2 rounded-sm hover:bg-[#002585]"
              >
                Create Profile
              </button>
            </form>
          </div>
        )}

        {hasProfile && (
          <>
            {/* Stats */}
            <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-8">
              <div className="bg-white border border-[#E4E4E7] p-6 rounded-sm">
                <div className="text-sm text-[#52525B] uppercase tracking-wider mb-2" style={{ letterSpacing: '0.1em' }}>
                  Matched Contracts
                </div>
                <div className="text-3xl font-bold text-[#0A0A0A] mono">{matches.length}</div>
              </div>
              <div className="bg-white border border-[#E4E4E7] p-6 rounded-sm">
                <div className="text-sm text-[#52525B] uppercase tracking-wider mb-2" style={{ letterSpacing: '0.1em' }}>
                  Submitted Bids
                </div>
                <div className="text-3xl font-bold text-[#0A0A0A] mono">{myBids.length}</div>
              </div>
              <div className="bg-white border border-[#E4E4E7] p-6 rounded-sm">
                <div className="text-sm text-[#52525B] uppercase tracking-wider mb-2" style={{ letterSpacing: '0.1em' }}>
                  Pending Matches
                </div>
                <div className="text-3xl font-bold text-[#0A0A0A] mono">
                  {matches.filter(m => m.status === 'pending').length}
                </div>
              </div>
            </div>

            {/* Inbox */}
            <div className="bg-white border border-[#E4E4E7] rounded-sm mb-8" data-testid="inbox-panel">
              <div className="p-6 border-b border-[#E4E4E7]">
                <h2 className="text-xl font-semibold" style={{ fontFamily: 'Cabinet Grotesk, sans-serif' }}>
                  Inbox ({inbox.unread} unread)
                </h2>
              </div>
              <div className="p-6 space-y-2 text-sm">
                {inbox.items.length === 0 && <div style={{ color: 'var(--muted)' }}>No notifications.</div>}
                {inbox.items.map((n) => (
                  <div key={n.inbox_id} style={{ fontWeight: n.read ? 400 : 600 }}>
                    {n.message || n.title}
                    {!n.read && <button className="underline ml-3 text-xs" onClick={() => markRead(n.inbox_id)}>mark read</button>}
                  </div>
                ))}
              </div>
            </div>

            {/* Matched Contracts */}
            <div className="bg-white border border-[#E4E4E7] rounded-sm mb-8">
              <div className="p-6 border-b border-[#E4E4E7]">
                <h2 className="text-xl font-semibold" style={{ fontFamily: 'Cabinet Grotesk, sans-serif' }}>
                  Matched Contracts
                </h2>
              </div>
              <div className="overflow-x-auto">
                <table>
                  <thead>
                    <tr>
                      <th>Contract ID</th>
                      <th>Product</th>
                      <th className="number">Match Score</th>
                      <th>AI Recommendation</th>
                      <th>Status</th>
                      <th>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {matches.map((match) => (
                      <tr key={match.match_id} data-testid={`match-row-${match.match_id}`}>
                        <td className="mono text-xs">{match.contract_id}</td>
                        <td>View Contract</td>
                        <td className="number mono font-bold text-[#002FA7]">{match.score}</td>
                        <td className="text-sm">{match.ai_recommendation}</td>
                        <td>
                          <span className={`badge badge-${match.status}`}>{match.status}</span>
                        </td>
                        <td>
                          {myBids.some((b) => b.contract_id === match.contract_id && ['awarded', 'not_selected'].includes(b.status)) ? (
                            <span className="text-sm text-[#52525B]">Closed</span>
                          ) : (
                            <button
                              data-testid={`submit-bid-button-${match.match_id}`}
                              onClick={() => startBid(match)}
                              className="text-[#002FA7] hover:underline text-sm font-medium"
                            >
                              Submit Bid
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                    {matches.length === 0 && (
                      <tr>
                        <td colSpan="6" className="text-center py-12 text-[#52525B]">
                          No matched contracts yet. Our AI will notify you when contracts match your profile.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>

            {/* Bid Form Modal */}
            {showBidForm && selectedMatch && (
              <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50 p-4">
                <div className="bg-white rounded-sm max-w-2xl w-full p-8 border border-[#E4E4E7]">
                  <h2 className="text-2xl font-semibold mb-6" style={{ fontFamily: 'Cabinet Grotesk, sans-serif' }}>
                    Submit Bid for Contract
                  </h2>
                  <p className="text-sm mb-3" style={{ color: 'var(--muted)' }}>
                    Your bid is sealed: only a SHA-256 fingerprint is published until the request closes. Nobody, including the buyer, can see the amount before then.
                  </p>
                  <button type="button" data-testid="ai-bid-suggestion-button" className="text-sm underline mb-3"
                    onClick={() => getSuggestion(selectedMatch.contract_id)}>Bid suggestion (your own costs only)</button>
                  {suggestion && (
                    <div className="text-sm mb-3 p-3 border border-[#E4E4E7]" data-testid="ai-bid-suggestion-result">
                      {suggestion.suggestion_total_usd != null && <div>Cost-plus total: ${suggestion.suggestion_total_usd.toLocaleString()}</div>}
                      {suggestion.public_range && <div>Public range: ${suggestion.public_range.total_low_usd?.toLocaleString()} to ${suggestion.public_range.total_high_usd?.toLocaleString()}</div>}
                      {suggestion.label && <div className="text-xs mt-1" style={{ color: '#92400E' }}>{suggestion.label}</div>}
                      {suggestion.ai_text && <div className="mt-1">{suggestion.ai_text}</div>}
                      <div className="text-xs mt-1">{suggestion.note}</div>
                    </div>
                  )}
                  {bidError && <div className="text-sm mb-3" data-testid="bid-error" style={{ color: '#DC2626' }}>{bidError}</div>}
                  <form onSubmit={handleSubmitBid} className="space-y-4">
                    <div className="grid grid-cols-2 gap-4">
                      <div>
                        <label>Bid Amount ($)</label>
                        <input
                          data-testid="bid-amount-input"
                          type="number"
                          step="0.01"
                          required
                          value={bidData.amount}
                          onChange={(e) => setBidData({ ...bidData, amount: e.target.value })}
                        />
                      </div>
                      <div>
                        <label>Timeline</label>
                        <input
                          data-testid="bid-timeline-input"
                          type="text"
                          required
                          placeholder="e.g., 20 days"
                          value={bidData.timeline}
                          onChange={(e) => setBidData({ ...bidData, timeline: e.target.value })}
                        />
                      </div>
                    </div>
                    <div>
                      <label>Notes / Proposal</label>
                      <textarea
                        data-testid="bid-notes-input"
                        rows="4"
                        required
                        value={bidData.notes}
                        onChange={(e) => setBidData({ ...bidData, notes: e.target.value })}
                      />
                    </div>
                    <div className="flex gap-3">
                      <button
                        data-testid="confirm-bid-button"
                        type="submit"
                        className="bg-[#002FA7] text-white px-6 py-2 rounded-sm hover:bg-[#002585]"
                      >
                        Submit Bid
                      </button>
                      <button
                        data-testid="cancel-bid-button"
                        type="button"
                        onClick={() => {
                          setShowBidForm(false);
                          setSelectedMatch(null);
                          setBidData({ amount: '', timeline: '', notes: '' });
                        }}
                        className="px-6 py-2 border border-[#E4E4E7] rounded-sm hover:border-[#002FA7]"
                      >
                        Cancel
                      </button>
                    </div>
                  </form>
                </div>
              </div>
            )}

            {/* My Bids */}
            <div className="bg-white border border-[#E4E4E7] rounded-sm">
              <div className="p-6 border-b border-[#E4E4E7]">
                <h2 className="text-xl font-semibold" style={{ fontFamily: 'Cabinet Grotesk, sans-serif' }}>
                  My Bids
                </h2>
              </div>
              <div className="overflow-x-auto">
                <table>
                  <thead>
                    <tr>
                      <th>Contract ID</th>
                      <th>Fingerprint (SHA-256)</th>
                      <th className="number">Amount</th>
                      <th>Timeline</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {myBids.map((bid) => (
                      <tr key={bid.bid_id} data-testid={`mybid-row-${bid.bid_id}`}>
                        <td className="mono text-xs">{bid.contract_id}</td>
                        <td className="mono text-xs" title={bid.fingerprint}>{bid.fingerprint ? `${bid.fingerprint.slice(0, 16)}...` : ''}</td>
                        <td className="number mono">{bid.sealed || bid.amount == null ? 'sealed' : `$${Number(bid.amount).toLocaleString()}`}</td>
                        <td>{bid.sealed ? 'sealed' : bid.timeline}</td>
                        <td>
                          <span className={`badge badge-${bid.status}`}>{bid.status}</span>
                        </td>
                      </tr>
                    ))}
                    {myBids.length === 0 && (
                      <tr>
                        <td colSpan="5" className="text-center py-12 text-[#52525B]">
                          No bids submitted yet.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
};

export default SupplierDashboard;