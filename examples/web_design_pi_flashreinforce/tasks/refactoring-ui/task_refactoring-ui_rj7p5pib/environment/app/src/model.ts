export type Company = {
  companyName: string;
  billingEmail: string;
  phone: string;
  street: string;
  city: string;
  state: string;
  zip: string;
};
export type Errors = Partial<Record<keyof Company, string>>;
