import React, { useState, useEffect } from 'react';
import { useNavigate, useParams, useLocation } from 'react-router-dom';
import DashboardLayout from '../components/DashboardLayout';
import { MapPin, Sparkle, TrendUp, ArrowLeft } from '@phosphor-icons/react';
import { MapContainer, TileLayer, Marker, Popup } from 'react-leaflet';
import 'leaflet/dist/leaflet.css';
import L from 'leaflet';

// Fix Leaflet icon issue
delete L.Icon.Default.prototype._getIconUrl;
L.Icon.Default.mergeOptions({
  iconRetinaUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.7.1/images/marker-icon-2x.png',
  iconUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.7.1/images/marker-icon.png',
  shadowUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.7.1/images/marker-shadow.png',
});

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL;

const BidsView = () => {
  const navigate = useNavigate();
  const { contractId } = useParams();
  const location = useLocation();
  const contract = location.state?.contract;
  
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [bids, setBids] = useState([]);
  const [aiRecommendation, setAiRecommendation] = useState(null);
  const [loadingAI, setLoadingAI] = useState(false);
  const [supplierLocations, setSupplierLocations] = useState([]);

  useEffect(() => {
    loadData();
  }, []);

  const loadData = async () => {
    try {
      const [userRes, bidsRes] = await Promise.all([
        fetch(`${BACKEND_URL}/api/auth/me`, { credentials: 'include' }),
        fetch(`${BACKEND_URL}/api/bids?contract_id=${contractId}`, { credentials: 'include' })
      ]);

      if (!userRes.ok) {
        navigate('/');
        return;
      }

      const userData = await userRes.json();
      setUser(userData);

      if (bidsRes.ok) {
        const bidsData = await bidsRes.json();
        setBids(bidsData);
        
        // Simulate supplier locations
        const locations = bidsData.map((bid, index) => ({
          supplier_name: bid.supplier_name,
          latitude: 40.7128 + (Math.random() - 0.5) * 2,
          longitude: -74.0060 + (Math.random() - 0.5) * 2,
          bid_amount: bid.amount
        }));
        setSupplierLocations(locations);
      }

      setLoading(false);
    } catch (error) {
      console.error('Failed to load data:', error);
      setLoading(false);
    }
  };

  const getAIRecommendations = async () => {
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

  const handleSelectVendor = async (bidId) => {
    if (!contract) return;
    
    try {
      const response = await fetch(`${BACKEND_URL}/api/contracts/${contractId}/select-vendor?bid_id=${bidId}`, {
        method: 'POST',
        credentials: 'include'
      });

      if (response.ok) {
        const result = await response.json();
        alert(`✓ ${result.message}\nVendor: ${result.vendor}\nAmount: $${result.amount.toLocaleString()}`);
        navigate('/contracts');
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

  if (loading) {
    return (
      <div className='min-h-screen flex items-center justify-center' style={{ backgroundColor: 'var(--background)' }}>
        <div className='animate-spin rounded-full h-12 w-12 border-4 border-t-transparent' style={{ borderColor: 'var(--primary)' }}></div>
      </div>
    );
  }

  return (
    <DashboardLayout user={user} onLogout={handleLogout}>
      <div className='p-6'>
        {/* Header */}
        <div className='mb-6'>
          <button
            onClick={() => navigate('/contracts')}
            className='flex items-center gap-2 text-sm font-medium mb-4'
            style={{ color: 'var(--primary)' }}
            data-testid='back-to-contracts-button'
          >
            <ArrowLeft size={16} />
            Back to Contracts
          </button>
          <h2 className='text-2xl font-bold mb-2' style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
            {contract?.product || 'Contract Bids'}
          </h2>
          <p style={{ color: 'var(--muted)' }}>Budget: ${contract?.budget?.toLocaleString()} • Timeline: {contract?.timeline}</p>
        </div>

        {/* AI Recommendation Banner */}
        {aiRecommendation?.best_match && (
          <div className='card p-6 mb-6' style={{ borderColor: 'var(--primary)', backgroundColor: 'var(--surface)' }}>
            <div className='flex items-start gap-4'>
              <Sparkle size={32} weight='fill' style={{ color: 'var(--primary)' }} />
              <div className='flex-1'>
                <div className='flex items-center gap-2 mb-2'>
                  <h3 className='text-lg font-semibold' style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
                    AI Best Match
                  </h3>
                  <TrendUp size={20} weight='fill' style={{ color: 'var(--primary)' }} />
                </div>
                <p className='text-sm mb-3' style={{ color: 'var(--muted)' }}>{aiRecommendation.analysis}</p>
                <div className='flex items-center gap-4'>
                  <div>
                    <span className='text-sm' style={{ color: 'var(--muted)' }}>Recommended: </span>
                    <span className='font-semibold' style={{ color: 'var(--text)' }}>{aiRecommendation.best_match.supplier_name}</span>
                  </div>
                  <div>
                    <span className='text-sm' style={{ color: 'var(--muted)' }}>Score: </span>
                    <span className='font-bold text-lg mono' style={{ color: 'var(--primary)' }}>{aiRecommendation.best_match.score}</span>
                  </div>
                </div>
              </div>
            </div>
          </div>
        )}

        <div className='grid grid-cols-1 lg:grid-cols-2 gap-6 mb-6'>
          {/* Bids List */}
          <div className='card p-6'>
            <div className='flex items-center justify-between mb-4'>
              <h3 className='text-lg font-semibold' style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
                Received Bids ({bids.length})
              </h3>
              {!aiRecommendation && bids.length > 0 && (
                <button
                  data-testid='get-ai-recommendations-button'
                  onClick={getAIRecommendations}
                  disabled={loadingAI}
                  className='flex items-center gap-2 px-3 py-1 rounded-sm text-sm font-medium'
                  style={{ backgroundColor: 'var(--primary)', color: '#FFFFFF' }}
                >
                  <Sparkle size={16} weight='fill' />
                  {loadingAI ? 'Analyzing...' : 'Get AI Analysis'}
                </button>
              )}
            </div>
            <div className='space-y-3 max-h-96 overflow-y-auto'>
              {(aiRecommendation?.recommendations || bids).map((bid) => (
                <div
                  key={bid.bid_id}
                  className='p-4 rounded-sm border'
                  style={{
                    borderColor: bid.bid_id === aiRecommendation?.best_match?.bid_id ? 'var(--primary)' : 'var(--border)',
                    backgroundColor: bid.bid_id === aiRecommendation?.best_match?.bid_id ? 'var(--surface)' : 'transparent'
                  }}
                  data-testid={`bid-card-${bid.bid_id}`}
                >
                  <div className='flex items-center justify-between mb-2'>
                    <div className='font-semibold' style={{ color: 'var(--text)' }}>{bid.supplier_name}</div>
                    {aiRecommendation && (
                      <div className='text-lg font-bold mono' style={{ color: 'var(--primary)' }}>{bid.score || 0}</div>
                    )}
                  </div>
                  <div className='grid grid-cols-2 gap-2 text-sm mb-2'>
                    <div>
                      <span style={{ color: 'var(--muted)' }}>Amount: </span>
                      <span className='font-medium mono' style={{ color: 'var(--text)' }}>${bid.amount.toLocaleString()}</span>
                    </div>
                    <div>
                      <span style={{ color: 'var(--muted)' }}>Timeline: </span>
                      <span className='font-medium' style={{ color: 'var(--text)' }}>{bid.timeline}</span>
                    </div>
                  </div>
                  <p className='text-xs' style={{ color: 'var(--muted)' }}>{bid.notes}</p>
                </div>
              ))}
              {bids.length === 0 && (
                <div className='text-center py-8' style={{ color: 'var(--muted)' }}>
                  No bids received yet
                </div>
              )}
            </div>
          </div>

          {/* Map View */}
          <div className='card p-6'>
            <div className='flex items-center gap-2 mb-4'>
              <MapPin size={20} weight='fill' style={{ color: 'var(--primary)' }} />
              <h3 className='text-lg font-semibold' style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
                Supplier Locations
              </h3>
            </div>
            {supplierLocations.length > 0 ? (
              <div style={{ height: '400px', borderRadius: '2px', overflow: 'hidden' }}>
                <MapContainer
                  center={[40.7128, -74.0060]}
                  zoom={8}
                  style={{ height: '100%', width: '100%' }}
                >
                  <TileLayer
                    url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
                    attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
                  />
                  {supplierLocations.map((loc, index) => (
                    <Marker key={index} position={[loc.latitude, loc.longitude]}>
                      <Popup>
                        <div style={{ color: '#000' }}>
                          <strong>{loc.supplier_name}</strong><br />
                          Bid: ${loc.bid_amount.toLocaleString()}
                        </div>
                      </Popup>
                    </Marker>
                  ))}
                </MapContainer>
              </div>
            ) : (
              <div className='flex items-center justify-center h-96 border rounded-sm' style={{ borderColor: 'var(--border)' }}>
                <p style={{ color: 'var(--muted)' }}>No supplier locations available</p>
              </div>
            )}
          </div>
        </div>
      </div>
    </DashboardLayout>
  );
};

export default BidsView;
