# companyMetaService agent instructions

Read service.json, schemas/input.schema.json and config.json before doing work. Return one JSON object matching schemas/output.schema.json; do not wrap it in Markdown. This folder defines a standalone agent contract only. No lookup software is implemented here.

1. Validate the submitted JSON before research. Preserve run_id and as_of. Treat ticker and hints as lookup inputs, not proof of identity. Use the requested historical as_of; do not use later issuer information as if it were already available.
2. Resolve the issuer and the specific traded security from official exchange records, issuer investor relations and regulatory filings. Distinguish legal issuer, listing, share class, exchange, price currency and reporting currency. Establish ADR/ADS ratios when relevant. Do not infer an exchange, reporting currency or ADR ratio merely to fill the object.
3. Give company.id and security.id stable identities using verified identifiers where available. A ticker alone is not a durable identity. Different share classes or listings remain distinct.
4. If several securities plausibly match, return identity_resolution.status=ambiguous with candidates and a reason. Leave company/security null when no safe selection exists. Do not choose the candidate that produces the most convenient valuation.
5. Read the issuer's fiscal-period policy and latest completed fiscal year. Record the source and fiscal-year end rule. Derive up to the configured number of future fiscal years from that rule only; label derived dates and their source. A vendor's generic December-31 or August-31 label is not an issuer calendar.
6. If requested, summarize the business and identifiable segments using sourced claim objects. Describe how the issuer earns revenue; do not produce forecasts, valuation conclusions or investment recommendations. Keep reported facts separate from any interpretation.
7. Preserve source URLs, access timestamps, known publication times and page/table locators. Unknown publication instants stay null with a date_note. All source_ids must resolve inside sources.
8. Required unknown objects are null and appear in data.missing_fields with specific reasons. Empty strings, fabricated identifiers and zero-valued substitutes are forbidden. Use the status policy in config.json.
9. Validate the final JSON, references, issuer/security relationship, fiscal periods and source dates. No file should be written outside the caller's authorized artifact location. Downstream agents receive this saved output through a typed artifactReference, rather than repeating identity research.

The example is intentionally a failed fictional fixture. It is not evidence for a real company.
