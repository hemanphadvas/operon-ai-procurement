import React, { useState, useEffect } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import { ShoppingCart, Package, UserCircle } from '@phosphor-icons/react';

// Relative on purpose: /api is served by the same origin (CRA proxy in dev, Vercel rewrite in production).
const BACKEND_URL = '';

const RoleSelection = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const [user, setUser] = useState(location.state?.user || null);
  const [loading, setLoading] = useState(!user);

  useEffect(() => {
    if (!user) {
      checkAuth();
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
    } catch (error) {
      navigate('/');
    }
  };

  const selectRole = async (role) => {
    try {
      const response = await fetch(`${BACKEND_URL}/api/auth/role?role=${role}`, {
        method: 'PUT',
        credentials: 'include'
      });

      if (!response.ok) throw new Error('Failed to update role');

      if (role === 'buyer') {
        navigate('/buyer');
      } else if (role === 'supplier') {
        navigate('/supplier');
      } else if (role === 'admin') {
        navigate('/admin');
      }
    } catch (error) {
      console.error('Role update failed:', error);
    }
  };

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-white">
        <div className="animate-spin rounded-full h-12 w-12 border-4 border-[#002FA7] border-t-transparent"></div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-white flex items-center justify-center p-8">
      <div className="max-w-4xl w-full">
        <div className="text-center mb-12">
          <h1 className="text-4xl font-bold mb-4" style={{ fontFamily: 'Cabinet Grotesk, sans-serif' }}>Welcome to VendorLink</h1>
          <p className="text-lg text-[#52525B]">Choose your role to get started</p>
        </div>

        <div className="grid md:grid-cols-3 gap-6">
          <button
            data-testid="select-buyer-role"
            onClick={() => selectRole('buyer')}
            className="p-8 border-2 border-[#E4E4E7] hover:border-[#002FA7] bg-white hover:shadow-sm transition-all rounded-sm text-left"
          >
            <ShoppingCart size={48} weight="regular" className="text-[#002FA7] mb-4" />
            <h3 className="text-xl font-semibold mb-2" style={{ fontFamily: 'Cabinet Grotesk, sans-serif' }}>Buyer</h3>
            <p className="text-sm text-[#52525B]">Post contracts and receive bids from qualified suppliers</p>
          </button>

          <button
            data-testid="select-supplier-role"
            onClick={() => selectRole('supplier')}
            className="p-8 border-2 border-[#E4E4E7] hover:border-[#002FA7] bg-white hover:shadow-sm transition-all rounded-sm text-left"
          >
            <Package size={48} weight="regular" className="text-[#002FA7] mb-4" />
            <h3 className="text-xl font-semibold mb-2" style={{ fontFamily: 'Cabinet Grotesk, sans-serif' }}>Supplier</h3>
            <p className="text-sm text-[#52525B]">Receive AI-matched contracts and submit competitive bids</p>
          </button>

          <button
            data-testid="select-admin-role"
            onClick={() => selectRole('admin')}
            className="p-8 border-2 border-[#E4E4E7] hover:border-[#002FA7] bg-white hover:shadow-sm transition-all rounded-sm text-left"
          >
            <UserCircle size={48} weight="regular" className="text-[#002FA7] mb-4" />
            <h3 className="text-xl font-semibold mb-2" style={{ fontFamily: 'Cabinet Grotesk, sans-serif' }}>Admin</h3>
            <p className="text-sm text-[#52525B]">Validate AI matches and manage contract routing</p>
          </button>
        </div>
      </div>
    </div>
  );
};

export default RoleSelection;