const NS = 'http://www.w3.org/2000/svg';
export function svgNode(tag, attributes = {}, text) {
  const node = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  return node;
}
// Local adapter: items have {label, value}; dimensions are SVG user units.
export function chart({type, items, colors, width = 960, height = 360, horizontal = false,
  domain = [0, Math.max(...items.map(d => d.value))], thickness = 32, gap = 8,
  inset = 48, labelSpace = 200, directLabels = false}) {
  const svg = svgNode('svg', {viewBox: `0 0 ${width} ${height}`, width: '100%', height});
  if (type === 'pie') {
    const total = items.reduce((n, d) => n + d.value, 0);
    let angle = -Math.PI / 2;
    items.forEach((item, i) => {
      const end = angle + item.value / total * 2 * Math.PI;
      const x = a => 230 + Math.cos(a) * 170;
      const y = a => 180 + Math.sin(a) * 170;
      svg.append(svgNode('path', {d: `M230,180 L${x(angle)},${y(angle)} A170,170 0 ${end - angle > Math.PI ? 1 : 0},1 ${x(end)},${y(end)} Z`, fill: colors[i % colors.length]}));
      angle = end;
    });
  } else if (type === 'bar') {
    const span = horizontal ? width - labelSpace - inset * 2 : height - inset * 2;
    const scale = v => (v - domain[0]) / (domain[1] - domain[0]) * span;
    const start = horizontal ? labelSpace : height - inset;
    items.forEach((item, i) => {
      const offset = inset + i * (thickness + gap);
      svg.append(svgNode('rect', horizontal ? {
        x: start, y: offset, width: scale(item.value), height: thickness, fill: colors[i % colors.length]
      } : {
        x: offset, y: start - scale(item.value), width: thickness, height: scale(item.value), fill: colors[i % colors.length]
      }));
      svg.append(svgNode('text', horizontal ? {
        x: start - 12, y: offset + thickness / 2, 'text-anchor': 'end', 'dominant-baseline': 'middle'
      } : {x: offset + thickness / 2, y: start + 24, 'text-anchor': 'middle'}, item.label));
      if (directLabels) svg.append(svgNode('text', horizontal ? {
        x: start + scale(item.value) + 8, y: offset + thickness / 2, 'dominant-baseline': 'middle'
      } : {x: offset + thickness / 2, y: start - scale(item.value) - 8, 'text-anchor': 'middle'}, item.value.toLocaleString('en-US')));
    });
    svg.append(svgNode('text', horizontal ? {x: start, y: height - 12} : {x: 8, y: start}, domain[0]));
  }
  return svg;
}
