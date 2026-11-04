import { useRef, useState } from 'react';
import type { Company, Errors } from './model';
import { states } from './states';
import { loadCompany, saveCompany } from './store';
import { validate } from './validation';

const labels: Record<keyof Company, string> = {
  companyName: 'Company name', billingEmail: 'Billing email', phone: 'Phone',
  street: 'Street address', city: 'City', state: 'State', zip: 'ZIP code',
};
const hints: Partial<Record<keyof Company, string>> = {
  billingEmail: 'e.g., accounts@example.com', phone: '(555) 555-0123', zip: 'e.g., 97205',
};
const autocomplete: Record<keyof Company, string> = {
  companyName: 'organization', billingEmail: 'email', phone: 'tel', street: 'street-address',
  city: 'address-level2', state: 'address-level1', zip: 'postal-code',
};
export default function CompanyDetails() {
  const [initial, setInitial] = useState(loadCompany);
  const [company, setCompany] = useState<Company>(initial);
  const [errors, setErrors] = useState<Errors>({});
  const [attempted, setAttempted] = useState(false);
  const [status, setStatus] = useState('');
  const form = useRef<HTMLFormElement>(null);
  function change(key: keyof Company, value: string) {
    const next = { ...company, [key]: value };
    setCompany(next);
    if (attempted) setErrors(validate(next));
    setStatus('');
  }
  function submit(event: React.FormEvent) {
    event.preventDefault();
    const next = validate(company);
    setErrors(next);
    setAttempted(true);
    const first = Object.keys(next)[0] as keyof Company | undefined;
    if (first) {
      setStatus('Please check the highlighted details.');
      requestAnimationFrame(() => form.current?.querySelector<HTMLElement>(`[name="${first}"]`)?.focus());
      return;
    }
    saveCompany(company);
    setInitial(company);
    setStatus('Company details saved.');
  }
  function cancel() {
    setCompany(initial); setErrors({}); setAttempted(false); setStatus('Changes discarded.');
  }
  function field(key: keyof Company) {
    const id = `company-${key}`;
    const props = {
      id, name: key, value: company[key], required: true, autoComplete: autocomplete[key],
      'aria-invalid': errors[key] ? true as const : undefined,
      'aria-describedby': errors[key] ? `${id}-error` : undefined,
      onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => change(key, e.target.value),
    };
    return <div className={`field field-${key}`}>
      <label htmlFor={id}>{labels[key]}</label>
      {key === 'state'
        ? <select {...props}><option value="">Select state</option>{states.map(s => <option key={s.code} value={s.code}>{s.name}</option>)}</select>
        : <input {...props} type={key === 'billingEmail' ? 'email' : key === 'phone' ? 'tel' : 'text'} inputMode={key === 'zip' ? 'numeric' : undefined} placeholder={hints[key]} />}
      {errors[key] && <p className="error" id={`${id}-error`}>{errors[key]}</p>}
    </div>;
  }
  return <form ref={form} noValidate onSubmit={submit}>
    <p className="required-note">All fields are required.</p>
    <div className="field-group">{field('companyName')}{field('billingEmail')}{field('phone')}</div>
    <fieldset className="address-group"><legend>Billing address</legend>
      {field('street')}
      <div className="locality">{field('city')}{field('state')}</div>
      {field('zip')}
    </fieldset>
    <div className="actions"><button type="button" className="secondary" onClick={cancel}>Cancel</button><button type="submit" className="primary">Save details</button></div>
    <p className="status" role="status">{status}</p>
  </form>;
}
