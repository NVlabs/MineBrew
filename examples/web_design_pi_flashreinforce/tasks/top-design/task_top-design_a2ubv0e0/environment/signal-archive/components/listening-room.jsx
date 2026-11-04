"use client";
import {useRef, useState} from "react";
import {Button} from "./ui/button";
import {Card, CardHeader, CardTitle, CardDescription, CardContent} from "./ui/card";
import {Dialog, DialogTrigger, DialogContent, DialogTitle, DialogDescription} from "./ui/dialog";
const reels = [
  {id: "SA-078", title: "Rope against the bollard", place: "North quay · 1978", length: "04:32"},
  {id: "SA-112", title: "Night engine, empty deck", place: "Crossing no. 6 · 1982", length: "06:18"},
  {id: "SA-145", title: "The waiting room radio", place: "East terminal · 1986", length: "03:56"}
];
export function ListeningRoom() {
  const [active, setActive] = useState(0);
  const [playing, setPlaying] = useState(false);
  const audio = useRef(null);
  async function toggle() {
    if (playing) {audio.current.pause(); setPlaying(false)}
    else {try {await audio.current.play(); setPlaying(true)} catch {setPlaying(false)}}
  }
  function stop() {audio.current?.pause(); setPlaying(false)}
  return <section id="listening" className="listening dark" aria-labelledby="listening-title">
    <div className="section-top"><span className="section-number">02 / Listening room</span><span className="section-note">Headphones recommended</span></div>
    <h2 id="listening-title">Stay with the sound.</h2>
    <p className="section-intro">Three fragments from a shore that kept working after the passengers went home.</p>
    <div className="reel-grid">{reels.map((reel,index)=><Card className="reel" key={reel.id}>
      <CardHeader><span className="reel-id">{reel.id}</span><CardTitle>{reel.title}</CardTitle><CardDescription>{reel.place}</CardDescription></CardHeader>
      <CardContent><div className="reel-footer"><span className="duration">{reel.length} / mono tape</span><Dialog onOpenChange={open=>{if(open){setActive(index);stop()}else stop()}}>
        <DialogTrigger asChild><Button variant="outline" aria-label={`Listen to ${reel.title}`}>Listen ↗</Button></DialogTrigger>
        <DialogContent className="listening-dialog"><DialogTitle className="dialog-title">{reels[active].title}</DialogTitle>
          <DialogDescription className="dialog-description">{reels[active].place}. A short extract from the original reel.</DialogDescription>
          <p className="dialog-meta">{reels[active].id} · Digitised from quarter-inch tape</p>
          <div className="player"><audio ref={audio} src="/audio/quay-preview.wav" preload="none" loop/><Button onClick={toggle} aria-pressed={playing}>{playing ? "Pause preview" : "Play preview"}</Button><span role="status" className="player-status">{playing ? "Playing preview" : "Preview paused"}</span></div>
          <p className="dialog-footnote">Original duration {reels[active].length} · Recorded by Mara Vale</p>
        </DialogContent>
      </Dialog></div></CardContent>
    </Card>)}</div>
    <p className="listening-credit">Preserved with the permission of the recordist’s estate.</p>
  </section>
}
