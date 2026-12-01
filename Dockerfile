FROM node:22-slim
RUN mkdir -p /app && chown node:node /app
WORKDIR /app
RUN mkdir -p /etc/ssl/certs && node -e "fetch('https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem').then(async r => { if (!r.ok) throw new Error('RDS CA download failed'); require('node:fs').writeFileSync('/etc/ssl/certs/global-bundle.pem', await r.text()); })"
USER node
COPY --chown=node:node package*.json ./
RUN npm ci --omit=dev
COPY --chown=node:node . .
RUN node -e "require('node:fs').cpSync('extensions/evershop_s3_images/src', 'extensions/evershop_s3_images/dist', { recursive: true })"
RUN npx evershop build
ENV NODE_ENV=production PORT=3000
EXPOSE 3000
CMD ["npx", "evershop", "start"]