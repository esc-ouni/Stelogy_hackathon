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

For manual role testing, run `make demo-accounts` after `make up`. It creates four Clerk Development logins (template administrator, requester, validator and HR manager) and prints their emails and passwords. The same command shows the same credentials after a restart. Sign in at `/sign-in` and use `424242` if Clerk asks for an email code for a `+clerk_test` address. The fifth role, signer, uses a personal invitation. Assign the printed signer address to a template and open its message in Mailpit after the validator approves a dossier. Templates and dossiers are created through the normal workflow.

Import a blank DOCX on **Import Word**. The AI service sends extracted text to the configured AIHubMix provider (`AI_MODEL` defaults to `qwen3.7-flash`). Review each draft and the original source before publication. If analysis fails, the importer can complete a draft manually. Review the provider, hosting and retention policy before using real HR documents.

Use Mailpit for local SMTP. Set `PUBLIC_APP_URL` to the URL users can open. Dossier notifications and signature invitations are sent through SMTP.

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

`make prod-up` rebuilds the frontend with the production publishable key and checks the backend runtime configuration before starting the stack. Open `https://lesspapermoreimpact.com` and sign in as the provisioned HR user. Submit a test dossier, approve it with the assigned validator, and open the first signature link in a private window.

Use `make prod-stop` to stop the stack, or `make prod-stop SERVICE=caddy` to stop only Caddy. Use `make prod-down` to remove containers and networks, or `make prod-clean` to also remove locally built images. These commands preserve the SQLite and Caddy volumes and work without the production environment file. For a legacy container named `stelogy_hackathon-caddy-1`, use `make prod-down PROD_COMPOSE_PROJECT_NAME=stelogy_hackathon` to remove that Compose stack.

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

Use **Templates** to open a generated draft, confirm each field's requiredness, assign a validator, and enter the names, email addresses, and order of signers. Signers can be requesters and do not need a Clerk account. A signer receives a personal link only when their step becomes active. Signature links expire after seven days. The assigned validator or an authorized HR manager can resend a notification, which replaces an active signature link. HR managers can cancel a pending dossier.

Saving changes to a published template creates a revision draft. Publishing it makes it available for new requests. Existing dossiers retain their original version and recipients. Requesters can add up to five PDFs of 5 MB each when the template allows attachments. After approval, the dossier and attachment fingerprints are frozen. The final PDF is available to authorized dossier viewers after the last signature.
