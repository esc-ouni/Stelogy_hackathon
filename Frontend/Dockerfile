FROM docker.io/library/node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
ARG VITE_CLERK_PUBLISHABLE_KEY
ARG VITE_API_URL
ARG CLERK_ENVIRONMENT=development
ARG CLERK_ISSUER=""
RUN if [ "$CLERK_ENVIRONMENT" = production ]; then node scripts/check-clerk-production.mjs; fi
RUN npm run build
FROM docker.io/library/nginx:alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
