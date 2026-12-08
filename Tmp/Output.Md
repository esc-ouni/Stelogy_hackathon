Implemented the five roles required by the project brief.

| Role | What they can do |
|---|---|
| Template administrator | Import Word files, review AI suggestions against the source, correct fields, confirm the validator and signer order, and publish. |
| Requester | Save drafts, attach PDFs, submit a dossier, track its progress, and download the final signed PDF. |
| Validator | Review assigned submissions and approve or refuse them. Signing can start only after approval. |
| Signer | Open a personal email link, review the frozen dossier, and sign or refuse without an account. A refusal stops the sequence. |
| HR manager | Track authorized dossiers and revise assigned templates. Existing dossiers retain their original version. |

Removed the startup seeder, four demo accounts, the credential file, the demo template, and its demo-only dossier. Also removed the duplicate submission workflow and unused AI service. After restart, the local platform was healthy with zero templates and zero dossiers.

Verification: 15 automated tests passed, the frontend built successfully, and all three supplied Word files could be read. The fourth reference file mentioned in the brief was unavailable.

Local setup still needed: The three staff role lists are empty. Assign real staff emails in Extra/.env and recreate the backend to enable importing, validation, and HR management. Role configuration (README.md#dossier-roles-and-permissions)
