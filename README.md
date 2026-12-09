# RH Flow

RH Flow is the STELOGY HR-track prototype for turning Word templates into online forms, reviewing them, and recording HR responses.

## Local development

Copy `Extra/.env.example` to `Extra/.env` for a new checkout. Keep your existing Clerk Development `VITE_CLERK_PUBLISHABLE_KEY` (`pk_test_`), `CLERK_SECRET_KEY` (`sk_test_`), and `CLERK_ISSUER` (the Development Frontend API URL). Set `AIHUBMIX_API_KEY` for the document analysis service. Vite receives the public key during the container build. FastAPI receives the secret key at runtime.

Run `bash Extra/Encrypt.bash` to encrypt the unified file to `Extra/.env.enc`, and `bash Extra/Decrypt.bash` to restore it. Both scripts accept `ENV_PASSPHRASE` or prompt interactively.

For local tools that expect `Backend/.env`, create a symlink with `ln -s ../Extra/.env Backend/.env` from the repository root. To run the backend directly, run `uvicorn app.main:app --env-file .env` from `Backend/` with the backend dependencies installed.

Start the stack with:

```sh
make up
```

Open [RH Flow](http://localhost:8080), [API docs](http://localhost:8000/docs), or the [Mailpit inbox](http://localhost:8025). To invoke Compose directly for local development, use:

```sh
podman-compose --env-file Extra/.env -f Extra/Compose.yaml -f Extra/Compose.dev.yaml up -d --build
```

The backend authenticates staff through Clerk and saves templates, versioned dossiers, attachments and decisions in SQLite. Configure the staff grants below before signing in. The platform starts without sample accounts or templates.

RH Flow displays the domain you opened in the browser. Choose **Your account** to see your workspace email, assigned roles, and what each role can do. From an invitation, the requester or signer sees their assigned identity after verifying their email code.

Use the language selector to switch between **English** and **Français**. The browser remembers the choice, and a French email invitation opens in French for a new visitor. The language selected when a form is submitted is used for its workflow emails. Verification codes and PDF exports use the language selected when requested. Template text and entered answers are kept in their original language.

For manual role testing, run `make demo-accounts` after `make up`. It creates four Clerk Development logins (template administrator, requester, validator and HR manager) and prints their emails and passwords. The same command shows the same credentials after a restart. Sign in at `/sign-in` and use `424242` if Clerk asks for an email code for a `+clerk_test` address. The fifth role, signer, uses a personal invitation. Assign the printed signer address to a template and open its message in Mailpit after the validator approves a dossier. Templates and dossiers are created through the normal workflow.

Import a blank DOCX on **Import Word**. In AI mode, confirm that it contains no completed HR responses. Template administrators can select a compatible model available to the configured AIHubMix account or use the deployment default in `AI_MODEL`, which is `qwen3.8-flash` in a new setup. The AI service sends extracted text to the provider. Choose **Create a manual draft** for an import that stays inside RH Flow. The editor offers a local source preview and keeps the original Word file available to authorized editors. If analysis times out or returns an unusable section, RH Flow proposes fields directly from recognizable Word table entries. Incomplete imports can be retried with another model while keeping their earlier drafts.

AI analysis has a two-minute model budget by default. You can change it with `AI_ANALYSIS_TIMEOUT_SECONDS`. A response that reaches its output limit is retried once within that budget. Completed sections are available for review if the budget expires, with local Word drafts for the remaining sections. Select **Continue browsing** to leave **Import Word** while analysis runs. When the job completes, **Notifications** lists the draft titles, and **Approvals** lists the drafts you can review and publish. Use **Load more** to see older templates, dossiers, and imports.

Run `make logs-ai` to see recent generation events. The rotating logs record job IDs, model names, token counts when supplied, and retry details.

The development stack uses [Mailpit](http://localhost:8025) for SMTP by default. Set `PUBLIC_APP_URL` to the URL recipients can open. For an external SMTP relay, configure its host, port, sender and credentials. Enable `SMTP_USE_TLS` for STARTTLS, or use port 465 with TLS for an implicit TLS connection.

## VPS deployment

### Clerk Dashboard and Namecheap

1. In the [Clerk Dashboard](https://dashboard.clerk.com), open the existing RH Flow app. Open the **Development** instance selector, choose **Create production instance**, and select `lesspapermoreimpact.com` as the domain. You can clone the development settings. Clerk users are provisioned separately. [Clerk production setup](https://clerk.com/docs/guides/development/deployment/production)
2. With **Production** selected, open **Domains** and copy every CNAME host and target Clerk shows. In Namecheap, open **Domain List → Manage → Advanced DNS → Host Records → Add New Record**. For each record select **CNAME Record**, enter the host relative to `lesspapermoreimpact.com` (for example, enter `clerk` for `clerk.lesspapermoreimpact.com`), paste Clerk's full target into **Value**, and save. Keep the existing `@` A record pointing to the VPS. [Namecheap host record instructions](https://www.namecheap.com/support/knowledgebase/article.aspx/434/2237/how-do-i-set-up-host-records-for-a-domain/)
3. Return to Clerk **Domains** to confirm the DNS records verify. On the Production overview, select **Deploy certificates** when available. Under **API Keys**, copy the `pk_live_` publishable key, `sk_live_` secret key, and HTTPS **Frontend API URL** from the same Production instance.
4. To provision your HR account, set the Production instance's **Access mode** to **Invite-only** for staff-only access. In **Users → Invitations**, send an invite to your staff email and accept it. After deployment, sign in at `https://lesspapermoreimpact.com/sign-in` using that account with its verified primary email. RH Flow creates the account profile on first authenticated API use. Configure the staff email grants described under **Dossier roles and permissions**. Signers follow the personal link in their email without a Clerk account. [Clerk access modes](https://clerk.com/docs/guides/secure/restricting-access)

### VPS rollout after merge

Allow inbound TCP ports 80 and 443 for Caddy and use a container runtime that can bind them. On the VPS, in the RH Flow checkout on `main`:

```sh
git pull --ff-only
umask 077
cp -n Extra/production/.env.example Extra/production/.env
${EDITOR:-vi} Extra/production/.env
```

Set `VITE_CLERK_PUBLISHABLE_KEY`, `CLERK_SECRET_KEY`, and `CLERK_ISSUER` using the Production values from Clerk. Set the SMTP host, port, credentials, sender, TLS option, and AIHubMix key. Production sets the authorized origin and invitation URL to `https://lesspapermoreimpact.com`.

Run `bash Extra/Encrypt.bash --prod` to encrypt the production file to `Extra/production/.env.enc`. On the VPS, run `bash Extra/Decrypt.bash --prod` to restore `Extra/production/.env` before starting the stack. Both commands accept `ENV_PASSPHRASE` or prompt interactively. Store the passphrase separately from the repository. Git ignores the plaintext production env file.

The default production Compose project ends in `-prod` and has its own SQLite and Caddy volumes. If the VPS already runs the earlier production stack, keep its existing project name to reuse those volumes. Check the project name with `docker compose ls`, then export `PROD_COMPOSE_PROJECT_NAME` with that exact name on the VPS before running the production commands. Use the same project name for subsequent production commands. If an existing HR row in that database is already linked to a Development Clerk user, sign-in for the same email will report a link conflict. To retain that account's existing form ownership, back up SQLite and have the VPS operator update only that row's `clerk_user_id` to the Production user ID after verifying the same primary email in Clerk. Leave the HR row ID intact.

```sh
make prod-up
make prod-logs
```

`make prod-up` rebuilds the frontend with the production publishable key and checks the backend runtime configuration before starting the stack. Open `https://lesspapermoreimpact.com` and sign in as the provisioned HR user. Email a test form invitation, verify the recipient's email code, submit the form, and approve it with the assigned validator. Open the first signature link in a private window and request its email code.

Use `make prod-stop` to stop the stack, or `make prod-stop SERVICE=caddy` to stop only Caddy. Use `make prod-down` to remove containers and networks, or `make prod-clean` to also remove locally built images. These commands preserve the SQLite and Caddy volumes and work without the production environment file. For a legacy container named `stelogy_hackathon-caddy-1`, use `make prod-down PROD_COMPOSE_PROJECT_NAME=stelogy_hackathon` to remove that Compose stack.

### Serve the development showcase on a VPS

From the RH Flow checkout on the VPS:

```sh
umask 077
cp -n Extra/showcase/.env.example Extra/showcase/.env
${EDITOR:-vi} Extra/showcase/.env
```

Set the three Clerk Development values from your local development configuration. Set `SHOWCASE_ORIGIN` to the exact address you will open in the browser, including the port and without a trailing slash. With the example settings, the address is `http://YOUR_VPS_IP:8180`. Limit TCP 8180 to the presenters’ IP addresses in your VPS provider’s firewall and use synthetic documents and accounts. For a public audience, use an HTTPS endpoint in front of the showcase and set `SHOWCASE_ORIGIN` to that HTTPS address.

```sh
make showcase-up
make showcase-accounts
```

The showcase has its own Compose project and SQLite volume. The frontend serves the app and API on one origin. Sign in with the generated Development accounts and use Clerk’s test code `424242` if prompted. RH Flow form and signature emails go to the showcase’s Mailpit. To open its inbox from your computer, forward the port from the VPS with `ssh -N -L 8125:127.0.0.1:8125 user@YOUR_VPS_IP`, then visit `http://localhost:8125`. Use `make showcase-stop` when the showcase is over.

## Commands

- `make check` builds the service images and runs backend syntax checks and unit tests.
- `make build` builds images; `make restart` restarts existing containers.
- `make logs` follows all logs; set `SERVICE=backend` to follow one service.
- `make status` lists services.
- `make stop` stops containers; `make down` removes the containers and network while preserving SQLite data.

## Contributing

Track each change in a GitHub issue. Fetch the latest default branch, branch from it, and keep the branch focused on that issue. Run the relevant checks, push the feature branch, and open a pull request with `Closes #<issue>`, verification results, and any demo shortcuts. Send CI, documentation, and deployment changes through pull requests too. The repository owner decides when to merge.

## Dossier roles and permissions

All users with a verified Clerk account can start a request from a published template. For staff permissions, configure comma-separated verified primary email addresses in the backend environment:

| Setting | Permission |
| --- | --- |
| `TEMPLATE_ADMIN_EMAILS` | Import Word documents and configure and publish owned templates. |
| `FORM_VALIDATOR_EMAILS` | Review dossiers assigned to that email and approve or refuse them. |
| `HR_MANAGER_EMAILS` | Edit and publish templates the manager owns or is assigned to, and track submitted dossiers from those versions. |

Role grants can overlap. In production, keep Clerk invite-only for staff and requesters. Apply role configuration by recreating the backend with the updated environment. Add existing template owners to the appropriate list before rollout to preserve their staff access.

Use **Templates** to open a rendered form. Select a field to edit it, then use **Test form** to try its actual inputs, conditions, and presets. Compare the draft with the extracted source and the original Word file. Confirm requiredness and single or multiple choice for each applicable field. Assign the validator before configuring the ordered signature steps, and verify each recipient's email. The role dropdowns include platform roles and support custom workflow titles.

On a published template you manage, choose **Send form by email** and enter the recipient's address. The recipient opens the invitation, chooses **Send email code**, and enters the six-digit code from the separate email. They can then fill in that draft, save it, and submit it for validation. Sending again to the same recipient for the same open draft issues a replacement link. Signature invitations use the same email-code flow. Codes expire in 10 minutes and the verified browser session lasts up to one hour. Form recipients and signers can use their personal links without a Clerk account. Validators and other staff use Clerk to sign in to the workspace.

Saving changes to a published template creates a revision draft. Publishing it makes it available for new requests. Existing dossiers retain their original version and recipients. Requesters can add up to five PDFs of 5 MB each when the template allows attachments.

The dossier tracks email delivery and the active signature link. Links expire after seven days. The assigned validator or an authorized HR manager can resend after the one-minute cooldown. A new signature link revokes the previous link for that step. HR managers can cancel a pending dossier, which revokes its active link.

After approval, the app freezes the responses, attachment manifest, reviewer, and signer list. The authorized dossier view shows the document fingerprint and recorded decisions. Once the last signer has signed, choose **Download signed PDF** in **Final document**. The PDF includes the approved answers, reviewer, attachment filenames, and each signature with its UTC timestamp. Attachments remain available separately. The backend logs successful access to sources, dossiers, attachments and PDF exports with internal identifiers. New signature decisions carry a checksum checked against the frozen dossier on reads and exports.

Confirm retention and disposal periods, hosting and backup protection, AI and email processing arrangements, and acceptance of forwarded-link risk with the workflow owner before using real HR records. The brief also leaves the relationship between RH9 and RH10, any conditional approval steps, and correction or resubmission after refusal for the workflow owner to decide.
