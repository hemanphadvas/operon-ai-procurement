import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowLeft, User, Building, Envelope } from '@phosphor-icons/react';

// Relative on purpose: /api is served by the same origin (CRA proxy in dev, Vercel rewrite in production).
const BACKEND_URL = '';

const Account = () => {
  const navigate = useNavigate();
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [editing, setEditing] = useState(false);
  const [companyName, setCompanyName] = useState('');

  useEffect(() => {
    loadUserData();
  }, []);

  const loadUserData = async () => {
    try {
      const response = await fetch(`${BACKEND_URL}/api/auth/me`, {
        credentials: 'include'
      });

      if (response.ok) {
        const data = await response.json();
        setUser(data);
        setCompanyName(data.company_name || '');
      } else {
        navigate('/');
      }

      setLoading(false);
    } catch (error) {
      console.error('Failed to load user data:', error);
      setLoading(false);
    }
  };

  const handleUpdateProfile = async () => {
    try {
      const response = await fetch(`${BACKEND_URL}/api/auth/profile?company_name=${encodeURIComponent(companyName)}`, {
        method: 'PUT',
        credentials: 'include'
      });

      if (response.ok) {
        setEditing(false);
        loadUserData();
      }
    } catch (error) {
      console.error('Failed to update profile:', error);
    }
  };

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center" style={{ backgroundColor: 'var(--background)' }}>
        <div className="animate-spin rounded-full h-12 w-12 border-4 border-t-transparent" style={{ borderColor: 'var(--primary)' }}></div>
      </div>
    );
  }

  return (
    <div className="min-h-screen" style={{ backgroundColor: 'var(--background)' }}>
      <header className="border-b" style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border)' }}>
        <div className="max-w-4xl mx-auto px-6 py-4">
          <button
            onClick={() => navigate(-1)}
            className="flex items-center gap-2 text-sm font-medium"
            style={{ color: 'var(--primary)' }}
            data-testid="back-button"
          >
            <ArrowLeft size={18} />
            Back
          </button>
        </div>
      </header>

      <div className="max-w-4xl mx-auto px-6 py-12">
        <h1 className="text-4xl font-bold mb-2" style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
          Account
        </h1>
        <p className="mb-8" style={{ color: 'var(--muted)' }}>
          Manage your profile and business information
        </p>

        <div className="space-y-6">
          {/* Profile Card */}
          <div className="card p-6">
            <h3 className="font-semibold text-lg mb-4" style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
              Profile Information
            </h3>
            
            <div className="space-y-4">
              <div className="flex items-center gap-4">
                {user?.picture ? (
                  <img src={user.picture} alt={user.name} className="w-16 h-16 rounded-full" />
                ) : (
                  <div className="w-16 h-16 rounded-full flex items-center justify-center" style={{ backgroundColor: 'var(--surface)' }}>
                    <User size={32} style={{ color: 'var(--muted)' }} />
                  </div>
                )}
                <div>
                  <h4 className="font-semibold" style={{ color: 'var(--text)' }}>{user?.name}</h4>
                  <p className="text-sm" style={{ color: 'var(--muted)' }}>{user?.role}</p>
                </div>
              </div>

              <div className="flex items-center gap-3 text-sm" style={{ color: 'var(--muted)' }}>
                <Envelope size={18} />
                {user?.email}
              </div>
            </div>
          </div>

          {/* Business Details */}
          <div className="card p-6">
            <div className="flex items-center justify-between mb-4">
              <h3 className="font-semibold text-lg" style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
                Business Details
              </h3>
              {!editing && (
                <button
                  data-testid="edit-profile-button"
                  onClick={() => setEditing(true)}
                  className="text-sm font-medium"
                  style={{ color: 'var(--primary)' }}
                >
                  Edit
                </button>
              )}
            </div>

            <div>
              <label style={{ color: 'var(--muted)' }}>Company Name</label>
              {editing ? (
                <div className="space-y-3">
                  <input
                    data-testid="company-name-input"
                    type="text"
                    value={companyName}
                    onChange={(e) => setCompanyName(e.target.value)}
                    placeholder="Enter your company name"
                  />
                  <div className="flex gap-3">
                    <button
                      data-testid="save-profile-button"
                      onClick={handleUpdateProfile}
                      className="px-4 py-2 rounded-sm font-medium text-white"
                      style={{ backgroundColor: 'var(--primary)' }}
                    >
                      Save
                    </button>
                    <button
                      onClick={() => {
                        setEditing(false);
                        setCompanyName(user?.company_name || '');
                      }}
                      className="px-4 py-2 rounded-sm font-medium border"
                      style={{ borderColor: 'var(--border)', color: 'var(--text)' }}
                    >
                      Cancel
                    </button>
                  </div>
                </div>
              ) : (
                <div className="flex items-center gap-3 mt-2 p-3 rounded-sm" style={{ backgroundColor: 'var(--surface)' }}>
                  <Building size={20} style={{ color: 'var(--muted)' }} />
                  <span style={{ color: 'var(--text)' }}>
                    {user?.company_name || 'Not set'}
                  </span>
                </div>
              )}
            </div>
          </div>

          {/* Activity Summary */}
          <div className="card p-6">
            <h3 className="font-semibold text-lg mb-4" style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
              Activity Summary
            </h3>
            <div className="text-sm" style={{ color: 'var(--muted)' }}>
              Member since {new Date(user?.created_at).toLocaleDateString()}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

export default Account;