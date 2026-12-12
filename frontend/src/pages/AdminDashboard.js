import React, { useState, useEffect } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import { SignOut, ShieldCheck, ArrowsClockwise, CheckCircle, XCircle } from '@phosphor-icons/react';

// Relative on purpose: /api is served by the same origin (CRA proxy in dev, Vercel rewrite in production).
const BACKEND_URL = '';

const AdminDashboard = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const [user, setUser] = useState(location.state?.user || null);
  const [loading, setLoading] = useState(!user);
  const [matches, setMatches] = useState([]);
  const [contracts, setContracts] = useState([]);
  const [selectedContract, setSelectedContract] = useState(null);
  const [showRerouteForm, setShowRerouteForm] = useState(false);
  const [rerouteData, setRerouteData] = useState({ supplier_ids: '', reason: '' });

  useEffect(() => {
    if (!user) {
      checkAuth();
    } else {
      loadAdminData();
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
      loadAdminData();
    } catch (error) {
      navigate('/');
    }
  };

  const loadAdminData = async () => {
    try {
      const [matchesRes, contractsRes] = await Promise.all([
        fetch(`${BACKEND_URL}/api/matches`, { credentials: 'include' }),
        fetch(`${BACKEND_URL}/api/contracts`, { credentials: 'include' })
      ]);

      if (matchesRes.ok) {
        const matchesData = await matchesRes.json();
        setMatches(matchesData);
      }

      if (contractsRes.ok) {
        const contractsData = await contractsRes.json();
        setContracts(contractsData);
      }
    } catch (error) {
      console.error('Failed to load admin data:', error);
    }
  };

  const resetDemo = async () => {
    if (!window.confirm('Wipe all requests, bids and non-seed users and restore the demo state? This cannot be undone.')) return;
    const r = await fetch(`${BACKEND_URL}/api/admin/demo-reset`, { method: 'POST', credentials: 'include' });
    const d = await r.json().catch(() => ({}));
    window.alert(r.ok ? `Demo reset. Buyers: ${d.buyers.map((b) => b.email).join(', ')}` : (d.detail || 'Reset failed'));
    if (r.ok) loadAdminData();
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

  const validateMatch = async (matchId, status, notes = '') => {
    try {
      const response = await fetch(`${BACKEND_URL}/api/matches/${matchId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ status, admin_notes: notes })
      });

      if (response.ok) {
        loadAdminData();
      }
    } catch (error) {
      console.error('Failed to validate match:', error);
    }
  };

  const handleReroute = async (e) => {
    e.preventDefault();
    try {
      const supplierIds = rerouteData.supplier_ids.split(',').map(id => id.trim());
      
      const response = await fetch(`${BACKEND_URL}/api/contracts/${selectedContract.contract_id}/reroute`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({
          supplier_ids: supplierIds,
          reason: rerouteData.reason
        })
      });

      if (response.ok) {
        setShowRerouteForm(false);
        setSelectedContract(null);
        setRerouteData({ supplier_ids: '', reason: '' });
        loadAdminData();
      }
    } catch (error) {
      console.error('Failed to reroute contract:', error);
    }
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
            <ShieldCheck size={32} weight="bold" className="text-[#002FA7]" />
            <h1 className="text-2xl font-bold text-[#002FA7]" style={{ fontFamily: 'Cabinet Grotesk, sans-serif' }}>
              Operon Admin
            </h1>
          </div>
          <div className="flex items-center gap-4">
            <span className="text-sm text-[#52525B]">{user?.name}</span>
            <button
              data-testid="demo-reset-button"
              onClick={resetDemo}
              className="px-4 py-2 border border-[#E4E4E7] hover:border-[#DC2626] rounded-sm text-sm"
              title="Only works when the server runs with OPERON_DEMO_MODE=true"
            >
              Reset demo
            </button>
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
        {/* Stats */}
        <div className="grid grid-cols-1 md:grid-cols-4 gap-6 mb-8">
          <div className="bg-white border border-[#E4E4E7] p-6 rounded-sm">
            <div className="text-sm text-[#52525B] uppercase tracking-wider mb-2" style={{ letterSpacing: '0.1em' }}>
              Total Matches
            </div>
            <div className="text-3xl font-bold text-[#0A0A0A] mono">{matches.length}</div>
          </div>
          <div className="bg-white border border-[#E4E4E7] p-6 rounded-sm">
            <div className="text-sm text-[#52525B] uppercase tracking-wider mb-2" style={{ letterSpacing: '0.1em' }}>
              Pending Validation
            </div>
            <div className="text-3xl font-bold text-[#FFCC00] mono">
              {matches.filter(m => m.status === 'pending').length}
            </div>
          </div>
          <div className="bg-white border border-[#E4E4E7] p-6 rounded-sm">
            <div className="text-sm text-[#52525B] uppercase tracking-wider mb-2" style={{ letterSpacing: '0.1em' }}>
              Validated
            </div>
            <div className="text-3xl font-bold text-[#00A86B] mono">
              {matches.filter(m => m.status === 'validated').length}
            </div>
          </div>
          <div className="bg-white border border-[#E4E4E7] p-6 rounded-sm">
            <div className="text-sm text-[#52525B] uppercase tracking-wider mb-2" style={{ letterSpacing: '0.1em' }}>
              Total Contracts
            </div>
            <div className="text-3xl font-bold text-[#0A0A0A] mono">{contracts.length}</div>
          </div>
        </div>

        {/* Matches Validation */}
        <div className="bg-white border border-[#E4E4E7] rounded-sm mb-8">
          <div className="p-6 border-b border-[#E4E4E7]">
            <h2 className="text-xl font-semibold" style={{ fontFamily: 'Cabinet Grotesk, sans-serif' }}>
              AI Matches - Validation Queue
            </h2>
          </div>
          <div className="overflow-x-auto">
            <table>
              <thead>
                <tr>
                  <th>Match ID</th>
                  <th>Contract ID</th>
                  <th>Supplier</th>
                  <th className="number">Match Score</th>
                  <th>AI Recommendation</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {matches.map((match) => (
                  <tr key={match.match_id} data-testid={`admin-match-row-${match.match_id}`}>
                    <td className="mono text-xs">{match.match_id}</td>
                    <td className="mono text-xs">{match.contract_id}</td>
                    <td>{match.supplier_name}</td>
                    <td className="number mono font-bold text-[#002FA7]">{match.score}</td>
                    <td className="text-sm max-w-xs truncate">{match.ai_recommendation}</td>
                    <td>
                      <span className={`badge badge-${match.status}`}>{match.status}</span>
                    </td>
                    <td>
                      {match.status === 'pending' && (
                        <div className="flex gap-2">
                          <button
                            data-testid={`validate-match-${match.match_id}`}
                            onClick={() => validateMatch(match.match_id, 'validated')}
                            className="text-[#00A86B] hover:underline text-sm font-medium flex items-center gap-1"
                          >
                            <CheckCircle size={16} weight="fill" />
                            Validate
                          </button>
                          <button
                            data-testid={`reject-match-${match.match_id}`}
                            onClick={() => validateMatch(match.match_id, 'rejected', 'Admin rejected')}
                            className="text-[#FF2400] hover:underline text-sm font-medium flex items-center gap-1"
                          >
                            <XCircle size={16} weight="fill" />
                            Reject
                          </button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
                {matches.length === 0 && (
                  <tr>
                    <td colSpan="7" className="text-center py-12 text-[#52525B]">
                      No matches to validate.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>

        {/* Contract Management */}
        <div className="bg-white border border-[#E4E4E7] rounded-sm">
          <div className="p-6 border-b border-[#E4E4E7]">
            <h2 className="text-xl font-semibold" style={{ fontFamily: 'Cabinet Grotesk, sans-serif' }}>
              Contract Management & Rerouting
            </h2>
          </div>
          <div className="overflow-x-auto">
            <table>
              <thead>
                <tr>
                  <th>Contract ID</th>
                  <th>Buyer</th>
                  <th>Product</th>
                  <th className="number">Quantity</th>
                  <th>Location</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {contracts.map((contract) => (
                  <tr key={contract.contract_id} data-testid={`admin-contract-row-${contract.contract_id}`}>
                    <td className="mono text-xs">{contract.contract_id}</td>
                    <td>{contract.buyer_name}</td>
                    <td>{contract.product}</td>
                    <td className="number mono">{contract.quantity_or_hours}</td>
                    <td>{contract.location}</td>
                    <td>
                      <span className={`badge badge-${contract.status}`}>{contract.status}</span>
                    </td>
                    <td>
                      <button
                        data-testid={`reroute-contract-${contract.contract_id}`}
                        onClick={() => {
                          setSelectedContract(contract);
                          setShowRerouteForm(true);
                        }}
                        className="text-[#002FA7] hover:underline text-sm font-medium flex items-center gap-1"
                      >
                        <ArrowsClockwise size={16} />
                        Reroute
                      </button>
                    </td>
                  </tr>
                ))}
                {contracts.length === 0 && (
                  <tr>
                    <td colSpan="7" className="text-center py-12 text-[#52525B]">
                      No contracts available.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>

        {/* Reroute Form Modal */}
        {showRerouteForm && selectedContract && (
          <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50 p-4">
            <div className="bg-white rounded-sm max-w-2xl w-full p-8 border border-[#E4E4E7]">
              <h2 className="text-2xl font-semibold mb-6" style={{ fontFamily: 'Cabinet Grotesk, sans-serif' }}>
                Reroute Contract: {selectedContract.product}
              </h2>
              <form onSubmit={handleReroute} className="space-y-4">
                <div>
                  <label>Supplier IDs (comma-separated)</label>
                  <input
                    data-testid="reroute-supplier-ids-input"
                    type="text"
                    required
                    placeholder="e.g., user_abc123, user_def456"
                    value={rerouteData.supplier_ids}
                    onChange={(e) => setRerouteData({ ...rerouteData, supplier_ids: e.target.value })}
                  />
                </div>
                <div>
                  <label>Reason for Rerouting</label>
                  <textarea
                    data-testid="reroute-reason-input"
                    rows="3"
                    required
                    value={rerouteData.reason}
                    onChange={(e) => setRerouteData({ ...rerouteData, reason: e.target.value })}
                  />
                </div>
                <div className="flex gap-3">
                  <button
                    data-testid="confirm-reroute-button"
                    type="submit"
                    className="bg-[#002FA7] text-white px-6 py-2 rounded-sm hover:bg-[#002585]"
                  >
                    Reroute Contract
                  </button>
                  <button
                    data-testid="cancel-reroute-button"
                    type="button"
                    onClick={() => {
                      setShowRerouteForm(false);
                      setSelectedContract(null);
                      setRerouteData({ supplier_ids: '', reason: '' });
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
      </div>
    </div>
  );
};

export default AdminDashboard;