import React, { useState, useEffect } from 'react';
import { useNavigate, useParams, useLocation } from 'react-router-dom';
import DashboardLayout from '../components/DashboardLayout';
import { MapPin, ArrowLeft, Star, CheckCircle } from '@phosphor-icons/react';
import { MapContainer, TileLayer, Marker, Popup } from 'react-leaflet';
import 'leaflet/dist/leaflet.css';
import L from 'leaflet';

delete L.Icon.Default.prototype._getIconUrl;
L.Icon.Default.mergeOptions({
  iconRetinaUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.7.1/images/marker-icon-2x.png',
  iconUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.7.1/images/marker-icon.png',
  shadowUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.7.1/images/marker-shadow.png',
});

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL;

const createColorIcon = (color) => {
  return L.divIcon({
    className: 'custom-marker',
    html: `<div style="background-color: ${color}; width: 22px; height: 22px; border-radius: 50%; border: 3px solid white; box-shadow: 0 2px 6px rgba(0,0,0,0.3);"></div>`,
    iconSize: [22, 22],
    iconAnchor: [11, 11]
  });
};

const BidsView = () => {
  const navigate = useNavigate();
  const { contractId } = useParams();
  const location = useLocation();
  const [contract, setContract] = useState(location.state?.contract || null);
  const [matches, setMatches] = useState([]);
  const [vendors, setVendors] = useState([]);

  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [bids, setBids] = useState([]);
  const [selecting, setSelecting] = useState(null);

  useEffect(() => {
    loadData();
    const interval = setInterval(loadBids, 3000);
    return () => clearInterval(interval);
  }, []);

  const loadData = async () => {
    try {
      const userRes = await fetch(`${BACKEND_URL}/api/auth/me`, { credentials: 'include' });
      if (!userRes.ok) { navigate('/'); return; }
      const userData = await userRes.json();
      setUser(userData);
      if (!contract) {
        const cRes = await fetch(`${BACKEND_URL}/api/contracts/${contractId}`, { credentials: 'include' });
        if (cRes.ok) setContract(await cRes.json());
      }
      await loadBids();
      setLoading(false);
    } catch (error) {
      console.error('Failed to load data:', error);
      setLoading(false);
    }
  };

  const loadBids = async () => {
    try {
      const [mRes, vRes] = await Promise.all([
        fetch(`${BACKEND_URL}/api/matches?contract_id=${contractId}`, { credentials: 'include' }),
        fetch(`${BACKEND_URL}/api/map/vendors?contract_id=${contractId}`, { credentials: 'include' })
      ]);
      if (mRes.ok) setMatches(await mRes.json());
      if (vRes.ok) setVendors((await vRes.json()).vendors);
      const bidsRes = await fetch(`${BACKEND_URL}/api/bids?contract_id=${contractId}`, { credentials: 'include' });
      if (bidsRes.ok) {
        const bidsData = await bidsRes.json();
        setBids(bidsData);
      }
    } catch (error) {
      console.error('Failed to load bids:', error);
    }
  };

  const handleSelectVendor = async (bidId, vendorName) => {
    setSelecting(bidId);
    try {
      const response = await fetch(`${BACKEND_URL}/api/contracts/${contractId}/select-vendor?bid_id=${bidId}`, {
        method: 'POST',
        credentials: 'include'
      });
      if (response.ok) {
        const result = await response.json();
        alert(`Vendor Selected!\n${vendorName} - Amount: $${result.amount.toLocaleString('en-US')}`);
        navigate('/contracts');
      }
    } catch (error) {
      console.error('Failed to select vendor:', error);
    } finally {
      setSelecting(null);
    }
  };

  const simulateSupplier = async () => {
    // Demo only: the next matched supplier without a bid submits a flagged, simulated bid.
    const sorted = [...matches].sort((x, y) => y.score - x.score);
    const idx = sorted.findIndex(m => !bids.find(b => b.supplier_id === m.supplier_id));
    if (idx < 0) return;
    await fetch(`${BACKEND_URL}/api/simulate/bid/${contractId}?vendor_index=${idx}`, { method: 'POST', credentials: 'include' });
    loadBids();
  };

  const handleLogout = async () => {
    try {
      await fetch(`${BACKEND_URL}/api/auth/logout`, { method: 'POST', credentials: 'include' });
      navigate('/');
    } catch { navigate('/'); }
  };

  const getVendorBid = (vendorName) => bids.find(b => b.supplier_name === vendorName);
  const centre = contract?.buyer_latitude != null ? [contract.buyer_latitude, contract.buyer_longitude] : [30, 10];

  const getMarkerColor = (vendorName) => {
    const bid = getVendorBid(vendorName);
    return bid ? '#10B981' : '#FBBF24';
  };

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
        <div className="mb-6">
          <button
            onClick={() => navigate('/contracts')}
            className="flex items-center gap-2 text-sm font-medium mb-4"
            style={{ color: 'var(--primary)' }}
            data-testid="back-to-contracts-button"
          >
            <ArrowLeft size={16} />
            Back to Contracts
          </button>
          <h2 className="text-2xl font-bold mb-1" style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
            {contract?.product || 'Contract Bids'}
          </h2>
          <p className="text-sm" style={{ color: 'var(--muted)' }}>
            {contract?.type} | Target price: ${contract?.target_price?.toLocaleString('en-US')} | Timeline: {contract?.timeline} | {contract?.location} | Reach: {contract?.reach?.type}{contract?.reach?.radius_km ? ` ${contract.reach.radius_km} km` : ''}
          </p>
        </div>

        {/* MAP - FULL WIDTH ON TOP */}
        <div className="card p-4 mb-6" data-testid="bids-map-section">
          <div className="flex items-center gap-2 mb-3">
            <MapPin size={20} weight="fill" style={{ color: 'var(--primary)' }} />
            <h3 className="text-base font-semibold" style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
              Matched Vendors
            </h3>
            <div className="flex items-center gap-4 ml-auto text-xs" style={{ color: 'var(--muted)' }}>
              <span className="flex items-center gap-1">
                <span style={{ width: 10, height: 10, borderRadius: '50%', backgroundColor: '#10B981', display: 'inline-block' }}></span>
                Bid Submitted
              </span>
              <span className="flex items-center gap-1">
                <span style={{ width: 10, height: 10, borderRadius: '50%', backgroundColor: '#FBBF24', display: 'inline-block' }}></span>
                Invited
              </span>
            </div>
          </div>
          <div style={{ height: '340px', borderRadius: '12px', overflow: 'hidden' }}>
            <MapContainer
              center={centre}
              zoom={contract?.reach?.type === 'radius' ? 5 : 3}
              style={{ height: '100%', width: '100%' }}
            >
              <TileLayer
                url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
                attribution='&copy; OpenStreetMap'
              />
              {vendors.map((vendor, index) => (
                <Marker
                  key={index}
                  position={[vendor.latitude, vendor.longitude]}
                  icon={createColorIcon(getMarkerColor(vendor.name))}
                >
                  <Popup>
                    <div style={{ color: '#000', fontSize: '13px' }}>
                      <strong>{vendor.name}</strong><br />
                      {vendor.location}<br />
                      Rating: {vendor.rating}/5
                      {getVendorBid(vendor.name) && (
                        <><br />Bid: ${getVendorBid(vendor.name).amount.toLocaleString('en-US')}</>
                      )}
                    </div>
                  </Popup>
                </Marker>
              ))}
            </MapContainer>
          </div>
        </div>

        {/* VENDOR LIST BELOW MAP */}
        <div data-testid="vendor-list-section">
          <h3 className="text-base font-semibold mb-4" style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
            Matched suppliers ({matches.length})
          </h3>
          <button
            data-testid="simulated-supplier-button"
            onClick={simulateSupplier}
            className="mb-4 px-4 py-2 rounded-xl text-sm font-medium border"
            style={{ borderColor: 'var(--border)', color: 'var(--text)' }}
          >
            Simulated supplier
          </button>
          {matches.length === 0 && (
            <p className="text-sm mb-4" style={{ color: 'var(--muted)' }}>No suppliers within this request's reach and category.</p>
          )}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {[...matches].sort((x, y) => y.score - x.score).map((m, index) => {
              const vendor = vendors.find(v => v.user_id === m.supplier_id) || { name: m.supplier_name, location: '', rating: 0 };
              const bid = bids.find(bb => bb.supplier_id === m.supplier_id);
              return (
                <div
                  key={m.match_id}
                  className="card p-5"
                  style={{ borderLeft: bid ? '4px solid #10B981' : '4px solid #FBBF24' }}
                  data-testid={`vendor-card-${index}`}
                >
                  <div className="flex items-start justify-between mb-3">
                    <div>
                      <h4 className="text-base font-semibold" style={{ color: 'var(--text)' }}>{m.supplier_name}</h4>
                      <p className="text-xs" style={{ color: 'var(--muted)' }}>{vendor.location}</p>
                    </div>
                    <div className="flex items-center gap-1 px-2 py-1 rounded-lg" style={{ backgroundColor: 'rgba(16,185,129,0.1)' }}>
                      <Star size={14} weight="fill" style={{ color: '#FBBF24' }} />
                      <span className="text-sm font-semibold" style={{ color: 'var(--text)' }}>{vendor.rating}</span>
                    </div>
                  </div>

                  <div className="grid grid-cols-3 gap-y-2 text-sm mb-4" style={{ color: 'var(--muted)' }}>
                    <div>
                      <span className="text-xs uppercase tracking-wide">Match score</span>
                      <div className="font-medium" style={{ color: 'var(--text)' }}>{m.score}</div>
                    </div>
                    <div>
                      <span className="text-xs uppercase tracking-wide">Distance</span>
                      <div className="font-medium" style={{ color: 'var(--text)' }}>{m.distance_km != null ? `${Math.round(m.distance_km)} km` : 'n/a'}</div>
                    </div>
                    <div>
                      <span className="text-xs uppercase tracking-wide">Bid</span>
                      <div className="font-bold mono" style={{ color: 'var(--primary)' }}>
                        {bid ? `$${bid.amount.toLocaleString('en-US')}` : 'none yet'}
                      </div>
                    </div>
                  </div>
                  {bid?.simulated && (
                    <p className="text-xs mb-3" style={{ color: '#B45309' }}>Simulated supplier: demo bid, not a real offer.</p>
                  )}

                  <button
                    data-testid={`select-vendor-button-${index}`}
                    onClick={() => {
                      if (bid) {
                        handleSelectVendor(bid.bid_id, m.supplier_name);
                      }
                    }}
                    disabled={!bid || selecting === bid?.bid_id}
                    className="w-full py-2 rounded-xl text-sm font-semibold flex items-center justify-center gap-2 transition-all"
                    style={{
                      backgroundColor: bid ? 'var(--primary)' : 'var(--border)',
                      color: bid ? '#fff' : 'var(--muted)',
                      cursor: bid ? 'pointer' : 'not-allowed',
                      opacity: selecting === bid?.bid_id ? 0.6 : 1
                    }}
                  >
                    {bid ? (
                      <>
                        <CheckCircle size={16} weight="bold" />
                        {selecting === bid?.bid_id ? 'Selecting...' : 'Select Vendor'}
                      </>
                    ) : (
                      'Awaiting Bid...'
                    )}
                  </button>
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </DashboardLayout>
  );
};

export default BidsView;
