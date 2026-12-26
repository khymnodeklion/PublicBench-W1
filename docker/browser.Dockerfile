FROM node:24-alpine
RUN apk add --no-cache chromium font-noto-cjk \
    && npm install --prefix /opt/hall --ignore-scripts --no-audit --no-fund playwright-core@1.62.1 \
    && printf '#!/bin/sh\nexec /usr/bin/chromium --no-sandbox "$@"\n' > /usr/local/bin/hall-chromium \
    && chmod 755 /usr/local/bin/hall-chromium
USER 65534:65534
