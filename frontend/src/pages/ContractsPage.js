import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import DashboardLayout from '../components/DashboardLayout';
import { Plus, MagnifyingGlass } from '@phosphor-icons/react';

// Relative on purpose: /api is served by the same origin (CRA proxy in dev, Vercel rewrite in production).
const BACKEND_URL = '';

const ContractsPage = () => {
  const navigate = useNavigate();
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [contracts, setContracts] = useState([]);
  const [searchTerm, setSearchTerm] = useState('');

  useEffect(() => {
    loadData();
  }, []);

  const loadData = async () => {
    try {
      const [userRes, contractsRes] = await Promise.all([
        fetch(`${BACKEND_URL}/api/auth/me`, { credentials: 'include' }),
        fetch(`${BACKEND_URL}/api/contracts`, { credentials: 'include' })
      ]);

      if (!userRes.ok) {
        navigate('/');
        return;
      }

      const userData = await userRes.json();
      setUser(userData);

      if (contractsRes.ok) {
        const contractsData = await contractsRes.json();
        setContracts(contractsData);
      }

      setLoading(false);
    } catch (error) {
      console.error('Failed to load data:', error);
      setLoading(false);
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

  const filteredContracts = contracts.filter(c =>
    c.product.toLowerCase().includes(searchTerm.toLowerCase()) ||
    c.location.toLowerCase().includes(searchTerm.toLowerCase())
  );

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center" style={{ backgroundColor: 'var(--background)' }}>
        <div className="animate-spin rounded-full h-12 w-12 border-4 border-t-transparent" style={{ borderColor: 'var(--primary)' }}></div>
      </div>
    );
  }

  return (
    <DashboardLayout user={user} onLogout={handleLogout}>
      <div className="p-6">
        {/* Header */}
        <div className="flex items-center justify-between mb-6">
          <div>
            <p className="text-sm" style={{ color: 'var(--muted)' }}>Manage your procurement contracts</p>
          </div>
          <button
            data-testid="create-contract-button"
            onClick={() => navigate('/create-contract')}
            className="flex items-center gap-2 px-4 py-2 rounded-sm font-medium text-white"
            style={{ backgroundColor: 'var(--primary)' }}
          >
            <Plus size={18} weight="bold" />
            Create Contract
          </button>
        </div>

        {/* Search */}
        <div className="card p-4 mb-6">
          <div className="relative">
            <MagnifyingGlass size={20} className="absolute left-3 top-1/2 transform -translate-y-1/2" style={{ color: 'var(--muted)' }} />
            <input
              type="text"
              placeholder="Search contracts..."
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              className="w-full pl-10"
              data-testid="contracts-search-input"
            />
          </div>
        </div>

        {/* Contracts Grid */}
        <div className="grid grid-cols-1 lg:grid-cols-2 xl:grid-cols-3 gap-4">
          {filteredContracts.map((contract) => (
            <div
              key={contract.contract_id}
              className="card p-6 hover:shadow-lg transition-shadow"
              data-testid={`contract-card-${contract.contract_id}`}
            >
              <div className="flex items-start justify-between mb-4">
                <div className="flex-1">
                  <h3 className="text-lg font-semibold mb-1" style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
                    {contract.product}
                  </h3>
                  <p className="text-sm mono" style={{ color: 'var(--muted)' }}>{contract.contract_id}</p>
                </div>
                <span className={`badge badge-${contract.status}`}>{contract.status}</span>
              </div>

              <div className="space-y-2 mb-4 text-sm" style={{ color: 'var(--muted)' }}>
                <div className="flex justify-between">
                  <span>{contract.type === 'service' ? 'Hours' : 'Quantity'}:</span>
                  <span className="font-medium mono" style={{ color: 'var(--text)' }}>{contract.quantity_or_hours}</span>
                </div>
                <div className="flex justify-between">
                  <span>Target price:</span>
                  <span className="font-medium mono" style={{ color: 'var(--text)' }}>{contract.target_price != null ? `$${contract.target_price.toLocaleString('en-US')}` : 'private'}</span>
                </div>
                <div className="flex justify-between">
                  <span>Location:</span>
                  <span className="font-medium" style={{ color: 'var(--text)' }}>{contract.location}</span>
                </div>
                <div className="flex justify-between">
                  <span>Timeline:</span>
                  <span className="font-medium" style={{ color: 'var(--text)' }}>{contract.timeline}</span>
                </div>
              </div>

              <button
                data-testid={`view-bids-button-${contract.contract_id}`}
                onClick={() => navigate(`/bids/${contract.contract_id}`, { state: { contract } })}
                className="w-full py-2 rounded-sm font-medium border"
                style={{ borderColor: 'var(--border)', color: 'var(--primary)' }}
              >
                View Bids
              </button>
            </div>
          ))}
        </div>

        {filteredContracts.length === 0 && !searchTerm && (
          <div className="card p-12 text-center">
            <p className="text-sm mb-3" style={{ color: 'var(--muted)' }}>Post your first procurement contract</p>
            <button
              onClick={() => navigate('/create-contract')}
              className="px-4 py-2 rounded-xl text-sm font-medium text-white"
              style={{ backgroundColor: 'var(--primary)' }}
              data-testid="create-first-contract-cta"
            >
              + Create Contract
            </button>
          </div>
        )}

        {filteredContracts.length === 0 && searchTerm && (
          <div className="card p-12 text-center">
            <p className="text-sm" style={{ color: 'var(--muted)' }}>No contracts match your search</p>
          </div>
        )}
      </div>
    </DashboardLayout>
  );
};

export default ContractsPage;