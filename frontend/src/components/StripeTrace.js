import React from 'react';
import CopyButton from './CopyButton';

const money = (c) => (c == null ? 'n/a' : `$${(c / 100).toLocaleString('en-US', { minimumFractionDigits: 2 })}`);

// One row per hop: request -> meter event -> invoice preview line -> credit applied.
// An ID is only shown when the API returned it. Where the API does not carry a Stripe object ID, the row says so
// instead of inventing one. The "meter event" identifier is the idempotency key Operon sends (deterministic,
// operon_request_<request id>); Stripe's meter event object has no separate ID.
const Row = ({ n, title, id, idNote, detail, error, testId }) => (
  <li className="py-3 border-t first:border-t-0" style={{ borderColor: 'var(--border)' }} data-testid={testId}>
    <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
      <span className="text-xs mono px-1.5 py-0.5 rounded" style={{ background: 'var(--surface)', color: 'var(--muted)' }}>{n}</span>
      <span className="font-medium" style={{ color: 'var(--text)' }}>{title}</span>
      {detail && <span className="text-sm" style={{ color: 'var(--muted)' }}>{detail}</span>}
    </div>
    <div className="mt-1 text-sm break-all" style={{ color: 'var(--text)' }}>
      {id ? <><span className="mono" data-testid={`${testId}-id`}>{id}</span><CopyButton value={id} testId={`${testId}-copy`} /></>
          : <span style={{ color: 'var(--muted)' }}>{idNote}</span>}
    </div>
    {error && <div className="mt-1 text-sm" role="alert" style={{ color: '#B91C1C' }}>Stripe error: {error}</div>}
  </li>
);

const StripeTrace = ({ contract, summary, state, subscribed }) => {
  if (!contract) {
    return (
      <section className="card p-5" data-testid="stripe-trace" aria-label="Stripe trace">
        <h3 className="text-base font-semibold mb-1" style={{ color: 'var(--text)' }}>Stripe trace</h3>
        <p className="text-sm" style={{ color: 'var(--muted)' }}>Post a request to see how it is metered and billed.</p>
      </section>
    );
  }
  const usage = summary?.usage;
  const preview = summary?.invoice_preview;
  const reqLine = preview?.lines?.find((l) => /request/i.test(l.description || ''));
  const credit = preview && preview.subtotal_cents != null && preview.total_cents != null ? preview.subtotal_cents - preview.total_cents : null;
  const loading = state === 'loading' && !summary;
  const sent = usage ? usage.requests_posted > 0 : null;
  return (
    <section className="card p-5" data-testid="stripe-trace" aria-label="Stripe trace">
      <h3 className="text-base font-semibold" style={{ color: 'var(--text)' }}>Stripe trace</h3>
      <p className="text-xs mb-2" style={{ color: 'var(--muted)' }}>Latest request: {contract.product}</p>
      {state === 'error' && <div className="text-sm mb-2" role="alert" style={{ color: '#B91C1C' }}>Could not load billing from the server.</div>}
      {!subscribed && <div className="text-sm mb-2" style={{ color: 'var(--muted)' }}>No active subscription, so nothing was metered for this request.</div>}
      {loading ? <div className="text-sm" style={{ color: 'var(--muted)' }}>Loading from Stripe...</div> : (
        <ol>
          <Row n="1" title="Request posted" testId="trace-request" id={contract.contract_id} detail={`${contract.type}, ${contract.quantity_or_hours} ${contract.type === 'service' ? 'hours' : 'units'}`} />
          <Row n="2" title="Meter event" testId="trace-meter"
            id={subscribed && sent ? `operon_request_${contract.contract_id}` : null}
            idNote={subscribed ? (usage ? 'No meter event recorded yet for the account' : 'Stripe returned no usage') : 'Not sent: no active subscription'}
            detail={usage ? `${usage.requests_posted} request event(s) sent in total (identifier shown is the one Operon sends; Stripe's meter event has no separate ID)` : null} />
          <Row n="3" title="Invoice preview line" testId="trace-preview"
            id={null} idNote={reqLine ? 'Stripe returned no line ID (preview lines use temporary IDs, not exposed by the API)' : (subscribed ? 'No request line in the preview yet (usage can take about a minute to appear)' : 'No subscription, no preview')}
            detail={reqLine ? `${reqLine.description}: ${money(reqLine.amount_cents)}` : null}
            error={summary?.invoice_preview_error} />
          <Row n="4" title="Credit applied" testId="trace-credit"
            id={null} idNote={credit != null ? 'Stripe returned no credit grant ID through the API' : (subscribed ? 'Stripe returned no preview, so no credit figure' : 'No subscription, no credits')}
            detail={credit != null ? `${money(credit)} credit applied on the preview; ${summary?.credits ? `${summary.credits.available_credits} credits remain` : 'remaining credits unavailable'}` : null}
            error={summary?.credits_error} />
        </ol>
      )}
    </section>
  );
};

export default StripeTrace;
