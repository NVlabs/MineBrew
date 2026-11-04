import React, { useEffect, useState } from 'react';
import { Subscription, dateLabel } from './model';
import { BillingSummary } from './BillingSummary';

export function App() {
  const [subscription, setSubscription] = useState<Subscription | null>(null);
  const path = window.location.pathname;
  const neutral = path.startsWith('/preview/neutral');
  useEffect(() => {
    fetch('/subscription.json').then(r => r.json()).then(setSubscription);
  }, []);
  return <div className={neutral ? 'app neutral' : 'app'}>
    <header className="site-header"><a href="/settings/billing" className="wordmark">Tallywork</a><span>Workspace settings</span></header>
    <main>
      <nav className="settings-nav" aria-label="Settings"><a href="/settings/profile">Profile</a><a href="/settings/members">Members</a><a href="/settings/billing" aria-current="page">Billing</a></nav>
      <h1>Billing</h1>
      {neutral && <p className="preview-note">Customer white-label preview</p>}
      {!subscription ? <p>Loading account…</p> : path.endsWith('/plans') ? <section className="route-panel"><h2>Change your plan</h2><p>Current plan: {subscription.plan} · {subscription.seats} seats</p><p>Plan changes take effect on your next renewal.</p><a href="/settings/billing">Back to billing</a></section> : path.endsWith('/cancel') ? <section className="route-panel"><h2>Cancel your subscription</h2><p>Your access continues until {dateLabel(subscription.renewalDate)}.</p><p>Review cancellation with your workspace owner before confirming.</p><a href="/settings/billing">Keep subscription</a></section> : <><p className="page-intro">Manage the subscription for {subscription.workspace}.</p><BillingSummary subscription={subscription}/><p className="billing-contact">Questions about a past payment? <a href="mailto:billing@tallywork.example">Contact billing</a></p></>}
    </main>
  </div>;
}
