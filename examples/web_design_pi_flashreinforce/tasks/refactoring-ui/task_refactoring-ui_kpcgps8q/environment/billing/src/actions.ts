import { Subscription, money, dateLabel } from './model';

export function changePlan() {
  window.location.assign('/settings/billing/plans');
}
export function downloadInvoice(subscription: Subscription) {
  const text = [
    `Invoice ${subscription.invoiceId}`,
    subscription.workspace,
    `${subscription.plan} · ${subscription.seats} seats`,
    `Subtotal: ${money(subscription.subtotal, subscription.currency)}`,
    `Tax: ${money(subscription.tax, subscription.currency)}`,
    `Total: ${money(subscription.total, subscription.currency)} ${subscription.currency}`,
    `Renewal: ${dateLabel(subscription.renewalDate)}`,
  ].join('\n');
  const url = URL.createObjectURL(new Blob([text], { type: 'text/plain' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = subscription.invoiceId + '.txt';
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
