# RH Flow

RH Flow is the STELOGY HR-track prototype for turning Word templates into online forms, reviewing them, and recording HR responses.

## Local development

Copy `Extra/.env.example` to `Extra/.env` for a new checkout. Keep your existing Clerk Development `VITE_CLERK_PUBLISHABLE_KEY` (`pk_test_`), `CLERK_SECRET_KEY` (`sk_test_`), and `CLERK_ISSUER` (the Development Frontend API URL). Set `AIHUBMIX_API_KEY` for both AI services. Vite receives the public key during the container build. FastAPI receives the secret key at runtime.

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

The backend verifies Clerk session tokens for HR users and stores forms, submissions, invitations, and DOCX generation jobs in a persistent SQLite database. Uploaded DOCX bytes are stored with each queued job, so the single in-process worker can resume queued or interrupted jobs after a restart without RabbitMQ. The AI generation and typed-storage schema services use the configured AIHubMix key. Recipients use per-invitation email verification codes and do not need a Clerk account.

On the form builder, choose an available AIHubMix model, upload a DOCX, and select **Generate draft**. `AI_MODEL` in `Extra/.env` is preselected when it appears in the available model list, and the selected model is saved with each durable SQLite job. Generation streams progress and French form text to the page over WebSocket; completed drafts and job status are stored in SQLite and can be reviewed from the dashboard. Merged DOCX table cells are normalized to avoid duplicate prompt entries while distinct fields with the same label remain distinct. If generation fails, expand **Provider stream diagnostics**; private model reasoning is not exposed. `SCHEMA_AI_MODEL` optionally selects a separate model for typed storage planning, defaulting to `AI_MODEL`.

Compose stores the SQLite file in its persistent `sqlite-data` volume. For local invitations, set `SMTP_HOST=mailpit`, `SMTP_PORT=1025`, `SMTP_USE_TLS=false`, and `SMTP_FROM_EMAIL=rhflow@example.test` in `Extra/.env`, and leave the SMTP username and password blank. Use a random `INVITATION_CODE_SECRET` of at least 32 characters and set `PUBLIC_APP_URL` to the address recipients can open. Clerk authorized parties include the Compose frontend at port 8080 and Vite's port 5173.

After HR approves a form, they can invite recipients by email. The invitation link is not sufficient to access the form: recipients request an 8-digit code sent to that email, verify it, and enter their name on first use. Each recipient email identity can be reused across forms. HR can track invitations and review both HR and recipient responses.

Approved forms receive a typed response table created from validated schema metadata returned by `storage-ai-service`. The API controls table creation and never executes model-generated SQL or code. HR can filter responses by exact choices, text, and numeric/date ranges. Typed filtering applies to forms approved after it was enabled; legacy responses are not migrated.

## VPS deployment

### Clerk Dashboard and Namecheap

