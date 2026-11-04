import Lenis from 'lenis';
import { gsap } from 'gsap';
import { ScrollTrigger } from 'gsap/ScrollTrigger';
import 'lenis/dist/lenis.css';

gsap.registerPlugin(ScrollTrigger);
const lenis = new Lenis({ duration: 1.1, smoothWheel: true });
lenis.on('scroll', () => {});
gsap.ticker.add(time => lenis.raf(time));
requestAnimationFrame(function frame(time) {
  lenis.raf(time / 1000);
  requestAnimationFrame(frame);
});

const chapters = [...document.querySelectorAll('.chapter')];
let completed = 0;
let playing = false;
function playChapter() {
  if (playing || completed >= chapters.length) return;
  playing = true;
  const scene = chapters[completed].querySelector('.scene');
  gsap.to(scene, { filter: 'saturate(1.15)', duration: 8, onComplete() {
    completed += 1;
    playing = false;
  }});
}
function checkpoint() {
  return completed === 3 ? Infinity : chapters[completed].offsetTop - innerHeight * .6;
}
window.addEventListener('wheel', event => {
  if (completed < 3 && event.deltaY > 0) {
    event.preventDefault();
    playChapter();
    window.scrollTo(0, Math.min(window.scrollY, checkpoint()));
  }
}, { passive: false });
window.addEventListener('touchmove', event => {
  if (completed < 3) { event.preventDefault(); playChapter(); }
}, { passive: false });
window.addEventListener('scroll', () => {
  if (window.scrollY > checkpoint()) {
    window.scrollTo(0, checkpoint());
    playChapter();
  }
});
for (const chapter of chapters) {
  ScrollTrigger.create({ trigger: chapter, start: 'top 10%', end: 'bottom bottom', pin: chapter.querySelector('.scene'), pinSpacing: false });
  gsap.to(chapter.querySelector('.chapter-copy'), { y: -100, ease: 'none', scrollTrigger: { trigger: chapter, start: 'top bottom', end: 'bottom top', scrub: true } });
  gsap.to(chapter.querySelector('.chapter-next'), { y: -65, ease: 'none', scrollTrigger: { trigger: chapter, start: 'top bottom', end: 'bottom top', scrub: true } });
  gsap.to(chapter.querySelector('.water'), { yPercent: -16, ease: 'none', scrollTrigger: { trigger: chapter, start: 'top bottom', end: 'bottom top', scrub: true } });
}
gsap.to('.masthead nav', { y: -70, ease: 'none', scrollTrigger: { start: 0, end: 'max', scrub: true } });
gsap.to('.visit', { y: -100, ease: 'none', scrollTrigger: { start: 0, end: 'max', scrub: true } });

if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
  document.querySelectorAll('[data-reveal]').forEach(el => {
    gsap.to(el, { opacity: 1, duration: .7, ease: 'expo.out', scrollTrigger: { trigger: el, start: 'top 40%', toggleActions: 'play none none none' } });
  });
}
