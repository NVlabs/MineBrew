import React from 'react';
import { Subscription, money, dateLabel } from './model';
import { changePlan, downloadInvoice } from './actions';
import './billing.css';

export function BillingSummary({ subscription: s }: { subscription: Subscription }) {
  return (
    <section className="billing-summary" aria-labelledby="summary-heading">
      <h2 id="summary-heading">Subscription summary</h2>
      <div className="charge-block">
        <div className="charge-label">Next charge</div>
        <div className="charge-amount">{money(s.total, s.currency)} <span>{s.currency}</span></div>
        <div className="renewal"><span className="meta-label">Renews on</span> <span className="meta-value">{dateLabel(s.renewalDate)}</span></div>
      </div>
      <div className="plan-block">
        <div className="detail"><span className="meta-label">Plan</span><span className="meta-value">{s.plan}</span></div>
        <div className="detail"><span className="meta-label">Seats</span><span className="meta-value">{s.seats} seats</span></div>
      </div>
      <div className="cost-block">
        <div className="detail"><span className="meta-label">Subtotal</span><span className="meta-value">{money(s.subtotal, s.currency)}</span></div>
        <div className="detail"><span className="meta-label">Tax ({s.taxRate}%)</span><span className="meta-value">{money(s.tax, s.currency)}</span></div>
        <p className="tax-note">Tax is based on your billing address. The next charge includes {money(s.tax, s.currency)} in tax. Seat changes before renewal will update this amount.</p>
      </div>
      <div className="payment-block">
        <div className="meta-label">Payment method</div>
        <div className="meta-value">{s.cardBrand} ending in {s.cardLast4}</div>
        <p className="payment-note">Expires {s.cardExpiry}. Your saved payment method will be charged automatically.</p>
      </div>
      <div className="summary-actions">
        <button className="change-plan" onClick={changePlan}>Change plan</button>
        <button className="invoice" onClick={() => downloadInvoice(s)}>Download invoice</button>
      </div>
      <div className="cancellation">
        <a href="/settings/billing/cancel">Cancel subscription</a>
        <p>You can cancel before renewal. Access continues until the end of your current billing period.</p>
      </div>
    </section>
  );
}
