import React from 'react';
import { Building } from '@phosphor-icons/react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL;

const Login = () => {
  const handleGoogleLogin = () => {
    // REMINDER: DO NOT HARDCODE THE URL, OR ADD ANY FALLBACKS OR REDIRECT URLS, THIS BREAKS THE AUTH
    const redirectUrl = window.location.origin + '/role-selection';
    window.location.href = `https://auth.emergentagent.com/?redirect=${encodeURIComponent(redirectUrl)}`;
  };

  return (
    <div className="min-h-screen grid md:grid-cols-2">
      {/* Left side - Login */}
      <div className="flex items-center justify-center p-8 bg-white">
        <div className="w-full max-w-md">
          <div className="mb-12">
            <div className="flex items-center gap-3 mb-6">
              <Building size={40} weight="bold" className="text-[#002FA7]" />
              <h1 className="text-3xl font-bold text-[#002FA7]" style={{ fontFamily: 'Cabinet Grotesk, sans-serif' }}>VendorLink</h1>
            </div>
            <h2 className="text-2xl font-semibold mb-2" style={{ fontFamily: 'Cabinet Grotesk, sans-serif' }}>AI-Powered B2B Procurement</h2>
            <p className="text-[#52525B]">Connect organizations with suppliers through intelligent matching</p>
          </div>

          <button
            data-testid="google-login-button"
            onClick={handleGoogleLogin}
            className="w-full bg-[#002FA7] text-white py-4 px-6 font-medium hover:bg-[#002585] rounded-sm flex items-center justify-center gap-3"
            style={{ fontFamily: 'Inter, sans-serif' }}
          >
            <svg width="20" height="20" viewBox="0 0 20 20" fill="none">
              <path d="M19.8 10.2273C19.8 9.51819 19.7364 8.83637 19.6182 8.18182H10V12.05H15.4818C15.2364 13.3 14.5273 14.3591 13.4727 15.0682V17.5773H16.7636C18.6091 15.8364 19.8 13.2727 19.8 10.2273Z" fill="#4285F4"/>
              <path d="M10 20C12.7 20 14.9636 19.1045 16.7636 17.5773L13.4727 15.0682C12.5636 15.6682 11.3818 16.0227 10 16.0227C7.39545 16.0227 5.19091 14.2636 4.40455 11.9H0.995453V14.4909C2.78636 18.0591 6.10909 20 10 20Z" fill="#34A853"/>
              <path d="M4.40455 11.9C4.19091 11.3 4.06818 10.6591 4.06818 10C4.06818 9.34091 4.19091 8.7 4.40455 8.1V5.50909H0.995453C0.322727 6.85909 0 8.38636 0 10C0 11.6136 0.322727 13.1409 0.995453 14.4909L4.40455 11.9Z" fill="#FBBC04"/>
              <path d="M10 3.97727C11.5091 3.97727 12.8545 4.48182 13.9182 5.47273L16.8455 2.54545C14.9591 0.790909 12.6955 0 10 0C6.10909 0 2.78636 1.94091 0.995453 5.50909L4.40455 8.1C5.19091 5.73636 7.39545 3.97727 10 3.97727Z" fill="#EA4335"/>
            </svg>
            Continue with Google
          </button>

          <div className="mt-12 p-6 bg-[#F8F9FA] border border-[#E4E4E7] rounded-sm">
            <p className="text-sm text-[#52525B] mb-3 font-medium">Platform Features:</p>
            <ul className="text-sm text-[#52525B] space-y-2">
              <li className="flex items-start gap-2">
                <span className="text-[#002FA7] mt-1">•</span>
                <span>AI-powered supplier matching based on location, category, and capacity</span>
              </li>
              <li className="flex items-start gap-2">
                <span className="text-[#002FA7] mt-1">•</span>
                <span>Intelligent bid recommendations using GPT-5.2</span>
              </li>
              <li className="flex items-start gap-2">
                <span className="text-[#002FA7] mt-1">•</span>
                <span>Automated email notifications for matches and bids</span>
              </li>
              <li className="flex items-start gap-2">
                <span className="text-[#002FA7] mt-1">•</span>
                <span>Admin panel for human-in-the-loop validation</span>
              </li>
            </ul>
          </div>
        </div>
      </div>

      {/* Right side - Image */}
      <div 
        className="hidden md:block bg-cover bg-center"
        style={{ backgroundImage: 'url(https://images.pexels.com/photos/950241/pexels-photo-950241.jpeg?auto=compress&cs=tinysrgb&dpr=2&h=650&w=940)' }}
      />
    </div>
  );
};

export default Login;