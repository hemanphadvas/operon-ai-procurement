import React, { useState, useEffect } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import { SignOut, Plus, ChartBar, Package, Sparkle } from '@phosphor-icons/react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL;

const BuyerDashboard = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const [user, setUser] = useState(location.state?.user || null);
  const [loading, setLoading] = useState(!user);
  const [contracts, setContracts] = useState([]);
  const [showNewContract, setShowNewContract] = useState(false);
  const [selectedContract, setSelectedContract] = useState(null);
  const [bids, setBids] = useState([]);
  const [aiRecommendation, setAiRecommendation] = useState(null);
  const [loadingAI, setLoadingAI] = useState(false);

  const [formData, setFormData] = useState({
    product: '',
    quantity: '',
    location: '',
    budget: '',
    timeline: ''
  });

  useEffect(() => {
    if (!user) {
      checkAuth();
    } else {
      loadContracts();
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
      loadContracts();
    } catch (error) {
      navigate('/');
    }
  };

  const loadContracts = async () => {
    try {
      const response = await fetch(`${BACKEND_URL}/api/contracts`, {
        credentials: 'include'
      });

      if (response.ok) {
        const data = await response.json();
        setContracts(data);
      }
    } catch (error) {
      console.error('Failed to load contracts:', error);
    }
  };

  const loadBidsForContract = async (contractId) => {
    try {
      const response = await fetch(`${BACKEND_URL}/api/bids?contract_id=${contractId}`, {
        credentials: 'include'
      });

      if (response.ok) {
        const data = await response.json();
        setBids(data);
      }
    } catch (error) {
      console.error('Failed to load bids:', error);
    }
  };

  const getAIRecommendations = async (contractId) => {
    setLoadingAI(true);
    try {
      const response = await fetch(`${BACKEND_URL}/api/bids/ai-recommendations/${contractId}`, {
        credentials: 'include'
      });

      if (response.ok) {
        const data = await response.json();
        setAiRecommendation(data);
      }
    } catch (error) {
      console.error('Failed to get AI recommendations:', error);
    } finally {
      setLoadingAI(false);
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

  const handleCreateContract = async (e) => {
    e.preventDefault();
    try {
      const response = await fetch(`${BACKEND_URL}/api/contracts`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({
          ...formData,
          quantity: parseInt(formData.quantity),
          budget: parseFloat(formData.budget)
        })
      });

      if (response.ok) {
        setShowNewContract(false);
        setFormData({ product: '', quantity: '', location: '', budget: '', timeline: '' });
        loadContracts();
      }
    } catch (error) {
      console.error('Failed to create contract:', error);
    }
  };

  const viewContractBids = (contract) => {
    setSelectedContract(contract);
    setAiRecommendation(null);
    loadBidsForContract(contract.contract_id);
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
              VendorLink Buyer
            </h1>
          </div>
          <div className="flex items-center gap-4">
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
        {/* Stats */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-8">
          <div className="bg-white border border-[#E4E4E7] p-6 rounded-sm">
            <div className="text-sm text-[#52525B] uppercase tracking-wider mb-2" style={{ letterSpacing: '0.1em' }}>
              Total Contracts
            </div>
            <div className="text-3xl font-bold text-[#0A0A0A] mono">{contracts.length}</div>
          </div>
          <div className="bg-white border border-[#E4E4E7] p-6 rounded-sm">
            <div className="text-sm text-[#52525B] uppercase tracking-wider mb-2" style={{ letterSpacing: '0.1em' }}>
              Active Bidding
            </div>
            <div className="text-3xl font-bold text-[#0A0A0A] mono">
              {contracts.filter(c => c.status === 'bidding' || c.status === 'matched').length}
            </div>
          </div>
          <div className="bg-white border border-[#E4E4E7] p-6 rounded-sm">
            <div className="text-sm text-[#52525B] uppercase tracking-wider mb-2" style={{ letterSpacing: '0.1em' }}>
              Completed
            </div>
            <div className="text-3xl font-bold text-[#0A0A0A] mono">
              {contracts.filter(c => c.status === 'completed').length}
            </div>
          </div>
        </div>

        {/* Contracts Section */}
        <div className="bg-white border border-[#E4E4E7] rounded-sm mb-8">
          <div className="p-6 border-b border-[#E4E4E7] flex items-center justify-between">
            <h2 className="text-xl font-semibold" style={{ fontFamily: 'Cabinet Grotesk, sans-serif' }}>
              My Contracts
            </h2>
            <button
              data-testid="new-contract-button"
              onClick={() => setShowNewContract(true)}
              className="flex items-center gap-2 bg-[#002FA7] text-white px-4 py-2 rounded-sm hover:bg-[#002585] transition-all"
            >
              <Plus size={18} weight="bold" />
              New Contract
            </button>
          </div>

          {showNewContract && (
            <div className="p-6 border-b border-[#E4E4E7] bg-[#F8F9FA]">
              <form onSubmit={handleCreateContract} className="space-y-4">
                <div className="grid grid-cols-2 gap-4">
                  <div>
                    <label>Product/Material</label>
                    <input
                      data-testid="contract-product-input"
                      type="text"
                      required
                      value={formData.product}
                      onChange={(e) => setFormData({ ...formData, product: e.target.value })}
                    />
                  </div>
                  <div>
                    <label>Quantity</label>
                    <input
                      data-testid="contract-quantity-input"
                      type="number"
                      required
                      value={formData.quantity}
                      onChange={(e) => setFormData({ ...formData, quantity: e.target.value })}
                    />
                  </div>
                  <div>
                    <label>Location</label>
                    <input
                      data-testid="contract-location-input"
                      type="text"
                      required
                      value={formData.location}
                      onChange={(e) => setFormData({ ...formData, location: e.target.value })}
                    />
                  </div>
                  <div>
                    <label>Budget ($)</label>
                    <input
                      data-testid="contract-budget-input"
                      type="number"
                      step="0.01"
                      required
                      value={formData.budget}
                      onChange={(e) => setFormData({ ...formData, budget: e.target.value })}
                    />
                  </div>
                  <div className="col-span-2">
                    <label>Timeline</label>
                    <input
                      data-testid="contract-timeline-input"
                      type="text"
                      placeholder="e.g., 30 days, 2 weeks"
                      required
                      value={formData.timeline}
                      onChange={(e) => setFormData({ ...formData, timeline: e.target.value })}
                    />
                  </div>
                </div>
                <div className="flex gap-3">
                  <button
                    data-testid="submit-contract-button"
                    type="submit"
                    className="bg-[#002FA7] text-white px-6 py-2 rounded-sm hover:bg-[#002585]"
                  >
                    Create Contract
                  </button>
                  <button
                    data-testid="cancel-contract-button"
                    type="button"
                    onClick={() => setShowNewContract(false)}
                    className="px-6 py-2 border border-[#E4E4E7] rounded-sm hover:border-[#002FA7]"
                  >
                    Cancel
                  </button>
                </div>
              </form>
            </div>
          )}

          <div className="overflow-x-auto">
            <table>
              <thead>
                <tr>
                  <th>Contract ID</th>
                  <th>Product</th>
                  <th className="number">Quantity</th>
                  <th>Location</th>
                  <th className="number">Budget</th>
                  <th>Timeline</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {contracts.map((contract) => (
                  <tr key={contract.contract_id} data-testid={`contract-row-${contract.contract_id}`}>
                    <td className="mono text-xs">{contract.contract_id}</td>
                    <td>{contract.product}</td>
                    <td className="number mono">{contract.quantity}</td>
                    <td>{contract.location}</td>
                    <td className="number mono">${contract.budget.toLocaleString()}</td>
                    <td>{contract.timeline}</td>
                    <td>
                      <span className={`badge badge-${contract.status}`}>{contract.status}</span>
                    </td>
                    <td>
                      <button
                        data-testid={`view-bids-button-${contract.contract_id}`}
                        onClick={() => viewContractBids(contract)}
                        className="text-[#002FA7] hover:underline text-sm font-medium"
                      >
                        View Bids
                      </button>
                    </td>
                  </tr>
                ))}
                {contracts.length === 0 && (
                  <tr>
                    <td colSpan="8" className="text-center py-12 text-[#52525B]">
                      No contracts yet. Create your first contract to get started.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>

        {/* Bids Section */}
        {selectedContract && (
          <div className="bg-white border border-[#E4E4E7] rounded-sm">
            <div className="p-6 border-b border-[#E4E4E7]">
              <div className="flex items-center justify-between mb-4">
                <h2 className="text-xl font-semibold" style={{ fontFamily: 'Cabinet Grotesk, sans-serif' }}>
                  Bids for {selectedContract.product}
                </h2>
                <button
                  data-testid="get-ai-recommendations-button"
                  onClick={() => getAIRecommendations(selectedContract.contract_id)}
                  disabled={loadingAI || bids.length === 0}
                  className="flex items-center gap-2 bg-[#002FA7] text-white px-4 py-2 rounded-sm hover:bg-[#002585] disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  <Sparkle size={18} weight="fill" />
                  {loadingAI ? 'Analyzing...' : 'Get AI Recommendations'}
                </button>
              </div>

              {aiRecommendation && (
                <div className="mb-6 p-4 bg-[#F8F9FA] border border-[#002FA7] rounded-sm">
                  <div className="flex items-start gap-3">
                    <Sparkle size={24} weight="fill" className="text-[#002FA7] flex-shrink-0 mt-1" />
                    <div>
                      <h3 className="font-semibold mb-2">AI Analysis</h3>
                      <p className="text-sm text-[#52525B]">{aiRecommendation.analysis}</p>
                    </div>
                  </div>
                </div>
              )}
            </div>

            <div className="overflow-x-auto">
              <table>
                <thead>
                  <tr>
                    <th>Supplier</th>
                    <th className="number">Bid Amount</th>
                    <th>Timeline</th>
                    <th>Notes</th>
                    <th>Status</th>
                    {aiRecommendation && <th className="number">AI Score</th>}
                  </tr>
                </thead>
                <tbody>
                  {(aiRecommendation?.recommendations || bids).map((bid) => (
                    <tr key={bid.bid_id} data-testid={`bid-row-${bid.bid_id}`}>
                      <td>{bid.supplier_name}</td>
                      <td className="number mono">${bid.amount.toLocaleString()}</td>
                      <td>{bid.timeline}</td>
                      <td className="text-sm">{bid.notes}</td>
                      <td>
                        <span className={`badge badge-${bid.status}`}>{bid.status}</span>
                      </td>
                      {aiRecommendation && (
                        <td className="number mono font-bold text-[#002FA7]">{bid.score || 0}</td>
                      )}
                    </tr>
                  ))}
                  {bids.length === 0 && (
                    <tr>
                      <td colSpan="6" className="text-center py-12 text-[#52525B]">
                        No bids received yet.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};

export default BuyerDashboard;
