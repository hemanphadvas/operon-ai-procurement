import React, { useState, useEffect } from 'react';
import { BrowserRouter, Routes, Route, useLocation } from 'react-router-dom';
import Login from './pages/Login';
import AuthCallback from './pages/AuthCallback';
import SimpleFlow from './pages/SimpleFlow';
import RoleSelection from './pages/RoleSelection';
import Settings from './pages/Settings';
import '@/App.css';

function AppRouter() {
  const location = useLocation();
  
  // CRITICAL: Detect session_id synchronously during render
  if (location.hash?.includes('session_id=')) {
    return <AuthCallback />;
  }
  
  return (
    <Routes>
      <Route path='/' element={<Login />} />
      <Route path='/role-selection' element={<RoleSelection />} />
      <Route path='/buyer' element={<SimpleFlow />} />
      <Route path='/dashboard' element={<SimpleFlow />} />
      <Route path='/settings' element={<Settings />} />
    </Routes>
  );
}

function App() {
  const [theme, setTheme] = useState('light');

  useEffect(() => {
    // Apply theme to body
    document.body.className = theme;
  }, [theme]);

  return (
    <div className="App">
      <BrowserRouter>
        <AppRouter />
      </BrowserRouter>
    </div>
  );
}

export default App;