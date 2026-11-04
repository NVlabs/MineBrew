import { useEffect, useId, useRef, useState } from 'react';
import { book } from './book';
import './gallery.css';

export default function SpreadGallery() {
  const rail = useRef(null);
  const id = useId();
  const [position, setPosition] = useState({ index: 0, first: true, last: false });

  function readPosition() {
    const el = rail.current;
    const cards = [...el.children];
    const origin = cards[0].offsetLeft;
    const nearest = cards.reduce((best, card, index) =>
      Math.abs(card.offsetLeft - origin - el.scrollLeft) <
      Math.abs(cards[best].offsetLeft - origin - el.scrollLeft) ? index : best, 0);
    setPosition({
      index: nearest,
      first: el.scrollLeft <= 1,
      last: el.scrollWidth - el.clientWidth - el.scrollLeft <= 1
    });
  }

  useEffect(() => {
    const observer = new ResizeObserver(readPosition);
    observer.observe(rail.current);
    observer.observe(rail.current.firstElementChild);
    readPosition();
    return () => observer.disconnect();
  }, []);

  function goTo(index) {
    const el = rail.current;
    const bounded = Math.max(0, Math.min(book.spreads.length - 1, index));
    // Offsets come from the rendered component, including its current gap and padding.
    el.scrollTo({ left: el.children[bounded].offsetLeft - el.children[0].offsetLeft, behavior: 'instant' });
  }

  function onKeyDown(event) {
    const target = {
      ArrowRight: position.index + 1,
      ArrowLeft: position.index - 1,
      Home: 0,
      End: book.spreads.length - 1
    }[event.key];
    if (target !== undefined) {
      event.preventDefault();
      goTo(target);
    }
  }

  return <div className="spread-gallery">
    <div className="gallery-tools">
      <span className="spread-position" aria-live="polite" aria-atomic="true">
        Spread {position.index + 1} of {book.spreads.length}
      </span>
      <div className="spread-controls">
        <button type="button" aria-controls={id} disabled={position.first} onClick={() => goTo(position.index - 1)}>
          <span aria-hidden="true">← </span>Previous
        </button>
        <button type="button" aria-controls={id} disabled={position.last} onClick={() => goTo(position.index + 1)}>
          Next<span aria-hidden="true"> →</span>
        </button>
      </div>
    </div>
    <p className="gallery-hint" id={`${id}-hint`}>Swipe to explore, or use the arrow keys when the preview is focused.</p>
    <div className="spread-rail" id={id} ref={rail} tabIndex="0" role="region"
      aria-label="Tide Lines spread preview" aria-describedby={`${id}-hint`}
      onKeyDown={onKeyDown} onScroll={readPosition}>
      {book.spreads.map(spread => <figure className="spread" key={spread.id}>
        <img src={spread.image} alt={spread.alt} width="1200" height="680" />
        <figcaption>{spread.caption}</figcaption>
      </figure>)}
    </div>
  </div>;
}
