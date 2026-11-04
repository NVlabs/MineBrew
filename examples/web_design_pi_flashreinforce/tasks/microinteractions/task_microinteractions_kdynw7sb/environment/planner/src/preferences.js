export async function loadPreferences(){const r=await fetch('/api/preferences');if(!r.ok)throw new Error('Load failed');return r.json();}
export async function savePreferences(quietHours,revision){const r=await fetch('/api/preferences',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({quietHours,revision})});if(!r.ok)throw new Error('Save failed');return r.json();}
