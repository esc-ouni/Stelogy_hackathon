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

On the form builder, choose an available AIHubMix model, upload a DOCX, and select **Generate draft**. `AI_MODEL` in `Extra/.env` is preselected when it appears in the available model list, and the selected model is saved with each durable SQLite job. Generation streams progress and French form text to the page over WebSocket; completed drafts and job status are stored in SQLite and can be reviewed from the dashboard. Merged DOCX table cells are normalized to avoid duplicate prompt entries while distinct fields with the same label remain distinct. If generation fails, expand **Provider stream diagnostics**; private model reasoning is not exposed. `SCHEMA_AI_MODEL` optionally selects a separate model for typed storage planning, defaulting to `AI_MODEL`.

Compose stores the SQLite file in its persistent `sqlite-data` volume. To send invitations, configure `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, and `INVITATION_CODE_SECRET` in `Extra/.env`. Use a random `INVITATION_CODE_SECRET` of at least 32 characters and set `PUBLIC_APP_URL` to the address recipients can open. The API reports configuration and mail-delivery errors instead of creating unusable invitations. Clerk authorized parties include the Compose frontend at port 8080 and Vite's port 5173 for local frontend development.

After HR approves a form, they can invite recipients by email. The invitation link is not sufficient to access the form: recipients request an 8-digit code sent to that email, verify it, and enter their name on first use. Each recipient email identity can be reused across forms. HR can track invitations and review both HR and recipient responses.

Approved forms receive a typed response table created from validated schema metadata returned by `storage-ai-service`. The API controls table creation and never executes model-generated SQL or code. HR can filter responses by exact choices, text, and numeric/date ranges. Typed filtering applies to forms approved after it was enabled; legacy responses are not migrated.

## VPS deployment

Point `lesspapermoreimpact.com` at the VPS and allow inbound TCP ports 80 and 443 for Caddy. Run Compose with a container runtime that can bind both ports. In the VPS checkout, populate `Extra/.env` with the production Clerk, AIHubMix, SMTP, and invitation secret settings. The production Compose override sets the Clerk authorized origin and the public URL used in invitation emails to `https://lesspapermoreimpact.com`.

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
