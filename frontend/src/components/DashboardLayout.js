import React from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import { Cube, SquaresFour, FileText, Users, ChartLine, Gear, UserCircle, SignOut, Bell } from '@phosphor-icons/react';

const DashboardLayout = ({ children, user, onLogout }) => {
  const navigate = useNavigate();
  const location = useLocation();

  const navItems = [
    { icon: SquaresFour, label: 'Dashboard', path: '/buyer' },
    { icon: FileText, label: 'Contracts', path: '/contracts' },
    { icon: Gear, label: 'Settings', path: '/settings' },
    { icon: UserCircle, label: 'Account', path: '/account' }
  ];

  const isActive = (path) => location.pathname === path;

  return (
    <div className="flex flex-col md:flex-row min-h-screen md:h-screen" style={{ backgroundColor: 'var(--background)' }}>
      {/* Sidebar */}
      <div className="md:w-[220px] md:min-w-[220px] border-r flex flex-col" style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border)', borderRadius: '16px', margin: '8px' }}>
        {/* Logo */}
        <div className="p-3 md:p-6 border-b" style={{ borderColor: 'var(--border)' }}>
          <div className="flex items-center gap-3">
            <Cube size={32} weight="bold" style={{ color: 'var(--primary)' }} />
            <h1 className="text-2xl font-bold" style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>Operon</h1>
          </div>
        </div>

        {/* Navigation */}
        <nav className="flex-1 p-2 md:p-4 flex md:block gap-1 md:space-y-1 overflow-x-auto text-sm md:text-base" aria-label="Main">
          {navItems.map((item) => (
            <button
              key={item.path}
              data-testid={`nav-${item.label.toLowerCase()}`}
              onClick={() => navigate(item.path)}
              className={`md:w-full flex items-center gap-2 md:gap-3 px-3 md:px-4 py-2 md:py-3 whitespace-nowrap rounded-2xl transition-all ${
                isActive(item.path) ? 'font-medium' : ''
              }`}
              style={{
                backgroundColor: isActive(item.path) ? 'var(--primary)' : 'transparent',
                color: isActive(item.path) ? '#FFFFFF' : 'var(--text)'
              }}
            >
              <item.icon size={20} weight={isActive(item.path) ? 'fill' : 'regular'} />
              {item.label}
            </button>
          ))}
        </nav>

        {/* User Section */}
        <div className="p-2 md:p-4 border-t flex md:block items-center justify-between" style={{ borderColor: 'var(--border)' }}>
          <div className="flex items-center gap-3 px-2 md:px-4 py-1 md:py-3">
            {user?.picture ? (
              <img src={user.picture} alt={user.name} className="w-8 h-8 rounded-full" />
            ) : (
              <div className="w-8 h-8 rounded-full flex items-center justify-center" style={{ backgroundColor: 'var(--primary)' }}>
                <UserCircle size={20} weight="fill" color="#FFFFFF" />
              </div>
            )}
            <div className="flex-1 min-w-0">
              <div className="text-sm font-medium truncate" style={{ color: 'var(--text)' }}>{user?.name}</div>
              <div className="text-xs truncate" style={{ color: 'var(--muted)' }}>{user?.role}</div>
            </div>
          </div>
          <button
            data-testid="sidebar-logout-button"
            onClick={onLogout}
            className="md:w-full flex items-center gap-2 px-3 md:px-4 py-2 md:mt-2 rounded-sm text-sm"
            style={{ color: 'var(--muted)' }}
          >
            <SignOut size={16} />
            Logout
          </button>
        </div>
      </div>

      {/* Main Content */}
      <div className="flex-1 flex flex-col overflow-hidden">
        {/* Top Bar */}
        <div className="h-14 md:h-16 border-b flex items-center justify-between px-4 md:px-6" style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border)' }}>
          <div>
            <h2 className="text-xl font-semibold" style={{ fontFamily: 'Cabinet Grotesk, sans-serif', color: 'var(--text)' }}>
              {navItems.find(item => isActive(item.path))?.label || 'Dashboard'}
            </h2>
          </div>
          <div className="flex items-center gap-4">
            <button
              className="p-2 rounded-sm relative"
              style={{ color: 'var(--text)' }}
              data-testid="notifications-button"
            >
              <Bell size={20} />
              <span className="absolute top-1 right-1 w-2 h-2 rounded-full" style={{ backgroundColor: 'var(--primary)' }}></span>
            </button>
          </div>
        </div>

        {/* Page Content */}
        <div className="flex-1 overflow-auto" style={{ backgroundColor: 'var(--background)' }}>
          {children}
        </div>
      </div>
    </div>
  );
};

export default DashboardLayout;