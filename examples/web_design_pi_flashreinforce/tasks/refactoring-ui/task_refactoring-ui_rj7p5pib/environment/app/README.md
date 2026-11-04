# Fieldnote company settings

A local prototype for onboarding US small businesses. This page edits the company contact and billing details; all fields are required. There is no sign-in or server.

Run `npm run dev` and open http://localhost:5173. `npm run build` creates the production app.

`src/CompanyDetails.tsx` is the form, and `src/form.css` contains its styles. `src/validation.ts` holds the validation used on Save. `src/store.ts` writes to browser localStorage under `fieldnote.company`. Cancel restores the last saved values. Refreshing the page loads them again.

The synthetic starting record is in `src/examples.json`. Use `/?example=invalid` for the sample with data-entry mistakes, or `/` for saved details (or the ordinary sample in a fresh browser). No real customer data is included.
