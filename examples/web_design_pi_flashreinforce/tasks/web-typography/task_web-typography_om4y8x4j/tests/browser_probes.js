// Geometry is measured on the actual live DOM, including nested text nodes.
(el) => {
  const cs = getComputedStyle(el);
  const props = ['font-family','font-size','font-weight','font-style','font-stretch',
    'font-optical-sizing','font-variation-settings','font-kerning',
    'font-variant-numeric','font-variant-ligatures','font-variant-caps',
    'font-feature-settings','letter-spacing','word-spacing','text-transform'];
  const styleFor = node => { const c=getComputedStyle(node); return Object.fromEntries(props.map(p=>[p,c.getPropertyValue(p)])); };
  const numericStyles = new Map();
  let textStyle;
  const digits = [];
  const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) {
    const text = walk.currentNode;
    if (!textStyle && /[A-Za-z]/.test(text.data)) textStyle=styleFor(text.parentElement);
    for(let i=0;i<text.length;i++) if(/[0-9]/.test(text.data[i])) {
      const digitStyle=styleFor(text.parentElement);
      numericStyles.set(JSON.stringify(digitStyle),digitStyle);
      const range = document.createRange(); range.setStart(text,i); range.setEnd(text,i+1);
      digits.push({digit:text.data[i],width:range.getBoundingClientRect().width});
    }
  }
  const box=el.getBoundingClientRect();
  const styles=[...numericStyles.values()];
  return {style:styles[0]||styleFor(el),numericStyles:styles,textStyle:textStyle||styleFor(el),digits,visible:box.width>0 && box.height>0 && cs.visibility==='visible' && Number(cs.opacity)>0};
}
