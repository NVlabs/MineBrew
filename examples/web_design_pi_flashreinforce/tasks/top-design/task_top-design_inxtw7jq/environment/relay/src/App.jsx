import React, {useEffect} from 'react';
import Lenis from 'lenis';
import Signup from './Signup.jsx';
import Pointer from './Pointer.jsx';
import {Arrow, Signal} from './icons.jsx';
const projects = [
  {id:'latency', title:'The long way round.', tag:'01 / Trace the detour', file:'path.svg', text:'Pinpoint the service that turned milliseconds into minutes.'},
  {id:'context', title:'Context, connected.', tag:'02 / Keep the thread', file:'mesh.svg', text:'Move from a single span to the whole system without losing your place.'}
];
export default function App() {
  useEffect(() => {
    const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
    const lenis = reduced ? null : new Lenis({anchors:true, duration:1.1});
    let raf;
    function tick(time) { lenis?.raf(time); raf = requestAnimationFrame(tick); }
    if (lenis) raf = requestAnimationFrame(tick);
    const observer = new IntersectionObserver(entries => entries.forEach(e => {
      if (e.isIntersecting) { e.target.classList.add('is-visible'); observer.unobserve(e.target); }
    }), {threshold:0.08});
    document.querySelectorAll('[data-reveal]').forEach(el => observer.observe(el));
    return () => { observer.disconnect(); cancelAnimationFrame(raf); lenis?.destroy(); };
  }, []);
  return <>
    <Pointer/>
    <header><a className="brand" href="#top" aria-label="Relay home"><Signal/>relay</a><nav id="main-nav" aria-label="Main"><a href="#work">The product</a><a href="#join">Get early access <Arrow/></a></nav><span className="version">PRIVATE BETA / 2026</span></header>
    <main id="top">
      <section className="hero" aria-labelledby="hero-title">
        <div className="hero-kicker eyebrow">Tracing for the way systems actually work.</div>
        <h1 id="hero-title"><span className="hero-line"><span>Follow</span></span><span className="hero-line"><span>the signal<span className="dot">.</span></span></span></h1>
        <div className="hero-bottom"><p id="hero-body">Your system has a story. Relay connects the traces, so your team can find the part that matters.</p><a className="text-link" href="#work">See what’s beneath <Arrow/></a><span className="coordinate">RLY / 40.7128° N<br/>OBSERVABILITY, RECONSIDERED.</span></div>
        <div id="hero-media" className="hero-media"><img src="/art/signal.svg" width="1280" height="400" alt="A coral trace threading through a field of connected services"/></div>
      </section>
      <section id="work" className="work"><div className="section-label eyebrow">01 — Follow it further</div><h2 data-reveal>Less searching.<br/>More knowing.</h2><div className="projects">{projects.map(p => <article key={p.id} className="project-shell" data-reveal><a id={'card-'+p.id} className="project-card" href={'#note-'+p.id}><div className="project-media"><img className="project-art" src={'/art/'+p.file} width="900" height="600" loading="lazy" alt=""/></div><div className="project-meta"><span className="eyebrow">{p.tag}</span><Arrow/></div><h3>{p.title}</h3></a><p>{p.text}</p></article>)}</div></section>
      <section id="notes" className="notes"><span className="eyebrow">02 — Built for the investigation</span><div><article id="note-latency" data-reveal><h3>Find the detour.</h3><p>Compare the critical path across services. The gap between what you expected and what happened is where Relay begins.</p></article><article id="note-context" data-reveal><h3>Keep the thread.</h3><p>Bring logs, spans, and deployment context into one view. Follow a question all the way through.</p></article></div></section>
      <section id="join" className="join"><div><span className="eyebrow">03 — Your next investigation starts here</span><h2 data-reveal>Clarity is<br/>closer.</h2></div><div className="signup-slot"><Signup/></div></section>
    </main><footer><a className="brand" href="#top"><Signal/>relay</a><p>Follow the signal. Find your way.</p><a href="mailto:hello@relay.example">Talk to the team <Arrow/></a><span>© Relay 2026</span></footer>
  </>;
}
