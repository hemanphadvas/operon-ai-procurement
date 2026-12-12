import React, { useState, useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { Cube, SignOut, Plus, Sparkle, TrendUp, Users, CheckCircle, MapPin } from '@phosphor-icons/react';
import { MapContainer, TileLayer, Marker, Popup } from 'react-leaflet';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';

// Fix Leaflet icons
delete L.Icon.Default.prototype._getIconUrl;
L.Icon.Default.mergeOptions({
  iconRetinaUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.7.1/images/marker-icon-2x.png',
  iconUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.7.1/images/marker-icon.png',
  shadowUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.7.1/images/marker-shadow.png',
});

const createColorIcon = (color) => {
  return L.divIcon({
    className: 'custom-marker',
    html: `<div style="background-color: ${color}; width: 24px; height: 24px; border-radius: 50%; border: 3px solid white; box-shadow: 0 2px 6px rgba(0,0,0,0.4);"></div>`,
    iconSize: [24, 24],
    iconAnchor: [12, 12]
  });
};

// Relative on purpose: /api is served by the same origin (CRA proxy in dev, Vercel rewrite in production).
const BACKEND_URL = '';

const SimpleFlow = () => {
  const navigate = useNavigate();
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [showContractForm, setShowContractForm] = useState(false);
  const simulationInProgress = useRef(false);
  
  // Real-time data
  const [liveMetrics, setLiveMetrics] = useState({ total_invites: 0, total_bids: 0, response_rate: 0 });
  const [mapVendors, setMapVendors] = useState([]);
  const [activityFeed, setActivityFeed] = useState([]);
  const [bestSupplier, setBestSupplier] = useState(null);
  const [currentContract, setCurrentContract] = useState(null);
  const [contractCompleted, setContractCompleted] = useState(false);
  
  // Form data
  const [formData, setFormData] = useState({
    product: '',
    quantity: '',
    location: '',
    budget: '',
    timeline: ''
  });

  useEffect(() => {
    checkAuth();
    const interval = setInterval(loadRealData, 3000);
    return () => clearInterval(interval);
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
      loadRealData();
    } catch (error) {
      navigate('/');
    }
  };

  const loadRealData = async () => {
    try {
      const [metricsRes, vendorsRes, activityRes] = await Promise.all([
        fetch(`${BACKEND_URL}/api/metrics/live`, { credentials: 'include' }),
        fetch(`${BACKEND_URL}/api/map/vendors`, { credentials: 'include' }),
        fetch(`${BACKEND_URL}/api/activity/feed?limit=8`, { credentials: 'include' })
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

      // Get active contract
      const contractsRes = await fetch(`${BACKEND_URL}/api/contracts`, { credentials: 'include' });
      if (contractsRes.ok) {
        const contracts = await contractsRes.json();
        const active = contracts.find(c => c.status !== 'completed');
        if (active) {
          setCurrentContract(active);
          
          // Get best supplier if bidding
          if (active.status === 'bidding') {
            const bestRes = await fetch(`${BACKEND_URL}/api/ai/best-supplier/${active.contract_id}`, {
              credentials: 'include'
            });
            if (bestRes.ok) {
              const bestData = await bestRes.json();
              if (bestData.best_supplier) {
                setBestSupplier(bestData.best_supplier);
              }
            }
          }
        }
      }
    } catch (error) {
      console.error('Failed to load data:', error);
    }
  };

  const handleCreateContract = async (e) => {
    e.preventDefault();
    if (simulationInProgress.current) return;
    
    try {
      simulationInProgress.current = true;
      
      // Create contract with auto-flow
      const response = await fetch(`${BACKEND_URL}/api/contracts/auto-flow`, {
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
        const contract = await response.json();
        setCurrentContract(contract);
        setShowContractForm(false);
        setFormData({ product: '', quantity: '', location: '', budget: '', timeline: '' });
        setContractCompleted(false);
        
        // Reload data to show vendors
        await loadRealData();
        
        // Simulate bid submissions after 3 seconds
        setTimeout(() => simulateBids(contract.contract_id), 3000);
      }
    } catch (error) {
      console.error('Failed to create contract:', error);
    }
  };

  const simulateBids = async (contractId) => {
    // Submit bids from 3 vendors
    for (let i = 0; i < 3; i++) {
      await fetch(`${BACKEND_URL}/api/simulate/bid/${contractId}?vendor_index=${i}`, {
        method: 'POST',
        credentials: 'include'
      });
      
      await loadRealData();
      await new Promise(resolve => setTimeout(resolve, 1000));
    }
    
    simulationInProgress.current = false;
  };

  const handleSelectVendor = async (bidId) => {
    if (!currentContract) return;
    
    try {
      const response = await fetch(`${BACKEND_URL}/api/contracts/${currentContract.contract_id}/select-vendor?bid_id=${bidId}`, {
        method: 'POST',
        credentials: 'include'
      });

      if (response.ok) {
        const result = await response.json();
        setContractCompleted(true);
        await loadRealData();
        
        // Reset after 5 seconds
        setTimeout(() => {
          setContractCompleted(false);
          setCurrentContract(null);
          setBestSupplier(null);
        }, 5000);
      }
    } catch (error) {
      console.error('Failed to select vendor:', error);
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

  const formatTimeAgo = (timestamp) => {
    const seconds = Math.floor((new Date() - new Date(timestamp)) / 1000);
    if (seconds < 60) return 'Just now';
    const minutes = Math.floor(seconds / 60);
    if (minutes < 60) return `${minutes}m ago`;
    return `${Math.floor(minutes / 60)}h ago`;
  };

  if (loading) {
    return (
      <div className='min-h-screen flex items-center justify-center' style={{ backgroundColor: 'var(--background)' }}>
        <div className='animate-spin rounded-full h-12 w-12 border-4 border-t-transparent' style={{ borderColor: 'var(--primary)' }}></div>
      </div>
    );
  }

  return (
    <div className='min-h-screen' style={{ backgroundColor: 'var(--background)' }}>
      {/* Header */}
      <header className='border-b' style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border)' }}>
        <div className='max-w-7xl mx-auto px-6 py-4 flex items-center justify-between'>
          <div className='flex items-center gap-3'>
            <Cube size={32} weight='bold' style={{ color: 'var(--primary)' }} />
            <h1 className='text-2xl font-bold' style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
              Operon
            </h1>
          </div>
          <div className='flex items-center gap-4'>
            <span className='text-sm' style={{ color: 'var(--muted)' }}>{user?.name}</span>
            <button
              onClick={handleLogout}
              className='flex items-center gap-2 px-4 py-2 border rounded-sm'
              style={{ borderColor: 'var(--border)', color: 'var(--text)' }}
            >
              <SignOut size={18} />
              Logout
            </button>
          </div>
        </div>
      </header>

      <div className='max-w-7xl mx-auto px-6 py-8'>
        {/* Success Message */}
        {contractCompleted && (
          <div className='mb-6 p-6 rounded-sm' style={{ backgroundColor: '#10B981', color: '#FFFFFF' }}>
            <div className='text-2xl font-bold mb-2'>✓ Contract Successfully Fulfilled!</div>
            <div>Your procurement has been completed.</div>
          </div>
        )}

        {/* Contract Creation */}
        {!currentContract && !showContractForm && (
          <div className='card p-12 text-center mb-8'>
            <h2 className='text-3xl font-bold mb-4' style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
              Start Your Procurement Journey
            </h2>
            <p className='mb-6' style={{ color: 'var(--muted)' }}>
              Create a contract and watch our AI instantly match you with qualified vendors
            </p>
            <button
              onClick={() => setShowContractForm(true)}
              className='inline-flex items-center gap-2 px-8 py-4 rounded-sm font-medium text-white text-lg'
              style={{ backgroundColor: 'var(--primary)' }}
              data-testid='create-first-contract-button'
            >
              <Plus size={24} weight='bold' />
              Create Contract
            </button>
          </div>
        )}

        {showContractForm && (
          <div className='card p-8 mb-8'>
            <h3 className='text-2xl font-bold mb-6' style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
              New Contract
            </h3>
            <form onSubmit={handleCreateContract} className='grid grid-cols-2 gap-4'>
              <div>
                <label>Product/Material</label>
                <input
                  type='text'
                  required
                  value={formData.product}
                  onChange={(e) => setFormData({ ...formData, product: e.target.value })}
                  placeholder='e.g., Steel Beams'
                />
              </div>
              <div>
                <label>Quantity</label>
                <input
                  type='number'
                  required
                  value={formData.quantity}
                  onChange={(e) => setFormData({ ...formData, quantity: e.target.value })}
                  placeholder='e.g., 5000'
                />
              </div>
              <div>
                <label>Location</label>
                <input
                  type='text'
                  required
                  value={formData.location}
                  onChange={(e) => setFormData({ ...formData, location: e.target.value })}
                  placeholder='e.g., Chennai'
                />
              </div>
              <div>
                <label>Budget ($)</label>
                <input
                  type='number'
                  required
                  value={formData.budget}
                  onChange={(e) => setFormData({ ...formData, budget: e.target.value })}
                  placeholder='e.g., 250000'
                />
              </div>
              <div className='col-span-2'>
                <label>Timeline</label>
                <input
                  type='text'
                  required
                  value={formData.timeline}
                  onChange={(e) => setFormData({ ...formData, timeline: e.target.value })}
                  placeholder='e.g., 30 days'
                />
              </div>
              <div className='col-span-2 flex gap-3'>
                <button
                  type='submit'
                  className='px-6 py-3 rounded-sm font-medium text-white'
                  style={{ backgroundColor: 'var(--primary)' }}
                >
                  Create & Match Vendors
                </button>
                <button
                  type='button'
                  onClick={() => setShowContractForm(false)}
                  className='px-6 py-3 border rounded-sm'
                  style={{ borderColor: 'var(--border)' }}
                >
                  Cancel
                </button>
              </div>
            </form>
          </div>
        )}

        {/* Main Dashboard - Only show when contract exists */}
        {currentContract && (
          <>
            {/* Live Metrics */}
            <div className='grid grid-cols-1 md:grid-cols-3 gap-4 mb-8'>
              <div className='card p-5'>
                <div className='flex items-center gap-3 mb-3'>
                  <Users size={28} style={{ color: 'var(--primary)' }} weight='fill' />
                  <div>
                    <div className='text-3xl font-bold mono' style={{ color: 'var(--text)' }}>
                      {liveMetrics.total_invites}
                    </div>
                    <div className='text-sm' style={{ color: 'var(--muted)' }}>Vendors Invited</div>
                  </div>
                </div>
              </div>

              <div className='card p-5'>
                <div className='flex items-center gap-3 mb-3'>
                  <CheckCircle size={28} style={{ color: '#10B981' }} weight='fill' />
                  <div>
                    <div className='text-3xl font-bold mono' style={{ color: 'var(--text)' }}>
                      {liveMetrics.total_bids}
                    </div>
                    <div className='text-sm' style={{ color: 'var(--muted)' }}>Bids Received</div>
                  </div>
                </div>
              </div>

              <div className='card p-5'>
                <div className='flex items-center gap-3 mb-3'>
                  <TrendUp size={28} style={{ color: '#FBBF24' }} weight='fill' />
                  <div>
                    <div className='text-3xl font-bold mono' style={{ color: 'var(--text)' }}>
                      {liveMetrics.response_rate}%
                    </div>
                    <div className='text-sm' style={{ color: 'var(--muted)' }}>Response Rate</div>
                  </div>
                </div>
              </div>
            </div>

            <div className='grid grid-cols-1 lg:grid-cols-3 gap-8'>
              {/* Map + Vendors */}
              <div className='lg:col-span-2 space-y-6'>
                {/* Live Vendor Map */}
                <div className='card p-6'>
                  <div className='flex items-center gap-2 mb-4'>
                    <MapPin size={24} weight='fill' style={{ color: 'var(--primary)' }} />
                    <h3 className='text-xl font-bold' style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
                      Live Vendor Map
                    </h3>
                  </div>
                  <div className='mb-3 flex gap-4 text-sm' style={{ color: 'var(--muted)' }}>
                    <div className='flex items-center gap-2'>
                      <div style={{ width: 12, height: 12, borderRadius: '50%', backgroundColor: '#FBBF24' }}></div>
                      Invited
                    </div>
                    <div className='flex items-center gap-2'>
                      <div style={{ width: 12, height: 12, borderRadius: '50%', backgroundColor: '#10B981' }}></div>
                      Bid Submitted
                    </div>
                  </div>
                  <div style={{ height: '400px', borderRadius: '2px', overflow: 'hidden' }}>
                    {mapVendors.length > 0 ? (
                      <MapContainer center={[13.0827, 77.5946]} zoom={6} style={{ height: '100%', width: '100%' }}>
                        <TileLayer url='https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png' attribution='&copy; OpenStreetMap' />
                        {mapVendors.map((vendor, index) => {
                          const color = vendor.status === 'bid_submitted' ? '#10B981' : '#FBBF24';
                          return (
                            <Marker key={index} position={[vendor.latitude, vendor.longitude]} icon={createColorIcon(color)}>
                              <Popup>
                                <div style={{ color: '#000' }}>
                                  <strong>{vendor.name}</strong><br />
                                  {vendor.location}<br />
                                  Rating: {vendor.rating}/5<br />
                                  Status: <strong>{vendor.status.replace('_', ' ')}</strong>
                                </div>
                              </Popup>
                            </Marker>
                          );
                        })}
                      </MapContainer>
                    ) : (
                      <div className='flex items-center justify-center h-full border rounded-sm' style={{ borderColor: 'var(--border)' }}>
                        <p style={{ color: 'var(--muted)' }}>Vendors will appear here...</p>
                      </div>
                    )}
                  </div>
                </div>

                {/* Vendor Cards */}
                <div className='space-y-3'>
                  {mapVendors.map((vendor, index) => (
                    <div key={index} className='card p-5 hover:shadow-lg transition-shadow'>
                      <div className='flex items-center justify-between'>
                        <div className='flex-1'>
                          <div className='font-bold text-lg mb-1' style={{ color: 'var(--text)' }}>{vendor.name}</div>
                          <div className='text-sm mb-2' style={{ color: 'var(--muted)' }}>
                            {vendor.location} • Rating: {vendor.rating}/5
                          </div>
                          <span className={`badge ${vendor.status === 'bid_submitted' ? 'badge-completed' : 'badge-pending'}`}>
                            {vendor.status === 'bid_submitted' ? 'Bid Submitted' : 'Invited'}
                          </span>
                        </div>
                        {vendor.status === 'bid_submitted' && bestSupplier && vendor.name === bestSupplier.supplier_name && (
                          <button
                            onClick={() => handleSelectVendor(bestSupplier.bid_id)}
                            className='px-6 py-3 rounded-sm font-medium text-white'
                            style={{ backgroundColor: 'var(--primary)' }}
                          >
                            Select Vendor
                          </button>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              {/* Right Column */}
              <div className='space-y-6'>
                {/* AI Best Match */}
                {bestSupplier && (
                  <div className='card p-6' style={{ borderColor: 'var(--primary)' }}>
                    <div className='flex items-center gap-2 mb-4'>
                      <Sparkle size={24} weight='fill' style={{ color: 'var(--primary)' }} />
                      <h3 className='text-lg font-bold' style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
                        AI Best Match
                      </h3>
                    </div>
                    <div className='text-xl font-bold mb-2' style={{ color: 'var(--text)' }}>
                      {bestSupplier.supplier_name}
                    </div>
                    <div className='text-4xl font-bold mono mb-3' style={{ color: 'var(--primary)' }}>
                      {bestSupplier.score}%
                    </div>
                    <div className='text-sm mb-4' style={{ color: 'var(--muted)' }}>
                      {bestSupplier.reason}
                    </div>
                    <div className='pt-3 border-t' style={{ borderColor: 'var(--border)' }}>
                      <div className='text-sm'>
                        Bid Amount: <span className='font-bold mono text-lg' style={{ color: 'var(--text)' }}>
                          ${bestSupplier.amount?.toLocaleString()}
                        </span>
                      </div>
                    </div>
                  </div>
                )}

                {/* Activity Feed */}
                <div className='card p-6'>
                  <h3 className='text-lg font-bold mb-4' style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
                    Live Activity
                  </h3>
                  <div className='space-y-3 max-h-96 overflow-y-auto'>
                    {activityFeed.map((activity, index) => (
                      <div key={index} className='p-3 rounded-sm border' style={{ borderColor: 'var(--border)' }}>
                        <div className='text-sm font-medium mb-1' style={{ color: 'var(--text)' }}>
                          {activity.event_type === 'contract_created' && '📄 Contract created'}
                          {activity.event_type === 'bid_submitted' && `💰 ${activity.details.vendor_name} submitted bid`}
                          {activity.event_type === 'vendor_invited' && `📨 ${activity.details.vendor_name} invited`}
                          {activity.event_type === 'contract_completed' && '✅ Contract completed'}
                        </div>
                        <div className='text-xs' style={{ color: 'var(--muted)' }}>
                          {formatTimeAgo(activity.timestamp)}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
};

export default SimpleFlow;
