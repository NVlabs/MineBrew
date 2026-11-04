import { Color, Vector3 } from 'three';
const warm = new Color('#ce6c35');
const pale = new Color('#e9c984');
export function illuminate(room) {
  const sweep = room.querySelector('.light-sweep');
  const source = new Vector3(0, 0, 1);
  function frame(time) {
    const phase = (Math.sin(time / 1800) + 1) / 2;
    const point = new Vector3(phase, 0, 1);
    sweep.style.backgroundColor = warm.clone().lerp(pale, point.distanceTo(source)).getStyle();
    sweep.style.top = `${phase * 48}%`;
    sweep.style.height = `${18 + phase * 32}%`;
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
}
