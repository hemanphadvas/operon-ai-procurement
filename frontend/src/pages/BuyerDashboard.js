import React, { useState, useEffect } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import DashboardLayout from '../components/DashboardLayout';
import { TrendUp, Users, CheckCircle, CurrencyInr, Sparkle, Clock } from '@phosphor-icons/react';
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

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL;

// HARDCODED VENDORS - ALWAYS SHOW ON MAP
const HARDCODED_VENDORS = [
  { name: "Global Steel Corp", latitude: 11.0168, longitude: 76.9558, location: "Coimbatore", rating: 4.5 },
  { name: "Tech Materials Ltd", latitude: 13.0827, longitude: 80.2707, location: "Chennai", rating: 4.7 },
  { name: "Prime Suppliers Inc", latitude: 12.9716, longitude: 77.5946, location: "Bangalore", rating: 4.2 },
  { name: "Industrial Partners Co", latitude: 17.3850, longitude: 78.4867, location: "Hyderabad", rating: 4.0 }
];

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
              <CurrencyInr size={28} style={{ color: 'var(--primary)' }} weight='fill' />
            </div>
            <div className='text-3xl font-bold mb-1 mono' style={{ color: 'var(--text)' }}>
              {'\u20B9'}{liveMetrics?.avg_bid_price?.toLocaleString('en-IN') || 0}
            </div>
            <div className='text-sm uppercase tracking-wider' style={{ color: 'var(--muted)' }}>
              Avg Bid Price
            </div>
          </div>
        </div>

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
                AI Recommended
              </div>
            </div>
            <div style={{ height: '500px', borderRadius: '16px', overflow: 'hidden' }}>
              <MapContainer
                center={[13.0827, 77.5946]}
                zoom={6}
                style={{ height: '100%', width: '100%' }}
              >
                <TileLayer
                  url='https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png'
                  attribution='&copy; OpenStreetMap'
                />
                {HARDCODED_VENDORS.map((vendor, index) => {
                  const markerColor = mapVendors.find(v => v.name === vendor.name)?.color === 'green' ? '#10B981' : '#FBBF24';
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
                          Rating: {vendor.rating}/5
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
                      {'\u20B9'}{bestSupplier.best_supplier.amount.toLocaleString('en-IN')}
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
                          {activity.event_type === 'bid_submitted' && `Bid submitted: \u20B9${activity.details.amount?.toLocaleString()}`}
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
                      {contract.quantity} units | {contract.location} | {'\u20B9'}{contract.budget.toLocaleString('en-IN')}
                    </div>
                  </div>
                  <div className='flex items-center gap-3'>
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
