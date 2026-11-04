import React from 'react';
import { createRoot } from 'react-dom/client';
import SpreadGallery from './SpreadGallery';
import { book } from './book';
import './site.css';

function Header() {
  return <header className="site-header"><a className="wordmark" href="/">Mara Vale</a><nav aria-label="Main"><a href="/books/tide-lines">Books</a><a href="/journal/field-notes">Journal</a><a href="/contact">Contact</a></nav></header>;
}
function Inquiry() {
  return <footer className="inquiry"><p>For a copy, a stockist list, or a conversation.</p><a href="/contact?book=tide-lines">Inquire about Tide Lines <span aria-hidden="true">↗</span></a><small>Independent photography · North coast</small></footer>;
}
function Preview() {
  return <section className="preview" aria-labelledby="preview-title"><div className="section-label"><h2 id="preview-title">Inside the book</h2><span>Selected spreads</span></div><SpreadGallery /></section>;
}
function Project() {
  return <><main className="project"><div className="book-heading"><p className="eyebrow">Photobooks / 2025</p><h1>{book.title}</h1><div className="book-intro"><p>{book.description}</p><p className="edition">{book.edition}</p></div></div><Preview /><section className="afterword"><h2>Returning, again</h2><p>These photographs began as a daily walk. Over twelve months, familiar places became strange and then familiar again. The book keeps that rhythm: an image, a pause, another visit.</p></section></main><Inquiry /></>;
}
function Journal() {
  return <><main className="journal"><p className="eyebrow">Field notes / 14 October 2025</p><h1>Walking the same mile</h1><div className="journal-columns"><article><p className="lead">I used to look for somewhere new. This year I stayed.</p><p>The path begins at the boatyard, follows the sea wall and ends where the reeds meet the flats. On the first walk I carried two cameras. By February I carried one.</p><p>The most useful thing I learned was to wait. A clear afternoon could turn silver in minutes; the tide would leave a boat facing in a new direction. Nothing needed arranging.</p><p>Many of these pictures found a place in Tide Lines. Others are still on my desk, waiting for the next visit.</p></article><aside><p className="eyebrow">Related book</p><h2>Tide Lines</h2><p>{book.description}</p><Preview /><a className="book-link" href="/books/tide-lines">About the book ↗</a></aside></div></main><Inquiry /></>;
}
function Contact() { return <main className="contact"><p className="eyebrow">Contact</p><h1>Let’s talk.</h1><p>For books, prints and commissions, write to <a href="mailto:studio@maravale.example">studio@maravale.example</a>.</p><a href="/books/tide-lines">Back to Tide Lines</a></main>; }
const path = window.location.pathname;
createRoot(document.getElementById('root')).render(<><Header />{path === '/contact' ? <Contact /> : path.startsWith('/journal') ? <Journal /> : <Project />}</>);
