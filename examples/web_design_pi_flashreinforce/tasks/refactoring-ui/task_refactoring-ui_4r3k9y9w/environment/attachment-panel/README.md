# Case attachment panel

Run `npm start`, then open http://localhost:4173. Dependencies are installed in the development image; the panel itself uses browser modules.

The scenario selector exercises the local attachment service. All files stay in this browser session. `fixtures/intake-note.txt` is a sample intake note. PDF and text attachments up to 8 MiB are accepted.

The shared service exports `validate(file, {signal, scenario})` and `upload(file, {signal, scenario, onProgress})`. Progress callbacks report transferred bytes and total bytes. The upload promise resolves when the service has committed the attachment; it can reject after transferring all the bytes. Aborting the signal rejects either operation. Service events also appear as `attachment-service` browser events for the development console.
