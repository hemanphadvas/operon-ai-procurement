import React, { useState, useEffect } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import DashboardLayout from '../components/DashboardLayout';
import { TrendUp, Package, CheckCircle, CurrencyDollar, Sparkle } from '@phosphor-icons/react';
import { LineChart, Line, BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer } from 'recharts';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL;

const BuyerDashboard = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const [user, setUser] = useState(location.state?.user || null);
  const [loading, setLoading] = useState(!user);
  const [stats, setStats] = useState(null);
  const [contracts, setContracts] = useState([]);
  const [aiRecommendations, setAiRecommendations] = useState([]);

  useEffect(() => {
    if (!user) {
      checkAuth();
    } else {
      loadDashboardData();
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
      loadDashboardData();
    } catch (error) {
      navigate('/');
    }
  };

  const loadDashboardData = async () => {
    try {
      const [statsRes, contractsRes] = await Promise.all([
        fetch(`${BACKEND_URL}/api/contracts/stats`, { credentials: 'include' }),
        fetch(`${BACKEND_URL}/api/contracts`, { credentials: 'include' })
      ]);

      if (statsRes.ok) {
        const statsData = await statsRes.json();
        setStats(statsData);
      }

      if (contractsRes.ok) {
        const contractsData = await contractsRes.json();
        setContracts(contractsData.slice(0, 5)); // Recent 5
      }

      // Simulate AI recommendations
      setAiRecommendations([
        { name: 'Global Steel Corp', score: 94, category: 'Steel & Metals' },
        { name: 'Tech Materials Ltd', score: 89, category: 'Electronics' },
        { name: 'Prime Suppliers Inc', score: 85, category: 'Raw Materials' }
      ]);
    } catch (error) {
      console.error('Failed to load dashboard data:', error);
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

  if (loading) {
    return (
      <div className=\"min-h-screen flex items-center justify-center\" style={{ backgroundColor: 'var(--background)' }}>
        <div className=\"animate-spin rounded-full h-12 w-12 border-4 border-t-transparent\" style={{ borderColor: 'var(--primary)' }}></div>
      </div>
    );
  }

  const kpiCards = [
    {
      icon: Package,
      label: 'Total Contracts',
      value: stats?.total_contracts || 0,
      color: 'var(--primary)'
    },
    {
      icon: TrendUp,
      label: 'Active Bidding',
      value: stats?.active_bidding || 0,
      color: '#FBBF24'
    },
    {
      icon: CheckCircle,
      label: 'Completed',
      value: stats?.completed_contracts || 0,
      color: 'var(--primary)'
    },
    {
      icon: CurrencyDollar,
      label: 'Total Spend',
      value: '$' + ((stats?.total_contracts || 0) * 250000).toLocaleString(),
      color: 'var(--primary)'
    }
  ];

  return (
    <DashboardLayout user={user} onLogout={handleLogout}>
      <div className=\"p-6 space-y-6\">
        {/* KPI Cards */}
        <div className=\"grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6\">
          {kpiCards.map((kpi, index) => (
            <div
              key={index}
              className=\"card p-6 hover:shadow-lg transition-shadow\"
              data-testid={`kpi-card-${index}`}
            >
              <div className=\"flex items-center justify-between mb-4\">
                <kpi.icon size={32} style={{ color: kpi.color }} weight=\"fill\" />
              </div>
              <div className=\"text-3xl font-bold mb-1 mono\" style={{ color: 'var(--text)' }}>
                {kpi.value}
              </div>
              <div className=\"text-sm uppercase tracking-wider\" style={{ color: 'var(--muted)' }}>
                {kpi.label}
              </div>
            </div>
          ))}
        </div>

        <div className=\"grid grid-cols-1 lg:grid-cols-2 gap-6\">
          {/* Contract Activity Chart */}
          <div className=\"card p-6\">
            <h3 className=\"text-lg font-semibold mb-4\" style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
              Contract Activity
            </h3>
            <ResponsiveContainer width=\"100%\" height={250}>
              <LineChart data={stats?.contract_activity || []}>
                <CartesianGrid strokeDasharray=\"3 3\" stroke=\"var(--border)\" />
                <XAxis dataKey=\"date\" tick={{ fill: 'var(--muted)', fontSize: 12 }} />
                <YAxis tick={{ fill: 'var(--muted)', fontSize: 12 }} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: 'var(--surface)',
                    border: '1px solid var(--border)',
                    borderRadius: '2px',
                    color: 'var(--text)'
                  }}
                />
                <Line type=\"monotone\" dataKey=\"contracts\" stroke=\"var(--primary)\" strokeWidth={2} dot={{ fill: 'var(--primary)' }} />
              </LineChart>
            </ResponsiveContainer>
          </div>

          {/* Bid Trends Chart */}
          <div className=\"card p-6\">
            <h3 className=\"text-lg font-semibold mb-4\" style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
              Bid Trends
            </h3>
            <ResponsiveContainer width=\"100%\" height={250}>
              <BarChart data={stats?.bid_trends || []}>
                <CartesianGrid strokeDasharray=\"3 3\" stroke=\"var(--border)\" />
                <XAxis dataKey=\"date\" tick={{ fill: 'var(--muted)', fontSize: 12 }} />
                <YAxis tick={{ fill: 'var(--muted)', fontSize: 12 }} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: 'var(--surface)',
                    border: '1px solid var(--border)',
                    borderRadius: '2px',
                    color: 'var(--text)'
                  }}
                />
                <Bar dataKey=\"bids\" fill=\"var(--primary)\" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className=\"grid grid-cols-1 lg:grid-cols-3 gap-6\">
          {/* AI Recommendations Panel */}
          <div className=\"card p-6\">
            <div className=\"flex items-center gap-2 mb-4\">
              <Sparkle size={24} weight=\"fill\" style={{ color: 'var(--primary)' }} />
              <h3 className=\"text-lg font-semibold\" style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
                AI Recommended Suppliers
              </h3>
            </div>
            <div className=\"space-y-3\">
              {aiRecommendations.map((rec, index) => (
                <div
                  key={index}
                  className=\"p-4 rounded-sm border\"
                  style={{ borderColor: 'var(--border)', backgroundColor: 'var(--surface)' }}
                  data-testid={`ai-recommendation-${index}`}
                >
                  <div className=\"flex items-center justify-between mb-2\">
                    <div className=\"font-medium\" style={{ color: 'var(--text)' }}>{rec.name}</div>
                    <div className=\"text-lg font-bold mono\" style={{ color: 'var(--primary)' }}>{rec.score}%</div>
                  </div>
                  <div className=\"text-sm\" style={{ color: 'var(--muted)' }}>{rec.category}</div>
                </div>
              ))}
            </div>
          </div>

          {/* Recent Contracts */}
          <div className=\"card p-6 lg:col-span-2\">
            <div className=\"flex items-center justify-between mb-4\">
              <h3 className=\"text-lg font-semibold\" style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
                Recent Contracts
              </h3>
              <button
                data-testid=\"view-all-contracts-button\"
                onClick={() => navigate('/contracts')}
                className=\"text-sm font-medium\"
                style={{ color: 'var(--primary)' }}
              >
                View All →
              </button>
            </div>
            <div className=\"space-y-3\">
              {contracts.map((contract) => (
                <div
                  key={contract.contract_id}
                  className=\"p-4 rounded-sm border hover:shadow-sm transition-shadow\"
                  style={{ borderColor: 'var(--border)' }}
                  data-testid={`recent-contract-${contract.contract_id}`}
                >
                  <div className=\"flex items-center justify-between\">
                    <div className=\"flex-1\">
                      <div className=\"font-medium mb-1\" style={{ color: 'var(--text)' }}>{contract.product}</div>
                      <div className=\"text-sm\" style={{ color: 'var(--muted)' }}>
                        {contract.quantity} units • {contract.location} • ${contract.budget.toLocaleString()}
                      </div>\n                    </div>
                    <div className=\"flex items-center gap-3\">
                      <span className={`badge badge-${contract.status}`}>{contract.status}</span>
                      <button
                        onClick={() => navigate('/contracts')}
                        className=\"text-sm font-medium px-3 py-1 rounded-sm\"
                        style={{ color: 'var(--primary)', borderColor: 'var(--border)' }}
                      >
                        View
                      </button>
                    </div>
                  </div>
                </div>
              ))}
              {contracts.length === 0 && (
                <div className=\"text-center py-12\" style={{ color: 'var(--muted)' }}>
                  No contracts yet. Create your first contract to get started.
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </DashboardLayout>
  );
};

export default BuyerDashboard;
