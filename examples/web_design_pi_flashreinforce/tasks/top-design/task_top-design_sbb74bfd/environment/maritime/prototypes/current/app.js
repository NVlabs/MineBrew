import Lenis from '../../vendor/lenis.mjs';
const reduced = matchMedia('(prefers-reduced-motion: reduce)');
let smooth;
function configureScroll() {
  smooth?.destroy();
  smooth = null;
  if (!reduced.matches) smooth = new Lenis({ smoothWheel:true, syncTouch:false, anchors:true, duration:.75, easing:t=>1-Math.pow(1-t,4) });
}
configureScroll();
reduced.addEventListener('change', configureScroll);
function tick(time) { smooth?.raf(time); requestAnimationFrame(tick); }
requestAnimationFrame(tick);
const observer = new IntersectionObserver(entries => {
  for (const entry of entries) if (entry.isIntersecting) {
    if (!reduced.matches) entry.target.classList.add('media-arrive');
    observer.unobserve(entry.target);
  }
}, { threshold:.12 });
document.querySelectorAll('.object figure').forEach(figure => observer.observe(figure));
// Copy stays in document flow while each scan arrives.
