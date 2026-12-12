import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Cube } from '@phosphor-icons/react';

// Relative on purpose: /api is served by the same origin (CRA proxy in dev, Vercel rewrite in production).
const BACKEND_URL = '';

const Login = () => {
  const navigate = useNavigate();
  const [form, setForm] = useState({ name: '', email: '', role: 'buyer' });
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      const res = await fetch(`${BACKEND_URL}/api/auth/demo-login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify(form)
      });
      const data = await res.json();
      if (!res.ok) {
        setError(typeof data.detail === 'string' ? data.detail : 'Check the name and email');
        return;
      }
      const dest = { buyer: '/buyer', supplier: '/supplier', admin: '/admin' }[data.user.role] || '/buyer';
      navigate(dest, { state: { user: data.user }, replace: true });
    } catch (err) {
      setError('Could not reach the server');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center p-8" style={{ backgroundColor: 'var(--background)' }}>
      <div className="w-full max-w-md">
        <div className="mb-8 text-center">
          <div className="flex items-center justify-center gap-3 mb-6">
            <Cube size={48} weight="bold" style={{ color: 'var(--primary)' }} />
            <h1 className="text-4xl font-bold" style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--primary)' }}>Operon</h1>
          </div>
          <h2 className="text-2xl font-semibold mb-2" style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
            B2B Procurement Matching
          </h2>
          <p style={{ color: 'var(--muted)' }}>Post a request, match suppliers within your reach, compare bids.</p>
        </div>

        <form onSubmit={handleSubmit} className="card p-6 space-y-4" data-testid="demo-login-form">
          <div>
            <label style={{ color: 'var(--muted)' }}>Name</label>
            <input data-testid="login-name-input" required value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })} />
          </div>
          <div>
            <label style={{ color: 'var(--muted)' }}>Email</label>
            <input data-testid="login-email-input" type="email" required value={form.email}
              onChange={(e) => setForm({ ...form, email: e.target.value })} />
          </div>
          <div>
            <label style={{ color: 'var(--muted)' }}>Role</label>
            <select data-testid="login-role-select" value={form.role}
              onChange={(e) => setForm({ ...form, role: e.target.value })}>
              <option value="buyer">Buyer</option>
              <option value="supplier">Supplier</option>
              <option value="admin">Admin</option>
            </select>
          </div>
          {error && <p className="text-sm" style={{ color: '#DC2626' }} data-testid="login-error">{error}</p>}
          <button
            data-testid="demo-login-button"
            type="submit"
            disabled={busy}
            className="w-full py-3 px-6 font-medium rounded-sm text-white"
            style={{ backgroundColor: 'var(--primary)', opacity: busy ? 0.6 : 1 }}
          >
            {busy ? 'Signing in...' : 'Continue'}
          </button>
          <p className="text-xs" style={{ color: 'var(--muted)' }}>
            Demo sign-in: no password. Anyone can sign in as any email. Not for production use.
          </p>
        </form>
      </div>
    </div>
  );
};

export default Login;
