const fs=require('node:fs');
const html=fs.readFileSync('index.html','utf8')
 .replace(/\s*<div class="entrance-curtain" aria-hidden="true"><\/div>/,'')
 .replace(/\s*<script src="opening.js" defer><\/script>/,'');
fs.writeFileSync('index.html',html);
const layout=fs.readFileSync('styles.css','utf8').split('/* Opening */')[0];
const entrance=`
/* The frame settles first; the words carry the opening, then the programme joins.
   Motion is an enhancement over the fully readable, interactive document. */
:root {
  --opening-settle: cubic-bezier(.16,1,.3,1);
  --opening-type: cubic-bezier(.25,1,.5,1);
}
@media (prefers-reduced-motion: no-preference) {
  .brand, .edition, .hero-rule, .dateline {
    animation: frame-enter 400ms var(--opening-settle) 80ms both;
  }
  .word { animation: title-enter 900ms var(--opening-type) both; }
  .title-line:first-child .word:first-child { animation-delay:200ms; }
  .title-line:first-child .word:last-child { animation-delay:300ms; }
  .title-line:last-child .word:first-child { animation-delay:400ms; }
  .title-line:last-child .word:last-child { animation-delay:500ms; }
  .hero-subtitle { animation: detail-enter 650ms var(--opening-settle) 560ms both; }
  nav a span { animation: navigation-enter 350ms var(--opening-settle) both; }
  nav a:nth-child(1) span { animation-delay:640ms; }
  nav a:nth-child(2) span { animation-delay:700ms; }
  nav a:nth-child(3) span { animation-delay:760ms; }
  nav a:nth-child(4) span { animation-delay:820ms; }
  .tickets { animation: ticket-enter 400ms var(--opening-settle) 900ms both; }
  .programme, .hero-note { animation: detail-enter 600ms var(--opening-settle) 940ms both; }
  .poster { animation: poster-enter 600ms var(--opening-settle) 940ms both; }
}
@keyframes frame-enter {
  from {opacity:0;transform:translateY(12px);}
  to {opacity:1;transform:translateY(0);}
}
@keyframes title-enter {
  from {opacity:0;transform:translateY(55px);}
  to {opacity:1;transform:translateY(0);}
}
@keyframes detail-enter {
  from {opacity:0;transform:translateY(22px);}
  to {opacity:1;transform:translateY(0);}
}
/* Labels remain legible and links remain live while their small settles play. */
@keyframes navigation-enter {
  from {opacity:.7;transform:translateY(-6px);}
  to {opacity:1;transform:translateY(0);}
}
@keyframes ticket-enter {
  from {opacity:.85;transform:translateY(6px);}
  to {opacity:1;transform:translateY(0);}
}
@keyframes poster-enter {
  from {transform:translateY(18px);}
  to {transform:translateY(0);}
}
`;
fs.writeFileSync('styles.css',layout+entrance);
fs.unlinkSync('opening.js');
