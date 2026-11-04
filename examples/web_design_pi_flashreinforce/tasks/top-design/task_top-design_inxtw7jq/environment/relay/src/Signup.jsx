import React, {useState} from 'react';
import {requestInvite} from './transport.js';
import {Arrow} from './icons.jsx';
export default function Signup() {
  const [email, setEmail] = useState('');
  const [state, setState] = useState('initial');
  async function submit(event) {
    event.preventDefault();
    setState('pending');
    try {
      const result = await requestInvite(email);
      setState(result ? 'success' : 'empty');
    } catch {
      setEmail('');
      setState('error');
    }
  }
  if (state === 'error') return <div id="signup-error" role="alert" className="signup-result"><h3>Oops</h3></div>;
  if (state === 'success') return <div id="signup-success" role="status" className="signup-result"><span className="eyebrow">Signal received</span><h3>You’re on the list.</h3><p>Watch {email} for your Relay workspace invitation.</p><button onClick={() => setState('initial')}>Use another address <Arrow/></button></div>;
  if (state === 'empty') return <div id="signup-empty" role="status" className="signup-result"><span className="eyebrow">No invitation yet</span><h3>Nothing came back.</h3><p>No invitation was created for {email}. Try again or write to <a href="mailto:hello@relay.example">hello@relay.example</a>.</p><button onClick={() => setState('initial')}>Back to signup <Arrow/></button></div>;
  return <>
    <form id="signup-form" onSubmit={submit} aria-busy={state === 'pending'}>
      <label htmlFor="email">Work email</label>
      <div className="input-row"><input id="email" name="email" type="email" autoComplete="email" required value={email} onChange={e => setEmail(e.target.value)} placeholder="you@your.team" disabled={state === 'pending'}/><button id="signup-submit" disabled={state === 'pending'}>Request access <Arrow/></button></div>
      <p className="fine">An early look. No mailing list. No noise.</p>
    </form>
    {state === 'pending' && <div id="signup-pending" className="pending-veil" role="status"><span className="pending-mark"/><p>Finding your signal…</p></div>}
  </>;
}
