import examples from './examples.json';
import type { Company } from './model';
const storageKey = 'fieldnote.company';
export function loadCompany(): Company {
  const example = new URLSearchParams(window.location.search).get('example');
  if (example === 'invalid') return { ...examples.invalid };
  const saved = localStorage.getItem(storageKey);
  return saved ? JSON.parse(saved) : { ...examples.normal };
}
export function saveCompany(company: Company) {
  localStorage.setItem(storageKey, JSON.stringify(company));
}
