import { useEffect, useRef } from 'react';
import { book } from './book';
import './gallery.css';

export default function SpreadGallery() {
  const rail = useRef(null);
  useEffect(() => {
    const el = rail.current;
    const wheel = event => {
      event.preventDefault();
      el.scrollLeft += event.deltaY;
    };
    el.addEventListener('wheel', wheel, { passive: false });
    return () => el.removeEventListener('wheel', wheel);
  }, []);
  return <div className="spread-gallery">
    <div className="spread-rail" ref={rail}>
      {book.spreads.map(spread => <figure className="spread" key={spread.id}>
        <img src={spread.image} alt={spread.alt} width="1200" height="680" />
        <figcaption>{spread.caption}</figcaption>
      </figure>)}
    </div>
  </div>;
}
