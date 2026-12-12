import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowLeft, Plus } from '@phosphor-icons/react';

// Relative on purpose: /api is served by the same origin (CRA proxy in dev, Vercel rewrite in production).
const BACKEND_URL = '';

const REACH_TYPES = [
  ['radius', 'Radius (km)'],
  ['city', 'Same city'],
  ['region', 'Same region'],
  ['country', 'One country'],
  ['countries', 'Several countries'],
  ['global', 'Global']
];

const CreateContract = () => {
  const navigate = useNavigate();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [options, setOptions] = useState({ goods_categories: [], service_categories: [], cities: [] });
  const [f, setF] = useState({
    product: '', type: 'goods', category: '', scope: '', quantity_or_hours: '', target_price: '',
    timeline: '', cityIdx: '', latitude: '', longitude: '', city: '', region: '', country: '',
    reachType: 'radius', radius_km: '500', countries: '', closeHours: '168'
  });
  const set = (k, v) => setF((p) => ({ ...p, [k]: v }));

  useEffect(() => {
    fetch(`${BACKEND_URL}/api/reference/options`).then((r) => r.json()).then(setOptions).catch(() => {});
  }, []);

  const pickCity = (idx) => {
    const c = options.cities[idx];
    if (!c) { set('cityIdx', ''); return; }
    setF((p) => ({ ...p, cityIdx: idx, city: c.city, region: c.region, country: c.country,
      latitude: String(c.latitude), longitude: String(c.longitude) }));
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setLoading(true);
    setError('');
    const reach = { type: f.reachType };
    if (f.reachType === 'radius') reach.radius_km = parseFloat(f.radius_km);
    if (f.reachType === 'city') reach.city = f.city;
    if (f.reachType === 'region') reach.region = f.region;
    if (f.reachType === 'country') reach.country = f.country;
    if (f.reachType === 'countries') reach.countries = f.countries.split(',').map((c) => c.trim()).filter(Boolean);
    try {
      const response = await fetch(`${BACKEND_URL}/api/contracts`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({
          product: f.product, type: f.type, category: f.category || null, scope: f.scope,
          quantity_or_hours: parseFloat(f.quantity_or_hours), target_price: parseFloat(f.target_price),
          timeline: f.timeline, location: [f.city, f.country].filter(Boolean).join(', '),
          close_at: new Date(Date.now() + parseFloat(f.closeHours) * 3600 * 1000).toISOString(),
          reach, buyer_latitude: parseFloat(f.latitude), buyer_longitude: parseFloat(f.longitude),
          buyer_city: f.city || null, buyer_region: f.region || null, buyer_country: f.country || null
        })
      });
      if (response.ok) {
        const contract = await response.json();
        navigate(`/bids/${contract.contract_id}`, { state: { contract } });
      } else {
        const data = await response.json().catch(() => ({}));
        setError(typeof data.detail === 'string' ? data.detail : 'Please check the form (reach value, coordinates, numbers).');
      }
    } catch (err) {
      setError('Could not reach the server');
    } finally {
      setLoading(false);
    }
  };

  const categories = f.type === 'goods' ? options.goods_categories : options.service_categories;

  return (
    <div className="min-h-screen" style={{ backgroundColor: 'var(--background)' }}>
      <header className="border-b" style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border)' }}>
        <div className="max-w-4xl mx-auto px-6 py-4">
          <button onClick={() => navigate('/buyer')} className="flex items-center gap-2 text-sm font-medium"
            style={{ color: 'var(--primary)' }} data-testid="back-to-dashboard-button">
            <ArrowLeft size={18} /> Back to Dashboard
          </button>
        </div>
      </header>

      <div className="max-w-4xl mx-auto px-6 py-12">
        <h1 className="text-4xl font-bold mb-2" style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
          New Request
        </h1>
        <p className="mb-8" style={{ color: 'var(--muted)' }}>
          Goods or services. Suppliers are filtered by your reach first, then ranked by category, capacity and rating.
        </p>

        <form onSubmit={handleSubmit} className="card p-8 space-y-6">
          <div className="grid-2">
            <div>
              <label style={{ color: 'var(--muted)' }}>Type</label>
              <select data-testid="contract-type-select" value={f.type}
                onChange={(e) => setF((p) => ({ ...p, type: e.target.value, category: '' }))}>
                <option value="goods">Goods</option>
                <option value="service">Service</option>
              </select>
            </div>
            <div>
              <label style={{ color: 'var(--muted)' }}>Category</label>
              <select data-testid="contract-category-select" value={f.category} onChange={(e) => set('category', e.target.value)}>
                <option value="">Any (match on text)</option>
                {categories.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
            </div>
          </div>

          <div>
            <label style={{ color: 'var(--muted)' }}>Title</label>
            <input data-testid="contract-product-input" required placeholder="e.g., S355 steel beams"
              value={f.product} onChange={(e) => set('product', e.target.value)} />
          </div>

          <div>
            <label style={{ color: 'var(--muted)' }}>{f.type === 'goods' ? 'Specs' : 'Scope of work'}</label>
            <textarea data-testid="contract-scope-input" required rows={4}
              placeholder={f.type === 'goods' ? 'Grade, dimensions, standards, tolerances...' : 'Deliverables, milestones, constraints...'}
              value={f.scope} onChange={(e) => set('scope', e.target.value)} />
          </div>

          <div className="grid-2">
            <div>
              <label style={{ color: 'var(--muted)' }}>{f.type === 'goods' ? 'Quantity (units)' : 'Hours'}</label>
              <input data-testid="contract-quantity-input" type="number" step="any" min="0" required
                value={f.quantity_or_hours} onChange={(e) => set('quantity_or_hours', e.target.value)} />
            </div>
            <div>
              <label style={{ color: 'var(--muted)' }}>Target price (USD, total)</label>
              <input data-testid="contract-target-price-input" type="number" step="0.01" min="0" required
                value={f.target_price} onChange={(e) => set('target_price', e.target.value)} />
            </div>
          </div>

          <div>
            <label style={{ color: 'var(--muted)' }}>Timeline</label>
            <input data-testid="contract-timeline-input" required placeholder="e.g., 30 days"
              value={f.timeline} onChange={(e) => set('timeline', e.target.value)} />
          </div>

          <div className="grid-2">
            <div>
              <label style={{ color: 'var(--muted)' }}>Your location (pick a city, or type coordinates)</label>
              <select data-testid="contract-city-select" value={f.cityIdx} onChange={(e) => pickCity(e.target.value)}>
                <option value="">Custom coordinates</option>
                {options.cities.map((c, i) => <option key={c.city} value={i}>{c.city}, {c.country}</option>)}
              </select>
            </div>
            <div className="grid-2">
              <div>
                <label style={{ color: 'var(--muted)' }}>Latitude</label>
                <input data-testid="contract-lat-input" type="number" step="any" required value={f.latitude}
                  onChange={(e) => set('latitude', e.target.value)} />
              </div>
              <div>
                <label style={{ color: 'var(--muted)' }}>Longitude</label>
                <input data-testid="contract-lon-input" type="number" step="any" required value={f.longitude}
                  onChange={(e) => set('longitude', e.target.value)} />
              </div>
            </div>
          </div>

          <div className="grid-2">
            <div>
              <label style={{ color: 'var(--muted)' }}>Reach</label>
              <select data-testid="contract-reach-select" value={f.reachType} onChange={(e) => set('reachType', e.target.value)}>
                {REACH_TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </div>
            <div>
              {f.reachType === 'radius' && (<>
                <label style={{ color: 'var(--muted)' }}>Radius (km)</label>
                <input data-testid="contract-radius-input" type="number" min="1" required value={f.radius_km}
                  onChange={(e) => set('radius_km', e.target.value)} /></>)}
              {f.reachType === 'city' && (<>
                <label style={{ color: 'var(--muted)' }}>City</label>
                <input data-testid="contract-reach-city-input" required value={f.city} onChange={(e) => set('city', e.target.value)} /></>)}
              {f.reachType === 'region' && (<>
                <label style={{ color: 'var(--muted)' }}>Region</label>
                <input data-testid="contract-reach-region-input" required value={f.region} onChange={(e) => set('region', e.target.value)} /></>)}
              {f.reachType === 'country' && (<>
                <label style={{ color: 'var(--muted)' }}>Country</label>
                <input data-testid="contract-reach-country-input" required value={f.country} onChange={(e) => set('country', e.target.value)} /></>)}
              {f.reachType === 'countries' && (<>
                <label style={{ color: 'var(--muted)' }}>Countries (comma-separated)</label>
                <input data-testid="contract-reach-countries-input" required placeholder="United Kingdom, Germany"
                  value={f.countries} onChange={(e) => set('countries', e.target.value)} /></>)}
            </div>
          </div>

          {error && <p className="text-sm" style={{ color: '#DC2626' }} data-testid="create-error">{error}</p>}

          <div className="flex gap-4 pt-4">
            <button data-testid="submit-contract-button" type="submit" disabled={loading}
              className="flex-1 py-3 rounded-sm font-medium text-white flex items-center justify-center gap-2"
              style={{ backgroundColor: 'var(--primary)', opacity: loading ? 0.6 : 1 }}>
              <Plus size={18} weight="bold" />
              {loading ? 'Matching suppliers...' : 'Post request and match'}
            </button>
            <button type="button" onClick={() => navigate('/buyer')} className="px-6 py-3 rounded-sm font-medium border"
              style={{ borderColor: 'var(--border)', color: 'var(--text)' }}>
              Cancel
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};

export default CreateContract;
