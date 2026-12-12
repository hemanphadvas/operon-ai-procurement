import React from 'react';

const money = (c) => (c == null ? 'n/a' : `$${(c / 100).toLocaleString('en-US', { minimumFractionDigits: 2 })}`);

// Plan, remaining credits and the next invoice estimate. Credits and the estimate come from Stripe
// through /api/billing/summary; if Stripe returned an error, that error is shown as is.
const PlanCard = ({ user, summary, state, onSubscribe, busy, message, onRetry }) => {
  const active = user?.subscription_status === 'active';
  const preview = summary?.invoice_preview;
  const Label = ({ children }) => <div className="text-xs uppercase tracking-wider" style={{ color: 'var(--muted)' }}>{children}</div>;
  const Note = ({ children, err }) => <div className="text-xs mt-0.5" style={{ color: err ? '#B91C1C' : 'var(--muted)' }}>{children}</div>;
  return (
    <section className="card p-5" data-testid="billing-card" aria-label="Plan and credits">
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-5">
        <div>
          <Label>Plan</Label>
          <div className="text-xl font-bold" style={{ color: 'var(--text)' }} data-testid="plan-name">
            {active ? 'Buyer Pro, $99/month' : 'Free'}
          </div>
          <Note>{active ? 'Stripe test-mode subscription' : 'Subscribe to post requests with credits'}</Note>
        </div>
        <div>
          <Label>Credits remaining</Label>
          {state === 'loading' && !summary ? <div className="text-sm" style={{ color: 'var(--muted)' }}>Loading from Stripe...</div> : (
            <>
              <div className="text-xl font-bold mono" style={{ color: 'var(--text)' }} data-testid="credits-balance">
                {summary?.credits ? summary.credits.available_credits : 'n/a'}
              </div>
              {summary?.credits
                ? <Note>{money(summary.credits.available_cents)} from Stripe</Note>
                : <Note err={!!summary?.credits_error}>{summary?.credits_error ? `Stripe: ${summary.credits_error}` : (active ? 'Stripe returned no balance' : 'Subscribe to get credits')}</Note>}
            </>
          )}
        </div>
        <div>
          <Label>Next invoice (estimate)</Label>
          {state === 'loading' && !summary ? <div className="text-sm" style={{ color: 'var(--muted)' }}>Loading from Stripe...</div> : (
            <>
              <div className="text-xl font-bold mono" style={{ color: 'var(--text)' }} data-testid="next-invoice">
                {preview ? money(preview.amount_due_cents) : 'n/a'}
              </div>
              {preview
                ? <Note>{preview.period_end ? `Stripe preview, period ends ${new Date(preview.period_end * 1000).toLocaleDateString()}` : 'Stripe preview'}</Note>
                : <Note err={!!summary?.invoice_preview_error}>{summary?.invoice_preview_error ? `Stripe: ${summary.invoice_preview_error}` : (active ? 'Stripe returned no preview' : 'Subscribe to see an estimate')}</Note>}
            </>
          )}
        </div>
      </div>
      {(state === 'error' || message || !active) && (
        <div className="flex flex-wrap items-center gap-3 mt-4 pt-4 border-t" style={{ borderColor: 'var(--border)' }}>
          {state === 'error' && <span className="text-sm" role="alert" style={{ color: '#B91C1C' }}>Could not load billing from the server. <button className="underline" onClick={onRetry}>Retry</button></span>}
          {message && <span className="text-sm" role="status" style={{ color: 'var(--muted)' }}>{message}</span>}
          {!active && (
            <button onClick={onSubscribe} disabled={busy} data-testid="subscribe-button"
              className="px-4 py-2 rounded-xl text-sm font-medium text-white" style={{ backgroundColor: 'var(--primary)', opacity: busy ? 0.6 : 1 }}>
              {busy ? 'Opening Stripe...' : 'Subscribe: $99/month (test mode)'}
            </button>
          )}
        </div>
      )}
    </section>
  );
};

export default PlanCard;
