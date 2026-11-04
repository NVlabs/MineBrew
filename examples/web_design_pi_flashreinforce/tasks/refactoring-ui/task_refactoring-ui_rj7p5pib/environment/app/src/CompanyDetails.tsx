import { useState } from 'react';
import type { Company, Errors } from './model';
import { states } from './states';
import { loadCompany, saveCompany } from './store';
import { validate } from './validation';

const fields: { key: keyof Company; text: string; placeholder: string }[] = [
  { key: 'companyName', text: 'Company name', placeholder: 'Company name' },
  { key: 'billingEmail', text: 'Billing email', placeholder: 'e.g., accounts@example.com' },
  { key: 'phone', text: 'Phone', placeholder: '(555) 555-0123' },
  { key: 'street', text: 'Street address', placeholder: 'Street address' },
  { key: 'city', text: 'City', placeholder: 'City' },
  { key: 'state', text: 'State', placeholder: '' },
  { key: 'zip', text: 'ZIP code', placeholder: 'ZIP code' },
];
export default function CompanyDetails() {
  const [initial, setInitial] = useState(loadCompany);
  const [company, setCompany] = useState<Company>(initial);
  const [errors, setErrors] = useState<Errors>({});
  const [status, setStatus] = useState('');
  function change(key: keyof Company, value: string) {
    setCompany(current => ({ ...current, [key]: value }));
    setStatus('');
  }
  function submit(event: React.FormEvent) {
    event.preventDefault();
    const next = validate(company);
    setErrors(next);
    if (Object.keys(next).length) { setStatus('Please check your details.'); return; }
    saveCompany(company);
    setInitial(company);
    setStatus('Company details saved.');
  }
  function cancel() { setCompany(initial); setErrors({}); setStatus('Changes discarded.'); }
  return <form noValidate onSubmit={submit}>
    <div className="fields">{fields.map(field => <div className="field" key={field.key}>
      {field.key === 'companyName' || field.key === 'state' ? <div className="caption">{field.text}</div> : null}
      {field.key === 'state'
        ? <select name={field.key} value={company.state} onChange={e => change(field.key, e.target.value)}><option value="">Select state</option>{states.map(s => <option key={s.code} value={s.code}>{s.name}</option>)}</select>
        : <input name={field.key} value={company[field.key]} placeholder={field.placeholder} onChange={e => change(field.key, e.target.value)} />}
      {errors[field.key] && <p className="error">{errors[field.key]}</p>}
    </div>)}</div>
    <div className="actions"><button type="button" onClick={cancel}>Cancel</button><button type="submit">Save details</button></div>
    <p className="status" role="status">{status}</p>
  </form>;
}
