# Build stage 1 runs Node on Debian Bookworm; the stage name lets the final image copy only compiled frontend files.
FROM node:24-bookworm-slim AS frontend
# All following relative paths in this build stage use the frontend project directory.
WORKDIR /src/app/frontend
# Install the exact pnpm version expected by the checked-in package lockfile.
RUN npm install --global pnpm@11.25.0
# Copy dependency manifests before source so Docker can reuse the dependency layer when only application code changes.
COPY app/frontend/package.json app/frontend/pnpm-lock.yaml app/frontend/pnpm-workspace.yaml ./
# Install the versions in the lockfile; fail instead of rewriting it if the package manifest is inconsistent.
RUN pnpm install --frozen-lockfile
# Copy the remaining frontend source from the allowlisted build context.
COPY app/frontend ./
# The frontend build reads the valuation workflow definition, so preserve its expected relative path.
COPY app/backend/features/valuation/orchestrator/workflow.json /src/app/backend/features/valuation/orchestrator/workflow.json
# Build production browser assets and run frontend tests; either failure stops image creation.
RUN pnpm run build && pnpm test

# Build stage 2 is the shipped Python image; Node and frontend build dependencies stay in the earlier stage.
FROM python:3.12-slim-bookworm AS app
# Disable Python bytecode writes, flush logs immediately, and point writable artifacts at persistent container paths.
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 WORKSPACE_FILE_ROOT=/var/lib/research/files WORKSPACE_VALUATION_ROOT=/var/lib/research/valuation
# Run later build instructions and the final server from /app, making the root Python package importable.
WORKDIR /app
# Copy Python dependency declarations separately to preserve the dependency-install cache.
COPY app/backend/requirements.txt app/backend/requirements.lock app/backend/
# The main backend requirements include these financial-contract dependencies by relative path.
COPY app/backend/features/valuation/requirements-contracts.txt app/backend/features/valuation/
# The main backend requirements also include the Hub dependency list by relative path.
COPY app/backend/features/hub/requirements.txt app/backend/features/hub/
# Install backend dependencies under the locked constraints and omit the pip download cache from the image.
RUN pip install --no-cache-dir --constraint app/backend/requirements.lock -r app/backend/requirements.txt
# Install the small root package that maps research_workspace imports to app/backend.
COPY research_workspace/__init__.py research_workspace/
# Ship backend code and its schemas/contracts; .dockerignore excludes private files and backend tests.
COPY app/backend app/backend
# Copy the built browser bundle out of stage 1 rather than shipping its Node installation.
COPY --from=frontend /src/app/frontend/dist app/frontend/dist
# Retain Dashboard source web assets required by existing backend/static routes.
COPY app/frontend/src/features/dashboard/web app/frontend/src/features/dashboard/web
# Retain Information Hub source web assets required by existing backend/static routes.
COPY app/frontend/src/features/hub/web app/frontend/src/features/hub/web
# Retain Valuation source web assets required by existing backend/static routes.
COPY app/frontend/src/features/valuation/web app/frontend/src/features/valuation/web
# Retain Portfolio source web assets required by existing backend/static routes.
COPY app/frontend/src/features/portfolio/web app/frontend/src/features/portfolio/web
# Retain Trading source web assets required by existing backend/static routes.
COPY app/frontend/src/features/trading/web app/frontend/src/features/trading/web
# Keep the shared navigation stylesheet at the path used by retained screens.
COPY app/frontend/src/shared/navigation.css app/frontend/src/shared/
# Create a fixed non-root UID/GID (10001) and private writable artifact directories owned by that account.
# The continued install command uses mode 0700: only this account can read, write or traverse these directories.
RUN groupadd --gid 10001 research && useradd --uid 10001 --gid research --create-home research \
    && install -d -m 0700 -o research -g research /var/lib/research/files /var/lib/research/valuation/StockValution
# Run the application as the dedicated account; it does not need root privileges.
USER 10001:10001
# Document the container listening port. This alone does not publish a port on the host.
EXPOSE 8790
# Start the FastAPI factory via Uvicorn on all container interfaces at port 8790.
# JSON command form avoids a shell; disable request access logs and ignore forwarded proxy headers.
# Host publication, authentication and the TLS proxy are configured separately in Compose.
CMD ["python", "-m", "uvicorn", "research_workspace.application:create_app", "--factory", "--host", "0.0.0.0", "--port", "8790", "--no-access-log", "--no-proxy-headers"]
