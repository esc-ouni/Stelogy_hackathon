# RH Flow

RH Flow is the STELOGY HR-track prototype for turning Word templates into online forms, reviewing them, and recording HR responses.

## Local development

Copy `Extra/.env.example` to `Extra/.env`. Set `VITE_CLERK_PUBLISHABLE_KEY` for the frontend, `CLERK_SECRET_KEY` and `CLERK_ISSUER` for the backend, and `AIHUBMIX_API_KEY` for both AI services. Compose passes each service its own settings from this file. Vite reads the same file for local development and receives only the public `VITE_*` settings during the container build.

Run `bash Extra/Encrypt.bash` to encrypt the unified file to `Extra/.env.enc`, and `bash Extra/Decrypt.bash` to restore it. Both scripts accept `ENV_PASSPHRASE` or prompt interactively.

For local tools that expect `Backend/.env`, create a symlink with `ln -s ../Extra/.env Backend/.env` from the repository root. To run the backend directly, run `uvicorn app.main:app --env-file .env` from `Backend/` with the backend dependencies installed.

Start the stack with:

```sh
make up
```

Open [RH Flow](http://localhost:8080) or [API docs](http://localhost:8000/docs). The Compose file is `Extra/Compose.yaml`; to run it directly, use:

```sh
podman-compose --env-file Extra/.env -f Extra/Compose.yaml up -d --build
```

The backend verifies Clerk session tokens for HR users and stores forms, submissions, invitations, and DOCX generation jobs in a persistent SQLite database. Uploaded DOCX bytes are stored with each queued job, so the single in-process worker can resume queued or interrupted jobs after a restart without RabbitMQ. The AI generation and typed-storage schema services use the configured AIHubMix key. Recipients use per-invitation email verification codes and do not need a Clerk account.

On the form builder, upload a DOCX and select **Generate draft**. Qwen3.7 Flash is preselected by default. Set `AI_MODEL` in `Extra/.env` to a model available in the picker to change the preselection. The selected model is saved with each durable SQLite job. Each draft uses the language of its source form. The page receives generation progress and results over WebSocket. Completed drafts and job status are stored in SQLite and can be reviewed from the dashboard. Merged DOCX table cells are normalized to avoid duplicate prompt entries while distinct fields with the same label remain distinct. `SCHEMA_AI_MODEL` optionally selects a separate model for typed storage planning, defaulting to `AI_MODEL`.

If the model reaches its output limit, the AI service retries that step once with a larger token budget. Expand **Provider stream diagnostics** for the job ID, model, and attempt details. Run `make logs-ai` for the latest saved generation events or `make logs SERVICE=ai-service` to follow live logs. The Compose volume `ai-generation-logs` keeps `/var/log/ai-service/generation.jsonl` and up to four rotated files across container recreations. Search the records by `job_id`. They contain timing, token counts when the provider supplies them, finish reasons, and retry details.

Compose stores the SQLite file in its persistent `sqlite-data` volume. FastAPI-Mail sends invitation links, verification codes, and review notifications. Set `MAIL_SERVER`, `MAIL_PORT`, and `MAIL_FROM` in `Extra/.env`. If your SMTP server requires authentication, also set `MAIL_USERNAME` and `MAIL_PASSWORD`. The defaults use STARTTLS on port 587. For implicit TLS on port 465, set `MAIL_STARTTLS=false` and `MAIL_SSL_TLS=true`. Set a random `INVITATION_CODE_SECRET` of at least 32 characters and set `PUBLIC_APP_URL` to the address recipients can open. Clerk authorized parties include the Compose frontend at port 8080 and Vite's port 5173 for local frontend development.

With email delivery configured, an approved HR user opens a published form in **Valid forms** and uses **Email this form** to send a private link to a requester. The requester fills out the form, then enters an 8-digit code sent to the invited address. The backend saves the response in SQLite, and the HR sender can review it in **Submission reviews**.

Form fillers can draw a signature or upload a PNG, JPEG, or WebP image. The signature is saved with the response and appears in its assigned review. Select **Generate PDF** to download the submitted fields and signature under the company logo. The internal `pdf-generator` service renders the document with ReportLab. The bundled header logo comes from [Stelogy’s press release](https://www.stelogy.com/wp-content/uploads/2024/02/communique-de-presse-lancement-nouvelle-marque.pdf).

Set `ADMIN_EMAILS` in `Extra/.env` to a comma-separated list of verified Clerk primary email addresses. Administrators sign in at `/admin/login`, approve HR accounts at `/admin`, and generate and publish their templates. HR accounts request access by signing in. Existing HR accounts also need approval after the access-control migration.

After generation, `storage-ai-service` maps the draft fields to typed storage and can recommend filters. **Publish version** creates the response table and makes the form available through its workspace link. Administrators can copy that link immediately after publishing. Approved HR users can also find it in **Valid forms**. A previously copied workspace link opens the current published version, while a recipient's private invitation opens the version sent by HR. The backend recomputes the storage plan if edits change the fields' storage requirements and uses the default mapping when the service or AI provider is unavailable.

At startup, the backend creates missing response tables for previously approved forms and backfills their saved answers. Older answers that cannot be converted to the declared field type stay available in the original submission and are left empty in the typed table. The backend returns a `submission_url` with each approved HR form and verified recipient form. Both routes accept `POST` requests with a JSON `responses` object and save the submission and its typed values in one transaction.

## VPS deployment

Point `lesspapermoreimpact.com` at the VPS and allow inbound TCP ports 80 and 443 for Caddy. Run Compose with a container runtime that can bind both ports. In the VPS checkout, populate `Extra/.env` with the production Clerk, AIHubMix, and invitation secret settings. The production Compose override sets the Clerk authorized origin and the public URL used in invitation emails to `https://lesspapermoreimpact.com`.

```sh
make prod-up
make prod-logs
```

## Commands

- `make check` builds the service images and runs backend syntax checks and unit tests.
- `make build` builds images; `make restart` restarts existing containers.
- `make logs` follows all logs; set `SERVICE=backend` to follow one service.
- `make status` lists services.
- `make stop` stops containers; `make down` removes the containers and network while preserving SQLite data.

## Contributing

Track each change in a GitHub issue. Fetch the latest default branch, branch from it, and keep the branch focused on that issue. Run the relevant checks, push the feature branch, and open a pull request with `Closes #<issue>`, verification results, and any demo shortcuts. Send CI, documentation, and deployment changes through pull requests too. The repository owner decides when to merge.
