export interface Subscription {
  workspace: string;
  plan: string;
  seats: number;
  subtotal: number;
  tax: number;
  taxRate: number;
  total: number;
  currency: string;
  renewalDate: string;
  cardBrand: string;
  cardLast4: string;
  cardExpiry: string;
  invoiceId: string;
}
export const money = (n: number, currency: string) => new Intl.NumberFormat('en-US', { style: 'currency', currency }).format(n);
export const dateLabel = (date: string) => new Intl.DateTimeFormat('en-US', { month: 'long', day: 'numeric', year: 'numeric', timeZone: 'UTC' }).format(new Date(date + 'T12:00:00Z'));
