import React from 'react';
import { createRoot } from 'react-dom/client';
import CompanyDetails from './CompanyDetails';
import './form.css';

createRoot(document.getElementById('root')!).render(<React.StrictMode><header className="brand">Fieldnote</header><main><h1>Company details</h1><p className="intro">Manage the contact and billing address for your business.</p><CompanyDetails /></main></React.StrictMode>);