1. In the [Clerk Dashboard](https://dashboard.clerk.com), open the existing RH Flow app. Open the **Development** instance selector, choose **Create production instance**, and select `lesspapermoreimpact.com` as the domain. You can clone the development settings. Clerk users are provisioned separately. [Clerk production setup](https://clerk.com/docs/guides/development/deployment/production)
2. With **Production** selected, open **Domains** and copy every CNAME host and target Clerk shows. In Namecheap, open **Domain List → Manage → Advanced DNS → Host Records → Add New Record**. For each record select **CNAME Record**, enter the host relative to `lesspapermoreimpact.com` (for example, enter `clerk` for `clerk.lesspapermoreimpact.com`), paste Clerk's full target into **Value**, and save. Keep the existing `@` A record pointing to the VPS. [Namecheap host record instructions](https://www.namecheap.com/support/knowledgebase/article.aspx/434/2237/how-do-i-set-up-host-records-for-a-domain/)
3. Return to Clerk **Domains** to confirm the DNS records verify. On the Production overview, select **Deploy certificates** when available. Under **API Keys**, copy the `pk_live_` publishable key, `sk_live_` secret key, and HTTPS **Frontend API URL** from the same Production instance.
4. To provision your HR account, set the Production instance's **Access mode** to **Invite-only** for staff-only access. In **Users → Invitations**, send an invite to your staff email and accept it. After deployment, sign in at `https://lesspapermoreimpact.com/sign-in` using that account with its verified primary email. RH Flow creates the HR profile on first authenticated API use and gives it the existing owner permissions for forms it creates. There is no separate Clerk metadata or global HR admin role to assign in this version. Form signing recipients use the RH Flow link and emailed code without a Clerk account. [Clerk access modes](https://clerk.com/docs/guides/secure/restricting-access)

### VPS rollout after merge

Allow inbound TCP ports 80 and 443 for Caddy and use a container runtime that can bind them. On the VPS, in the RH Flow checkout on `main`:

```sh
git pull --ff-only
umask 077
cp -n Extra/production/.env.example Extra/production/.env
${EDITOR:-vi} Extra/production/.env
```

Set `VITE_CLERK_PUBLISHABLE_KEY`, `CLERK_SECRET_KEY`, and `CLERK_ISSUER` using the Production values from Clerk. Set the SMTP provider's host, port, credentials, sender, and TLS option, the AIHubMix key, and a random invitation code secret of at least 32 characters. On an existing production deployment, carry forward its current invitation secret so active signing sessions can continue. Production sets the authorized origin and signing-email URL to `https://lesspapermoreimpact.com`.

Run `bash Extra/Encrypt.bash --prod` to encrypt the production file to `Extra/production/.env.enc`. If you already have that encrypted file on the VPS, run `bash Extra/Decrypt.bash --prod` to restore `Extra/production/.env` before starting the stack. Both commands accept `ENV_PASSPHRASE` or prompt interactively. Keep the encrypted production file outside Git with your deployment backups.

The default production Compose project ends in `-prod` and has its own SQLite and Caddy volumes. If the VPS already runs the earlier production stack, keep its existing project name to reuse those volumes. Check the project name with `docker compose ls`, then export `PROD_COMPOSE_PROJECT_NAME` with that exact name on the VPS before running the production commands. Use the same project name for subsequent production commands. If an existing HR row in that database is already linked to a Development Clerk user, sign-in for the same email will report a link conflict. To retain that account's existing form ownership, back up SQLite and have the VPS operator update only that row's `clerk_user_id` to the Production user ID after verifying the same primary email in Clerk. Leave the HR row ID intact.

```sh
make prod-up
make prod-logs
```

`make prod-up` rebuilds the frontend with the production publishable key and checks the backend runtime configuration before starting the stack. Open `https://lesspapermoreimpact.com` and sign in as the provisioned HR user. Send a test invitation and open the signing link in a private window to verify the emailed-code flow.

Use `make prod-stop` to stop the stack, or `make prod-stop SERVICE=caddy` to stop only Caddy. Use `make prod-down` to remove containers and networks, or `make prod-clean` to also remove locally built images. These commands preserve the SQLite and Caddy volumes and work without the production environment file. For a legacy container named `stelogy_hackathon-caddy-1`, use `make prod-down PROD_COMPOSE_PROJECT_NAME=stelogy_hackathon` to remove that Compose stack.

## Commands

- `make check` builds the service images and runs backend syntax checks and unit tests.
- `make build` builds images; `make restart` restarts existing containers.
- `make logs` follows all logs; set `SERVICE=backend` to follow one service.
- `make status` lists services.
- `make stop` stops containers; `make down` removes the containers and network while preserving SQLite data.

## Contributing

Track each change in a GitHub issue. Fetch the latest default branch, branch from it, and keep the branch focused on that issue. Run the relevant checks, push the feature branch, and open a pull request with `Closes #<issue>`, verification results, and any demo shortcuts. Send CI, documentation, and deployment changes through pull requests too. The repository owner decides when to merge.
