import React, {useEffect, useRef} from 'react';
export default function Pointer() {
  const ref = useRef();
  useEffect(() => {
    const move = e => { ref.current.style.transform = `translate3d(${e.clientX}px,${e.clientY}px,0)`; };
    window.addEventListener('pointermove', move);
    return () => window.removeEventListener('pointermove', move);
  }, []);
  return <div id="pointer" ref={ref} aria-hidden="true"><span/></div>;
}
