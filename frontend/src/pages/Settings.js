import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowLeft, Sun, Moon, Bell, BellSlash } from '@phosphor-icons/react';

// Relative on purpose: /api is served by the same origin (CRA proxy in dev, Vercel rewrite in production).
const BACKEND_URL = '';

const Settings = () => {
  const navigate = useNavigate();
  const [theme, setTheme] = useState('light');
  const [notificationMode, setNotificationMode] = useState('real-time');
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    loadSettings();
  }, []);

  const loadSettings = async () => {
    try {
      const [themeRes, notifRes] = await Promise.all([
        fetch(`${BACKEND_URL}/api/theme/preferences`, { credentials: 'include' }),
        fetch(`${BACKEND_URL}/api/notifications/preferences`, { credentials: 'include' })
      ]);

      if (themeRes.ok) {
        const themeData = await themeRes.json();
        setTheme(themeData.theme);
        document.body.className = themeData.theme;
      }

      if (notifRes.ok) {
        const notifData = await notifRes.json();
        setNotificationMode(notifData.mode);
      }

      setLoading(false);
    } catch (error) {
      console.error('Failed to load settings:', error);
      setLoading(false);
    }
  };

  const toggleTheme = async () => {
    const newTheme = theme === 'light' ? 'dark' : 'light';
    
    try {
      const response = await fetch(`${BACKEND_URL}/api/theme/preferences`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ theme: newTheme })
      });

      if (response.ok) {
        setTheme(newTheme);
        document.body.className = newTheme;
      }
    } catch (error) {
      console.error('Failed to update theme:', error);
    }
  };

  const toggleNotifications = async () => {
    const newMode = notificationMode === 'real-time' ? 'batch' : 'real-time';
    
    try {
      const response = await fetch(`${BACKEND_URL}/api/notifications/preferences`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ mode: newMode })
      });

      if (response.ok) {
        setNotificationMode(newMode);
      }
    } catch (error) {
      console.error('Failed to update notifications:', error);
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
          Settings
        </h1>
        <p className="mb-8" style={{ color: 'var(--muted)' }}>
          Customize your Operon experience
        </p>

        <div className="space-y-6">
          {/* Theme Setting */}
          <div className="card p-6">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="font-semibold text-lg mb-1" style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
                  Theme
                </h3>
                <p className="text-sm" style={{ color: 'var(--muted)' }}>
                  Choose between light and dark mode
                </p>
              </div>
              <button
                data-testid="theme-toggle-button"
                onClick={toggleTheme}
                className="flex items-center gap-3 px-6 py-3 rounded-sm font-medium border"
                style={{ borderColor: 'var(--border)', color: 'var(--text)' }}
              >
                {theme === 'light' ? (
                  <>
                    <Sun size={20} weight="fill" />
                    Light Mode
                  </>
                ) : (
                  <>
                    <Moon size={20} weight="fill" />
                    Dark Mode
                  </>
                )}
              </button>
            </div>
          </div>

          {/* Notification Setting */}
          <div className="card p-6">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="font-semibold text-lg mb-1" style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
                  Notifications
                </h3>
                <p className="text-sm" style={{ color: 'var(--muted)' }}>
                  Control how you receive contract and bid notifications
                </p>
              </div>
              <button
                data-testid="notification-toggle-button"
                onClick={toggleNotifications}
                className="flex items-center gap-3 px-6 py-3 rounded-sm font-medium border"
                style={{ borderColor: 'var(--border)', color: 'var(--text)' }}
              >
                {notificationMode === 'real-time' ? (
                  <>
                    <Bell size={20} weight="fill" />
                    Real-time
                  </>
                ) : (
                  <>
                    <BellSlash size={20} weight="fill" />
                    Batch Summary
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

export default Settings;