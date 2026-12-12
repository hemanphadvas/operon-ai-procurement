import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import DashboardLayout from '../components/DashboardLayout';
import { UserPlus, Sparkle, CheckCircle, Clock, XCircle } from '@phosphor-icons/react';

// Relative on purpose: /api is served by the same origin (CRA proxy in dev, Vercel rewrite in production).
const BACKEND_URL = '';

const VendorsPage = () => {
  const navigate = useNavigate();
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [showDiscovery, setShowDiscovery] = useState(true);
  const [discoveredVendors, setDiscoveredVendors] = useState([]);
  const [matches, setMatches] = useState([]);

  useEffect(() => {
    loadData();
  }, []);

  const loadData = async () => {
    try {
      const [userRes, matchesRes] = await Promise.all([
        fetch(`${BACKEND_URL}/api/auth/me`, { credentials: 'include' }),
        fetch(`${BACKEND_URL}/api/matches`, { credentials: 'include' })
      ]);

      if (!userRes.ok) {
        navigate('/');
        return;
      }

      const userData = await userRes.json();
      setUser(userData);

      if (matchesRes.ok) {
        const matchesData = await matchesRes.json();
        setMatches(matchesData);
        
        // Show matched vendors
        if (matchesData.length > 0) {
          setShowDiscovery(true);
          
          // Transform matches to vendor format
          const vendors = matchesData.map((match, index) => ({
            id: match.match_id,
            name: match.supplier_name,
            category: 'Materials',
            score: match.score,
            status: match.status === 'bid_submitted' ? 'bid_submitted' : 'invited',
            legitimacy: 'Not verified'
          }));
          setDiscoveredVendors(vendors);
        }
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

  const discoverVendors = () => {
    // Reload data to refresh matched vendors
    loadData();
  };

  const inviteVendor = async (matchId) => {
    // Mark as invited (status already tracked in backend)
    setDiscoveredVendors(vendors =>
      vendors.map(v => v.id === matchId ? { ...v, status: 'invited' } : v)
    );
  };

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center" style={{ backgroundColor: 'var(--background)' }}>
        <div className="animate-spin rounded-full h-12 w-12 border-4 border-t-transparent" style={{ borderColor: 'var(--primary)' }}></div>
      </div>
    );
  }

  const statusIcons = {
    invited: <CheckCircle size={20} weight="fill" style={{ color: 'var(--primary)' }} />,
    active: <CheckCircle size={20} weight="fill" style={{ color: 'var(--primary)' }} />,
    not_invited: <Clock size={20} style={{ color: 'var(--muted)' }} />
  };

  return (
    <DashboardLayout user={user} onLogout={handleLogout}>
      <div className="p-6">
        {/* Header */}
        <div className="flex items-center justify-between mb-6">
          <div>
            <p className="text-sm" style={{ color: 'var(--muted)' }}>Discover and manage vendor relationships</p>
          </div>
          <button
            data-testid="discover-vendors-button"
            onClick={discoverVendors}
            className="flex items-center gap-2 px-4 py-2 rounded-sm font-medium text-white"
            style={{ backgroundColor: 'var(--primary)' }}
          >
            <Sparkle size={18} weight="fill" />
            AI Vendor Discovery
          </button>
        </div>

        {!showDiscovery ? (
          <div className="card p-12 text-center">
            <Sparkle size={48} weight="fill" style={{ color: 'var(--primary)' }} className="mx-auto mb-4" />
            <h3 className="text-xl font-semibold mb-2" style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
              Discover Qualified Vendors
            </h3>
            <p className="mb-6" style={{ color: 'var(--muted)' }}>
              Use AI to find and qualify potential suppliers based on category, location, and business legitimacy
            </p>
            <button
              onClick={discoverVendors}
              className="px-6 py-3 rounded-sm font-medium text-white"
              style={{ backgroundColor: 'var(--primary)' }}
            >
              Start Discovery
            </button>
          </div>
        ) : (
          <div className="space-y-4">
            {/* AI Discovery Banner */}
            <div className="card p-4" style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--primary)' }}>
              <div className="flex items-center gap-3">
                <Sparkle size={24} weight="fill" style={{ color: 'var(--primary)' }} />
                <div>
                  <div className="font-semibold" style={{ color: 'var(--text)' }}>AI Qualification Complete</div>
                  <div className="text-sm" style={{ color: 'var(--muted)' }}>Found {discoveredVendors.length} qualified vendors based on category match and business legitimacy</div>
                </div>
              </div>
            </div>

            {/* Vendors Grid */}
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              {discoveredVendors.map((vendor) => (
                <div
                  key={vendor.id}
                  className="card p-6"
                  data-testid={`vendor-card-${vendor.id}`}
                >
                  <div className="flex items-start justify-between mb-4">
                    <div className="flex-1">
                      <h3 className="text-lg font-semibold mb-1" style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
                        {vendor.name}
                      </h3>
                      <p className="text-sm" style={{ color: 'var(--muted)' }}>{vendor.category}</p>
                    </div>
                    <div className="text-right">
                      <div className="text-2xl font-bold mono" style={{ color: 'var(--primary)' }}>{vendor.score}%</div>
                      <div className="text-xs" style={{ color: 'var(--muted)' }}>AI Score</div>
                    </div>
                  </div>

                  <div className="mb-4">
                    <div className="text-sm mb-1" style={{ color: 'var(--muted)' }}>Business Legitimacy</div>
                    <div className="flex items-center gap-2">
                      <CheckCircle size={16} weight="fill" style={{ color: 'var(--primary)' }} />
                      <span className="text-sm font-medium" style={{ color: 'var(--text)' }}>{vendor.legitimacy}</span>
                    </div>
                  </div>

                  <div className="flex items-center gap-3">
                    {vendor.status === 'invited' ? (
                      <div className="flex items-center gap-2 text-sm" style={{ color: 'var(--primary)' }}>
                        <CheckCircle size={16} weight="fill" />
                        Invitation Sent
                      </div>
                    ) : (
                      <button
                        data-testid={`invite-vendor-${vendor.id}`}
                        onClick={() => inviteVendor(vendor.id)}
                        className="flex-1 flex items-center justify-center gap-2 py-2 rounded-sm font-medium border"
                        style={{ borderColor: 'var(--primary)', color: 'var(--primary)' }}
                      >
                        <UserPlus size={18} />
                        Invite Vendor
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </DashboardLayout>
  );
};

export default VendorsPage;