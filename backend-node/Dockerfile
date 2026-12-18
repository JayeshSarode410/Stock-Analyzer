# Build from repo root:  docker build -f backend-node/Dockerfile .
FROM node:22-alpine
WORKDIR /srv/backend-node
COPY backend-node/package*.json ./
RUN npm ci --omit=dev
COPY backend-node/src ./src
COPY backend-node/scripts ./scripts
COPY frontend /srv/frontend
ENV NODE_ENV=production
USER node
EXPOSE 3000
CMD ["node", "src/server.js"]
