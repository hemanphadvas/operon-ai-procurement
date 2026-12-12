import React, { useState } from 'react';

// Copies a value; falls back to a prompt when the clipboard API is blocked (http, iframes).
const CopyButton = ({ value, label = 'Copy', testId }) => {
  const [done, setDone] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
    } catch (e) {
      window.prompt('Copy this value', value);
    }
    setDone(true);
    setTimeout(() => setDone(false), 1500);
  };
  return (
    <button type="button" onClick={copy} data-testid={testId} aria-label={`${label} ${value}`}
      className="ml-2 px-2 py-0.5 text-xs border rounded"
      style={{ borderColor: 'var(--border)', color: 'var(--text)', background: done ? '#DCFCE7' : 'transparent' }}>
      {done ? 'Copied' : label}
    </button>
  );
};

export default CopyButton;
