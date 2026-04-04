import React, { useState, useEffect } from 'react';
import { useNavigate, useParams, useLocation } from 'react-router-dom';
import DashboardLayout from '../components/DashboardLayout';
import { MapPin, ArrowLeft, Star, Phone, EnvelopeSimple, CheckCircle } from '@phosphor-icons/react';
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

const PREDEFINED_VENDORS = [
  {
    name: "Global Steel Corp",
    latitude: 11.0168, longitude: 76.9558,
    location: "Coimbatore", rating: 4.5,
    phone: "+91 422 256 7890", email: "sales@globalsteel.co.in",
    distance: "320 km"
  },
  {
    name: "Tech Materials Ltd",
    latitude: 13.0827, longitude: 80.2707,
    location: "Chennai", rating: 4.7,
    phone: "+91 44 2815 3400", email: "bids@techmaterials.in",
    distance: "180 km"
  },
  {
    name: "Prime Suppliers Inc",
    latitude: 12.9716, longitude: 77.5946,
    location: "Bangalore", rating: 4.2,
    phone: "+91 80 4112 6700", email: "procurement@primesuppliers.in",
    distance: "45 km"
  },
  {
    name: "Industrial Partners Co",
    latitude: 17.3850, longitude: 78.4867,
    location: "Hyderabad", rating: 4.0,
    phone: "+91 40 6634 2100", email: "contracts@industrialpartners.in",
    distance: "570 km"
  }
];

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
  const contract = location.state?.contract;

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
      await loadBids();
      setLoading(false);
    } catch (error) {
      console.error('Failed to load data:', error);
      setLoading(false);
    }
  };

  const loadBids = async () => {
    try {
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
        alert(`Vendor Selected!\n${vendorName} - Amount: Rs.${result.amount.toLocaleString('en-IN')}`);
        navigate('/contracts');
      }
    } catch (error) {
      console.error('Failed to select vendor:', error);
    } finally {
      setSelecting(null);
    }
  };

  const handleLogout = async () => {
    try {
      await fetch(`${BACKEND_URL}/api/auth/logout`, { method: 'POST', credentials: 'include' });
      navigate('/');
    } catch { navigate('/'); }
  };

  const getVendorBid = (vendorName) => bids.find(b => b.supplier_name === vendorName);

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
            Budget: Rs.{contract?.budget?.toLocaleString('en-IN')} | Timeline: {contract?.timeline} | {contract?.location}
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
              center={[13.5, 78.5]}
              zoom={6}
              style={{ height: '100%', width: '100%' }}
            >
              <TileLayer
                url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
                attribution='&copy; OpenStreetMap'
              />
              {PREDEFINED_VENDORS.map((vendor, index) => (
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
                        <><br />Bid: Rs.{getVendorBid(vendor.name).amount.toLocaleString('en-IN')}</>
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
            Vendors ({PREDEFINED_VENDORS.length})
          </h3>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {PREDEFINED_VENDORS.map((vendor, index) => {
              const bid = getVendorBid(vendor.name);
              const bidAmount = bid ? bid.amount : contract?.budget ? Math.round(contract.budget * (0.85 + index * 0.05)) : 0;
              return (
                <div
                  key={vendor.name}
                  className="card p-5"
                  style={{ borderLeft: bid ? '4px solid #10B981' : '4px solid #FBBF24' }}
                  data-testid={`vendor-card-${index}`}
                >
                  <div className="flex items-start justify-between mb-3">
                    <div>
                      <h4 className="text-base font-semibold" style={{ color: 'var(--text)' }}>{vendor.name}</h4>
                      <p className="text-xs" style={{ color: 'var(--muted)' }}>{vendor.location}</p>
                    </div>
                    <div className="flex items-center gap-1 px-2 py-1 rounded-lg" style={{ backgroundColor: 'rgba(16,185,129,0.1)' }}>
                      <Star size={14} weight="fill" style={{ color: '#FBBF24' }} />
                      <span className="text-sm font-semibold" style={{ color: 'var(--text)' }}>{vendor.rating}</span>
                    </div>
                  </div>

                  <div className="grid grid-cols-2 gap-y-2 text-sm mb-4" style={{ color: 'var(--muted)' }}>
                    <div>
                      <span className="text-xs uppercase tracking-wide">Distance</span>
                      <div className="font-medium" style={{ color: 'var(--text)' }}>{vendor.distance}</div>
                    </div>
                    <div>
                      <span className="text-xs uppercase tracking-wide">Bid Amount</span>
                      <div className="font-bold mono" style={{ color: 'var(--primary)' }}>
                        Rs.{bidAmount.toLocaleString('en-IN')}
                      </div>
                    </div>
                  </div>

                  <div className="space-y-1 text-sm mb-4" style={{ color: 'var(--muted)' }}>
                    <div className="flex items-center gap-2">
                      <Phone size={14} />
                      <span>{vendor.phone}</span>
                    </div>
                    <div className="flex items-center gap-2">
                      <EnvelopeSimple size={14} />
                      <span>{vendor.email}</span>
                    </div>
                  </div>

                  <button
                    data-testid={`select-vendor-button-${index}`}
                    onClick={() => {
                      if (bid) {
                        handleSelectVendor(bid.bid_id, vendor.name);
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
