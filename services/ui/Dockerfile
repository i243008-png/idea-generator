FROM node:22-alpine AS build
WORKDIR /app
COPY services/ui/package.json ./
RUN npm install
COPY services/ui ./
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.27-alpine
COPY services/ui/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
COPY services/ui/40-env.sh /docker-entrypoint.d/40-env.sh
USER 101
EXPOSE 8080
