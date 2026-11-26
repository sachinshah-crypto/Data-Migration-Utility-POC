# SureShift Chatbot Reference

This is the packaged, maintained knowledge source for the in-app assistant. Its guidance is based on the SureShift migration manual, architecture, API reference, and glossary.

## What to migrate and in what order

SureShift supports Salesforce, Zoho CRM, Zendesk, and HubSpot as source and/or target, including CSV/XLSX-to-CRM. The right migration scope depends on the organization's requirements; start with the CRM objects and records the user needs, validate them, then review counts and errors before cutover.

For multi-object migrations, migrate parent objects before objects that reference them (for example, Account before Contact when Contact.AccountId is mapped). SureShift sorts jobs from reference metadata, but users should check the generated execution order. Standard objects before custom objects is a useful planning heuristic, not a hard system requirement.

## Connections page

Connect a source and target CRM for CRM-to-CRM migrations. CSV/XLSX migrations need a target connection. Confirm the selected CRM and org before continuing; Salesforce connections also distinguish production and sandbox.

## Object Mapping page

Use the currently selected source and target objects and their field metadata when making suggestions. Compare field names, labels, descriptions, data types, required flags, and relationship metadata; a similar name alone is not proof that two fields mean the same thing. Review existing pairs and do not suggest reusing an already-mapped target field.

Do not map different entity types directly by default (for example, Account to Contact). Map like objects, and represent parent-child links as relationships. Reconsider a cross-object mapping only when the user gives a specific, documented conversion reason. For Account mappings, verify the intended business identifier and address/ownership fields against the actual target schema. Map lookup fields only when the related target object and relationship key are clear. For update/upsert, choose a stable target external ID rather than assuming source and target record IDs match. Validate the mapping before starting a migration.

## Data Validation page

For file migration, upload the CSV/XLSX, select the target object, map the headers, then validate. Review aggregate valid/invalid/duplicate counts and correct flagged data before revalidating. Validation does not modify the source file.

## Automation and validation best practices

Before a bulk migration, review required fields, writable permissions, type and picklist compatibility, duplicate rules, unique identifiers, and parent-child relationships. Test a representative sample in a sandbox or controlled low-volume run, compare the expected and actual record counts, and inspect validation and failure groups before scaling up. Revalidate after changing mappings or source data.

Ask the target CRM administrator to review flows, triggers, workflows, webhooks, and other automations that may run during imports. Test their effects with representative records; do not disable or change production automation without the administrator's approval and a documented rollback plan. If an approved bypass is used, verify that it is restored and review records created or updated during the migration.

These are general safeguards, not guarantees about a particular CRM account. Confirm current limits and object-specific requirements in the vendor documentation:

- Salesforce upsert by external ID: https://developer.salesforce.com/docs/platform/api-rest/guide/resources-sobject-upsert.html
- HubSpot object APIs, required properties, unique identifiers, and associations: https://developers.hubspot.com/docs/api-reference/legacy/crm/using-object-apis.md

## Salesforce migration, fields, integrations, Flow, and automation

Salesforce Account-to-Account, Contact-to-Contact, and Opportunity-to-Opportunity are ordinary like-object migration patterns. Treat Account and Contact as different entities; a Contact's Account relationship belongs in the relationship mapping, not in a direct Account-to-Contact object mapping. Cross-object conversion needs an explicit business rule and a verified transformation.

For field mapping, check target-required and writable fields, field data types and lengths, picklist values, formula/read-only fields, and lookup/reference targets. Similar field labels do not prove equivalent meaning. Salesforce record IDs are org-specific; use a stable target external ID for update/upsert and resolve parent records before migrating dependent children.

Salesforce inserts and updates can invoke configured validation rules, duplicate rules, Salesforce Flow (including record-triggered Flows), Apex triggers, and other org automation. The exact behavior depends on the org configuration and operation. Test in a sandbox with representative data, review automation side effects with the Salesforce administrator, and never recommend disabling production controls without explicit approval and a rollback plan.

For integrations, verify the intended production or sandbox org, use an approved dedicated integration identity with least-privilege object and field access, and follow the organization's OAuth/connected-app policy. API limits and permissions vary by org and configuration; check current Salesforce guidance rather than guessing. Never ask the user to paste access tokens, client secrets, or record values into chat.

## Migration Queue page

Review each queued object, operation mode, and dependency order before starting the migration. Monitor progress and review failures; do not retry until the cause is understood and the affected mapping or source data has been corrected.

## Migration History page

Use the migration and validation tabs, filters, aggregate charts, and error summaries to find previous outcomes. Open the relevant audit report for detailed results. Compare error groups and counts before deciding whether to fix and retry.

## Migration Documentation page

Use the CRM-specific sections for supported behavior and limits, the step-by-step manual for setup and execution, and the troubleshooting section for common errors. The glossary explains operation modes, external IDs, mappings, and relationship fields.

## How to migrate

1. Connect the source and target CRM, or connect a target CRM for a file migration.
2. Select source and target objects. For file migrations, upload CSV/XLSX and use the extracted headers.
3. Use AI Auto-Map as a starting point, then review every suggested mapping. Configure relationship fields with the related object's external ID where needed.
4. Validate before migrating. Fix validation errors and revalidate; do not assume the validator changes the source data.
5. Choose the appropriate operation: Insert creates; Update only touches existing records (unmatched records are skipped); Upsert creates or updates using a match key; Delete removes records. Update/Upsert requires a suitable target external ID.
6. Review the migration order, run results, audit report, and errors before cutover. Freeze source writes during cutover when possible; SureShift does not track incremental source changes.

## Mapping suggestions

AI Auto-Map uses exact normalized-name matching, token overlap, fuzzy matching, and local Ollama embeddings for remaining semantic matches. Its output is advisory: review field types, required target fields, relationship/reference metadata, and confidence before applying anything. A reference field needs correct target-object relationship metadata; a mapping without it may not resolve as a relationship.

The chatbot uses only the fast exact-name, token-overlap, and fuzzy-match stages on current mapping fields. For unresolved semantic matches, use the full AI Auto-Map feature on the Object Mapping page. Chatbot suggestions never change the saved mapping.

## Validation and troubleshooting

Validation checks type compatibility, required fields, and duplicates, but users still need to decide how to correct flagged source data. For failures, inspect the normalized error group and affected job, confirm field mappings and target picklist/required-field constraints, fix the source or mapping in the existing UI, and retry only after reviewing the change.

The assistant may use the selected run's status, aggregate row counts, target object names, saved field pairs, and normalized error patterns. The app does not automatically add record values, exported CSVs, stored credentials, or raw row payloads to its context. Users should not paste sensitive values into chat. If a question cannot be answered from this guide or the supplied summary, ask for more non-sensitive context rather than inventing a fix.

## Boundaries and references

The assistant only explains and suggests. It cannot change mappings or records, or start, resume, retry, or cancel a migration.

Primary references: `SureShift_Migration_Documentation.md` (migration manual and troubleshooting), `SureShift_Migration_Architecture.md` (dependency ordering and data flow), `SureShift_Migration_API.md` (endpoint behavior), and `SureShift_Migration_GLOSSARY.md` (operation modes, mapping, references, and AI Auto-Map).
