FROM node:24-slim AS build
WORKDIR /app
COPY package.json package-lock.json tsconfig.json ./
RUN npm ci --ignore-scripts --no-fund --no-audit
COPY src/ src/
RUN npm run build

FROM node:24-slim
WORKDIR /app
ENV APP_DATA=/data
COPY --from=build --chown=65534:65534 /app/dist/ dist/
COPY --chown=65534:65534 package.json openapi.json ./
COPY --chown=65534:65534 web/ web/
RUN mkdir /data && chown 65534:65534 /data
USER 65534:65534
ENTRYPOINT ["node", "dist/main.js"]
CMD ["serve"]
