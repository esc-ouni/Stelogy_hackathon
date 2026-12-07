# RH Flow

RH Flow is the STELOGY HR-track prototype for turning Word templates into online forms, approving submissions, collecting signatures in order, and exporting a PDF. This foundation provides the development stack and CI.

## Local development

Copy `Backend/.env.example` to `Backend/.env` and set your Clerk values there. `make` loads this file for Compose interpolation and passes it to the backend container; the frontend receives only `VITE_CLERK_PUBLISHABLE_KEY` as a build argument. The publishable key is public, but never put `CLERK_SECRET_KEY` in a `VITE_` variable. The Compose file lives at `Extra/Compose.yaml`.

Run `make up`, then open [RH Flow](http://localhost:8080), [API health](http://localhost:8080/api/health), or [Mailpit](http://localhost:8025). If running Compose directly, load the same env file: `podman compose --env-file Backend/.env -f Extra/Compose.yaml up -d --build`. The Compose backend can reach Mailpit at `mailpit:1025`. Set `RH_FLOW_WEB_PORT` and `RH_FLOW_MAILPIT_PORT` to use alternate host ports.

The frontend is based on the HR workflow UI in the `hrio` project and includes Clerk sign-in/sign-up, a forms dashboard, DOCX generation, form review, and recipient invitation screens. Its API requests use the same origin and are proxied to FastAPI. This repository's backend currently only implements `/api/health`; the HR workflow screens need the corresponding API and Clerk token-verification endpoints ported before those workflows will work. Keep `CLERK_SECRET_KEY` on the backend, never in a `VITE_` variable.

- `make check` builds the frontend and backend images and runs the backend tests.
- `make build` rebuilds the images. `make restart` restarts existing containers.
- `make logs` follows all logs. Set `SERVICE=backend` to follow one service.
- `make status` lists the services.
- `make stop` stops containers. `make down` removes containers and the Compose network while preserving the named SQLite volume.

## Contributing

Track each change in a GitHub issue. Fetch the latest default branch, branch from it, and keep the branch focused on that issue. Run the relevant checks, push the feature branch, and open a pull request with `Closes #<issue>`, verification results, and any demo shortcuts. Send CI, documentation, and deployment changes through pull requests too. The repository owner decides when to merge.
