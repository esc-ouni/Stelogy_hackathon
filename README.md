# RH Flow

RH Flow is the STELOGY HR-track prototype for turning Word templates into online forms, approving submissions, collecting signatures in order, and exporting a PDF. This foundation provides the development stack and CI.

## Local development

Run the Make targets from the repository root. The Compose file lives at `Extra/Compose.yaml`.

Run `make up`, then open [RH Flow](http://localhost:8080), [API health](http://localhost:8080/api/health), or [Mailpit](http://localhost:8025). The Compose backend can reach Mailpit at `mailpit:1025`. Set `RH_FLOW_WEB_PORT` and `RH_FLOW_MAILPIT_PORT` to use alternate host ports.

- `make check` builds the frontend and backend images and runs the backend tests.
- `make build` rebuilds the images. `make restart` restarts existing containers.
- `make logs` follows all logs. Set `SERVICE=backend` to follow one service.
- `make status` lists the services.
- `make stop` stops containers. `make down` removes containers and the Compose network while preserving the named SQLite volume.

## Contributing

Track each change in a GitHub issue. Fetch the latest default branch, branch from it, and keep the branch focused on that issue. Run the relevant checks, push the feature branch, and open a pull request with `Closes #<issue>`, verification results, and any demo shortcuts. Send CI, documentation, and deployment changes through pull requests too. The repository owner decides when to merge.
