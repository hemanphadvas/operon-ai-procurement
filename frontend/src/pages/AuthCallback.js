import React, { useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';

// Relative on purpose: /api is served by the same origin (CRA proxy in dev, Vercel rewrite in production).
const BACKEND_URL = '';

const AuthCallback = () => {
  const navigate = useNavigate();
  const hasProcessed = useRef(false);

  useEffect(() => {
    // Prevent double execution in StrictMode
    if (hasProcessed.current) return;
    hasProcessed.current = true;

    const processSession = async () => {
      const hash = window.location.hash;
      const sessionIdMatch = hash.match(/session_id=([^&]+)/);

      if (!sessionIdMatch) {
        navigate('/');
        return;
      }

      const sessionId = sessionIdMatch[1];

      try {
        const response = await fetch(`${BACKEND_URL}/api/auth/session`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          credentials: 'include',
          body: JSON.stringify({ session_id: sessionId })
        });

        if (!response.ok) {
          throw new Error('Session creation failed');
        }

        const data = await response.json();
        
        // Navigate based on role
        if (data.user.role === 'buyer') {
          navigate('/buyer', { state: { user: data.user }, replace: true });
        } else if (data.user.role === 'supplier') {
          navigate('/supplier', { state: { user: data.user }, replace: true });
        } else if (data.user.role === 'admin') {
          navigate('/admin', { state: { user: data.user }, replace: true });
        } else {
          navigate('/role-selection', { state: { user: data.user }, replace: true });
        }
      } catch (error) {
        console.error('Auth error:', error);
        navigate('/');
      }
    };

    processSession();
  }, [navigate]);

  return (
    <div className="min-h-screen flex items-center justify-center bg-white">
      <div className="text-center">
        <div className="inline-block animate-spin rounded-full h-12 w-12 border-4 border-[#002FA7] border-t-transparent mb-4"></div>
        <p className="text-[#52525B]">Authenticating...</p>
      </div>
    </div>
  );
};

export default AuthCallback;