# V7 Linux production build

V7 now includes a Linux-native production build path:

- `.github/workflows/v7-linux-production.yml` runs on `ubuntu-latest`, performs a clean `npm ci` on Linux, creates an Angular production bundle, compiles the FastAPI backend, runs pytest, and uploads the production artifact.
- `frontend/Dockerfile` builds the Angular app inside a Linux Node image and serves the static result from Nginx.
- `frontend/.dockerignore` keeps local dependencies and build outputs out of the Docker build context.

## Local Linux build

```bash
cd frontend
npm ci
npm run build -- --configuration production
```

## Container build

From the project root:

```bash
docker build -t intraday-v7-ui:local -f frontend/Dockerfile frontend
docker run --rm -p 8080:80 intraday-v7-ui:local
```

Open `http://localhost:8080`.

## GitHub Actions

Push this project to a GitHub repository and enable Actions. The workflow runs on pushes affecting frontend/backend/tests and can also be started manually. A green run is required before treating the frontend bundle as production-build verified.

The UI container only serves static files. It does not expose or embed API keys. Configure the API endpoint and secure backend connectivity separately for your deployment.
