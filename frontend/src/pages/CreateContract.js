import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowLeft, Plus } from '@phosphor-icons/react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL;

const CreateContract = () => {
  const navigate = useNavigate();
  const [loading, setLoading] = useState(false);
  const [formData, setFormData] = useState({
    product: '',
    quantity: '',
    location: '',
    budget: '',
    timeline: ''
  });

  const handleSubmit = async (e) => {
    e.preventDefault();
    setLoading(true);

    try {
      // Use auto-flow endpoint that creates contract and matches vendors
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
        
        // Simulate bid submissions after 2 seconds
        setTimeout(async () => {
          for (let i = 0; i < 2; i++) {
            await fetch(`${BACKEND_URL}/api/simulate/bid/${contract.contract_id}?vendor_index=${i}`, {
              method: 'POST',
              credentials: 'include'
            });
            await new Promise(resolve => setTimeout(resolve, 500));
          }
        }, 2000);
        
        // Redirect to dashboard to see results
        navigate('/buyer');
      }
    } catch (error) {
      console.error('Failed to create contract:', error);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen" style={{ backgroundColor: 'var(--background)' }}>
      <header className="border-b" style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border)' }}>
        <div className="max-w-4xl mx-auto px-6 py-4">
          <button
            onClick={() => navigate('/buyer')}
            className="flex items-center gap-2 text-sm font-medium"
            style={{ color: 'var(--primary)' }}
            data-testid="back-to-dashboard-button"
          >
            <ArrowLeft size={18} />
            Back to Dashboard
          </button>
        </div>
      </header>

      <div className="max-w-4xl mx-auto px-6 py-12">
        <h1 className="text-4xl font-bold mb-2" style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
          Create New Contract
        </h1>
        <p className="mb-8" style={{ color: 'var(--muted)' }}>
          Post a bulk material contract and let our AI match you with qualified suppliers
        </p>

        <form onSubmit={handleSubmit} className="card p-8 space-y-6">
          <div>
            <label style={{ color: 'var(--muted)' }}>Product/Material</label>
            <input
              data-testid="contract-product-input"
              type="text"
              required
              placeholder="e.g., Steel Beams, Raw Materials, Electronics"
              value={formData.product}
              onChange={(e) => setFormData({ ...formData, product: e.target.value })}
            />
          </div>

          <div className="grid-2">
            <div>
              <label style={{ color: 'var(--muted)' }}>Quantity</label>
              <input
                data-testid="contract-quantity-input"
                type="number"
                required
                placeholder="e.g., 5000"
                value={formData.quantity}
                onChange={(e) => setFormData({ ...formData, quantity: e.target.value })}
              />
            </div>
            <div>
              <label style={{ color: 'var(--muted)' }}>Location</label>
              <input
                data-testid="contract-location-input"
                type="text"
                required
                placeholder="e.g., Bangalore, Chennai"
                value={formData.location}
                onChange={(e) => setFormData({ ...formData, location: e.target.value })}
              />
            </div>
          </div>

          <div className="grid-2">
            <div>
              <label style={{ color: 'var(--muted)' }}>Budget (Rs.)</label>
              <input
                data-testid="contract-budget-input"
                type="number"
                step="0.01"
                required
                placeholder="e.g., 250000"
                value={formData.budget}
                onChange={(e) => setFormData({ ...formData, budget: e.target.value })}
              />
            </div>
            <div>
              <label style={{ color: 'var(--muted)' }}>Timeline</label>
              <input
                data-testid="contract-timeline-input"
                type="text"
                required
                placeholder="e.g., 30 days, 2 weeks"
                value={formData.timeline}
                onChange={(e) => setFormData({ ...formData, timeline: e.target.value })}
              />
            </div>
          </div>

          <div className="flex gap-4 pt-4">
            <button
              data-testid="submit-contract-button"
              type="submit"
              disabled={loading}
              className="flex items-center gap-2 px-6 py-3 rounded-sm font-medium text-white"
              style={{ backgroundColor: 'var(--primary)' }}
            >
              <Plus size={18} weight="bold" />
              {loading ? 'Creating...' : 'Create Contract'}
            </button>
            <button
              type="button"
              onClick={() => navigate('/buyer')}
              className="px-6 py-3 rounded-sm font-medium border"
              style={{ borderColor: 'var(--border)', color: 'var(--text)' }}
            >
              Cancel
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};

export default CreateContract;