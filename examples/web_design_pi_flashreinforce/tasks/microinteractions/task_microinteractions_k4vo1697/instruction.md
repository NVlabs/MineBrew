Fix the archive uploader in `/app`. It says it's done and then keeps working, and the percentage moves while the network is idle. Make it something people can trust while they carry on using the app.

Keep this small app and its other pages working. Leave `transport.js`, `catalog.json`, and `recordings.json` intact; they're shared ingest fixtures. You can replay the captures locally without uploading a real archive.
