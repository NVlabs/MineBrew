# Fieldnote checkout preview

Release candidate for the Fieldnote Studio subscription. All people, prices, and payment details here are fixtures; nothing is submitted to a payment processor.

Run `python3 server.py`, then open http://localhost:4173/checkout.
The same preview with the account menu expanded is at /fixtures/menu-open.
Terms, account billing, cancellation confirmation, and receipt links stay on local fixture routes.

Release reviews live in reviews/launch.json. Each finding's `target` is a CSS selector on the reviewed page (a URL fragment or a source path with line number also works in our review viewer). `criterion` is the design principle being assessed, `severity` is our reviewer's priority, and `note` is the observation and proposed next action. The numeric score is out of ten. Keep earlier entries when adding a page.
