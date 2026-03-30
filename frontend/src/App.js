import React, { useState, useEffect } from 'react';
import { BrowserRouter, Routes, Route, useLocation } from 'react-router-dom';
import Login from './pages/Login';
import AuthCallback from './pages/AuthCallback';
import BuyerDashboard from './pages/BuyerDashboard';
import SupplierDashboard from './pages/SupplierDashboard';
import AdminDashboard from './pages/AdminDashboard';
import RoleSelection from './pages/RoleSelection';
import CreateContract from './pages/CreateContract';
import ContractsPage from './pages/ContractsPage';
import VendorsPage from './pages/VendorsPage';
import BidsView from './pages/BidsView';
import Settings from './pages/Settings';
import Account from './pages/Account';
import '@/App.css';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL;

function AppRouter() {
  const location = useLocation();
  
  // CRITICAL: Detect session_id synchronously during render
  if (location.hash?.includes('session_id=')) {
    return <AuthCallback />;
  }
  
  return (
    <Routes>
      <Route path="/" element={<Login />} />
      <Route path="/role-selection" element={<RoleSelection />} />
      <Route path="/buyer" element={<BuyerDashboard />} />
      <Route path="/contracts" element={<ContractsPage />} />
      <Route path="/vendors" element={<VendorsPage />} />
      <Route path="/bids/:contractId" element={<BidsView />} />
      <Route path="/analytics" element={<BuyerDashboard />} />
      <Route path="/supplier" element={<SupplierDashboard />} />
      <Route path="/admin" element={<AdminDashboard />} />
      <Route path="/create-contract" element={<CreateContract />} />
      <Route path="/settings" element={<Settings />} />
      <Route path="/account" element={<Account />} />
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