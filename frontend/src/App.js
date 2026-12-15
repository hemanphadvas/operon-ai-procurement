import React, { useState, useEffect } from 'react';
import { BrowserRouter, Routes, Route } from 'react-router-dom';
import Login from './pages/Login';
import SupplierDashboard from './pages/SupplierDashboard';
import AdminDashboard from './pages/AdminDashboard';
import BuyerDashboard from './pages/BuyerDashboard';
import RoleSelection from './pages/RoleSelection';
import CreateContract from './pages/CreateContract';
import ContractsPage from './pages/ContractsPage';
import BidsView from './pages/BidsView';
import Settings from './pages/Settings';
import Account from './pages/Account';
import ChainView from './pages/ChainView';
import InviteBid from './pages/InviteBid';
import '@/App.css';

function AppRouter() {
  return (
    <Routes>
      <Route path='/' element={<Login />} />
      <Route path='/role-selection' element={<RoleSelection />} />
      <Route path='/buyer' element={<BuyerDashboard />} />
      <Route path='/supplier' element={<SupplierDashboard />} />
      <Route path='/admin' element={<AdminDashboard />} />
      <Route path='/contracts' element={<ContractsPage />} />
      <Route path='/bids/:contractId' element={<BidsView />} />
      <Route path='/create-contract' element={<CreateContract />} />
      <Route path='/settings' element={<Settings />} />
      <Route path='/account' element={<Account />} />
      <Route path='/chain/:contractId' element={<ChainView />} />
      <Route path='/invite/:token' element={<InviteBid />} />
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