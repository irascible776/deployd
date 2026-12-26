FROM node:24-bookworm-slim
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --omit=dev --legacy-peer-deps && mkdir uploads && chown node:node uploads
COPY src ./src
COPY public ./public
ENV NODE_ENV=production PORT=5000
USER 1000
EXPOSE 5000
CMD ["node", "src/server.js"]
