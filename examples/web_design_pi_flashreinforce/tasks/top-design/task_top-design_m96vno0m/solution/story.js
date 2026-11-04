const preference = window.matchMedia('(prefers-reduced-motion: reduce)');
let revision = 0;
let stop = () => {};

async function setMotion() {
  const current = ++revision;
  stop();
  stop = () => {};
  if (preference.matches) return;

  const disposers = [];
  const reset = () => {
    disposers.reverse().forEach(dispose => dispose());
    document.documentElement.classList.remove('river-motion');
  };
  try {
    const [{ default: Lenis }, { gsap }, { ScrollTrigger }] = await Promise.all([
      import('lenis'), import('gsap'), import('gsap/ScrollTrigger')
    ]);
    if (current !== revision) return;
    gsap.registerPlugin(ScrollTrigger);

    const lenis = new Lenis({
      duration: 0.9,
      easing: t => 1 - Math.pow(1 - t, 4),
      smoothWheel: true,
      syncTouch: false,
      anchors: true
    });
    disposers.push(() => lenis.destroy());
    const updateTriggers = () => ScrollTrigger.update();
    lenis.on('scroll', updateTriggers);
    const tick = seconds => lenis.raf(seconds * 1000);
    gsap.ticker.add(tick);
    gsap.ticker.lagSmoothing(0);
    disposers.push(() => gsap.ticker.remove(tick));

    document.documentElement.classList.add('river-motion');
    const context = gsap.context(() => {
      document.querySelectorAll('.chapter').forEach(section => {
        const scene = section.querySelector('.scene');
        gsap.fromTo(section.querySelector('.water'), { yPercent: 5 }, {
          yPercent: -7,
          ease: 'none',
          scrollTrigger: {
            trigger: section, start: 'top bottom', end: 'bottom top', scrub: true
          }
        });
        gsap.from(scene, {
          opacity: 0.6,
          duration: 0.65,
          ease: 'power4.out',
          scrollTrigger: { trigger: section, start: 'top 90%', once: true }
        });
      });
    });
    disposers.push(() => context.revert());
    stop = reset;
    ScrollTrigger.refresh();
    document.fonts.ready.then(() => {
      if (current === revision) ScrollTrigger.refresh();
    });
  } catch (error) {
    reset();
    console.warn('Showing the river story without optional motion.', error);
  }
}

preference.addEventListener('change', setMotion);
setMotion();
