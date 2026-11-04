import type { Company, Errors } from './model';
import { states } from './states';
export function validate(company: Company): Errors {
  const errors: Errors = {};
  if (company.companyName.trim().length < 2) errors.companyName = 'Enter your company name.';
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(company.billingEmail.trim())) {
    errors.billingEmail = 'Enter a complete billing email address, such as accounts@example.com. We send invoices and payment reminders here, so use an inbox that someone at your company checks regularly. Spaces and missing domain names cannot be used.';
  }
  const digits = company.phone.replace(/\D/g, '');
  if (digits.length !== 10 && !(digits.length === 11 && digits[0] === '1')) errors.phone = 'Enter a US phone number, including the area code.';
  if (company.street.trim().length < 4) errors.street = 'Enter the street address used for billing.';
  if (company.city.trim().length < 2) errors.city = 'Enter your city.';
  if (!states.some(s => s.code === company.state)) errors.state = 'Choose a state.';
  if (!/^\d{5}(-\d{4})?$/.test(company.zip.trim())) errors.zip = 'Enter a five-digit ZIP code or ZIP+4, such as 97205 or 97205-1234.';
  return errors;
}
