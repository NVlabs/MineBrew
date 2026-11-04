async function loadGrants() {
  const params = new URLSearchParams(location.search);
  const q = (params.get('q') || '').trim().toLowerCase();
  const collection = params.get('collection') || '';
  document.getElementById('search-q').value = params.get('q') || '';
  const count = document.getElementById('result-count');
  try {
    const response = await fetch('/catalog.json');
    if (!response.ok) throw new Error('catalog unavailable');
    const grants = await response.json();
    const matches = grants.filter(g => (!collection || g.collection === collection) && (!q || [g.title, g.topic, g.eligibility, g.funder, g.summary].join(' ').toLowerCase().includes(q)));
    const target = document.getElementById('results');
    for (const g of matches) {
      const card = document.createElement('article'); card.id = g.id;
      const heading = document.createElement('h2');
      if (g.detail) { const link = document.createElement('a'); link.href = g.detail; link.textContent = g.title; heading.append(link); } else { heading.textContent = g.title; }
      card.append(heading);
      for (const text of [g.summary, 'Funder: ' + g.funder, 'Up to $' + g.amount_usd.toLocaleString('en-US'), 'Eligible: ' + g.eligibility, 'Deadline: ' + g.deadline, 'Funder contact: ' + g.contact]) {
        const p = document.createElement('p'); p.textContent = text; card.append(p);
      }
      target.append(card);
    }
    count.textContent = matches.length ? `${matches.length} grant listings` : 'No matching grants. Try a different search or clear the search.';
  } catch (error) { count.textContent = 'Listings could not load. Refresh the page to try again.'; }
}
loadGrants();
