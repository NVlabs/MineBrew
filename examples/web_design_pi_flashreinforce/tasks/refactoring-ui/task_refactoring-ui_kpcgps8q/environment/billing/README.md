# Tallywork account settings

Local React billing frontend. Account data in `public/subscription.json` is synthetic.

Run `npm run dev` and open `/settings/billing`. The customer white-label preview lives at `/preview/neutral/billing`; both views use `BillingSummary.tsx`. The development server handles route fallback.

`npm run build` produces the production bundle. Change plan and cancellation open local account routes. Download invoice creates a text receipt from the loaded account.
