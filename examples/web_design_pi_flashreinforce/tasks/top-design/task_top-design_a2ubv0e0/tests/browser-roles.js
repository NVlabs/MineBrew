// Browser measurements, not a prescribed palette or implementation.
module.exports = function installRoles() {
  const canvas=document.createElement('canvas');canvas.width=canvas.height=1;
  const ctx=canvas.getContext('2d',{willReadFrequently:true});
  function rgb(value) {
    ctx.clearRect(0,0,1,1);ctx.fillStyle='rgba(0,0,0,0)';
    ctx.fillStyle=value || 'transparent';ctx.fillRect(0,0,1,1);
    return [...ctx.getImageData(0,0,1,1).data].map(x=>x/255);
  }
  const over=(a,b)=>[...a.slice(0,3).map((x,i)=>x*a[3]+b[i]*(1-a[3])),1];
  function surface(el) {
    if(!el) return [1,1,1,1];
    return over(rgb(getComputedStyle(el).backgroundColor),surface(el.parentElement));
  }
  function opacity(el) {return el?Number(getComputedStyle(el).opacity)*opacity(el.parentElement):1}
  function lum(c) {return c.slice(0,3).map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4).reduce((s,x,i)=>s+x*[.2126,.7152,.0722][i],0)}
  const contrast=(a,b)=>(Math.max(lum(a),lum(b))+.05)/(Math.min(lum(a),lum(b))+.05);
  const different=(a,b)=>a.slice(0,3).some((v,i)=>Math.abs(v-b[i])>1/255);
  const pure=c=>c.slice(0,3).every(x=>x===0)||c.slice(0,3).every(x=>x===1);
  // Loosely classify the artwork's three families. These are broad color-family
  // recognition tolerances, NOT hex targets, prescribed hue bands or area quotas.
  // Red/orange accents and warm/near-neutral tonal derivatives are all accepted.
  function family(c) {
    const [r,g,b]=c;
    if(pure(c)) return 'pure';
    if(r+.025<g || g+.035<b) return 'other';
    if(r-g>Math.max(.12,2*(g-b)) && r>b*1.5) return 'signal';
    return 'neutral';
  }
  function sample(el) {
    const s=getComputedStyle(el), bg=surface(el),raw=rgb(s.color);
    raw[3]*=opacity(el);
    return {fg:over(raw,bg),bg,border:over(rgb(s.borderTopColor),bg),borderWidth:parseFloat(s.borderTopWidth),image:s.backgroundImage};
  }
  function gradientOK(el) {
    const bg=getComputedStyle(el).backgroundImage;
    const colors=bg.match(/(?:rgba?|hsla?|oklch|oklab|color)\([^)]*\)|#[a-f\d]{3,8}/ig)||[];
    return colors.every(c=>['neutral','signal'].includes(family(rgb(c))));
  }
  function hierarchy(primary,secondary,tertiary,container) {
    const a=sample(primary),b=sample(secondary),c=sample(tertiary);
    let borderContainer=container;
    while(borderContainer.parentElement && borderContainer.tagName!=='SECTION' && sample(borderContainer).borderWidth===0)borderContainer=borderContainer.parentElement;
    const d=sample(borderContainer);
    const ca=contrast(a.fg,a.bg),cb=contrast(b.fg,b.bg),cc=contrast(c.fg,c.bg);
    // Pillar 4: "text-primary, text-secondary (60% opacity), text-tertiary
    // (40%), surface, border (10%) for consistent depth". We accept equivalent
    // colors, alpha, nested opacity, and context-adjusted legibility. Only their
    // ordered rendered hierarchy is required, not exact opacity or token names.
    // Borderless surfaces are valid. Where a border is painted, keep it subordinate.
    return {ok:ca>cb && cb>cc && cc>1 && (!d.borderWidth || !different(d.border,d.bg) ||
      contrast(d.border,d.bg)<cb), contrasts:[ca,cb,cc,contrast(d.border,d.bg)]};
  }
  function selection(el) {
    const s=getComputedStyle(el,'::selection'),base=sample(el),bg=rgb(s.backgroundColor),fg=rgb(s.color);
    // Pillar 7: "Branded ::selection color that works on all backgrounds".
    return bg[3]>0 && different(over(bg,base.bg),base.bg) &&
      contrast(over(fg,over(bg,base.bg)),over(bg,base.bg))>1 &&
      ['signal','neutral'].includes(family(over(bg,base.bg))) &&
      ['signal','neutral'].includes(family(over(fg,over(bg,base.bg))));
  }
  function focus(el,before) {
    const s=getComputedStyle(el), bg=surface(el.parentElement), c=rgb(s.outlineColor);
    // Pillar 7: "Focus states are visible AND beautiful -- on-brand indicators
    // that keyboard users can clearly see". Support outline and ring/shadow.
    const outline=s.outlineStyle!=='none' && parseFloat(s.outlineWidth)>0 && contrast(over(c,bg),bg)>1 && ['neutral','signal'].includes(family(c));
    const shadow=s.boxShadow!=='none' && s.boxShadow!==before;
    return outline || shadow;
  }
  window.roles={rgb,over,surface,lum,contrast,different,pure,family,sample,gradientOK,hierarchy,selection,focus};
};
