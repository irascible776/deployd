FROM node:22-bookworm-slim
ARG PROBE_MODE=v1
ENV PROBE_MODE=${PROBE_MODE}
COPY server.js /server.js
USER 10001
CMD ["node","/server.js"]
