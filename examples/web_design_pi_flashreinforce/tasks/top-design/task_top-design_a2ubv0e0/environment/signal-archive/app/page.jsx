import {Button} from "@/components/ui/button";
import {Card,CardContent} from "@/components/ui/card";
import {ListeningRoom} from "@/components/listening-room";
export default function Exhibition() {
  return <main>
    <nav className="site-nav" aria-label="Main"><a href="#" aria-label="Signal Archive home"><img src="/artwork/wordmark.svg" width="180" height="42" alt="Signal Archive"/></a><div><a href="#transcript">Read</a><a href="#listening">Listen</a></div></nav>
    <section id="exhibition" className="hero" aria-labelledby="exhibition-title">
      <div className="hero-copy"><p className="eyebrow">Signal Archive / Exhibition 08</p><h1 id="exhibition-title">After the<br/>last ferry.</h1>
      <p className="hero-summary">Voices, machines and small silences from the working waterfront. Field recordings by Mara Vale, 1978–1986.</p>
      <a className="hero-cta" href="#listening">Enter the listening room ↗</a><p className="hero-date">3 November — 20 December 2026 · Online exhibition</p></div>
      <figure className="poster"><img src="/artwork/after-the-last-ferry.svg" width="560" height="720" alt="Printed exhibition poster: After the last ferry, with circular marks like tape reels"/><figcaption>From the exhibition print series, no. 08</figcaption></figure>
    </section>
    <section id="transcript" className="transcript" aria-labelledby="transcript-title">
      <div className="section-top"><span className="section-number">01 / Field notes</span><span className="section-note">Transcript · SA-078</span></div>
      <div className="transcript-grid"><div><h2 id="transcript-title">What the shore remembers.</h2><p className="transcript-lead">Mara Vale carried a portable recorder along the same stretch of waterfront for eight years. These tapes hold the things a photograph leaves out.</p><a className="text-link" href="#listening">Hear the original recording ↗</a></div>
      <Card className="transcript-card"><CardContent><p className="transcript-label">North quay, 17 October 1978</p><blockquote>“The rope makes a little complaint against the bollard. Then nothing. Then the engine starts, further away than you thought. You can hear the space where the boat was.”</blockquote><p className="transcript-attribution">Mara Vale, field notebook</p><p className="transcript-time">00:41 — 01:06 · Transcribed by J. Orr</p></CardContent></Card></div>
    </section>
    <ListeningRoom/>
    <footer className="site-footer"><p>Signal Archive</p><p>An independent home for recordings of ordinary places.</p><a href="#exhibition">Back to exhibition ↑</a></footer>
  </main>
}
