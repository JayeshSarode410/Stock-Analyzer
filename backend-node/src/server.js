const fs = require('fs');
const https = require('https');
const path = require('path');
const express = require('express');
const helmet = require('helmet');
const cookieParser = require('cookie-parser');
const env = require('./config/env');
const db = require('./config/db');
const routes = require('./routes');
const { errorHandler } = require('./middleware');
const access = require('./services/access');

function createApp() {
  const app = express();
  app.disable('x-powered-by');
  app.set('trust proxy', env.trustProxy.split(',').map((x) => x.trim()));
  if (env.https) {
    // everything goes over HTTPS: pages are redirected, API calls that arrive without it are refused
    app.use((req, res, next) => {
      if (req.secure || req.path === '/api/v1/health') return next();
      if (req.path.startsWith('/api')) return res.status(403).json({ error: { code: 'https_required', message: 'Use the https:// address of this site' } });
      return res.redirect(308, env.publicUrl + req.originalUrl);
    });
  }
  app.use(helmet({
    contentSecurityPolicy: {
      directives: {
        defaultSrc: ["'self'"],
        scriptSrc: ["'self'"],
        styleSrc: ["'self'", 'https://fonts.googleapis.com', "'unsafe-inline'"],
        fontSrc: ["'self'", 'https://fonts.gstatic.com'],
        imgSrc: ["'self'", 'data:'],
        connectSrc: ["'self'"],
        objectSrc: ["'none'"],
        frameAncestors: ["'none'"],
        formAction: ["'self'"],
        baseUri: ["'none'"],
        upgradeInsecureRequests: env.https ? [] : null,
      },
    },
    crossOriginEmbedderPolicy: false,
    referrerPolicy: { policy: 'strict-origin-when-cross-origin' },
    strictTransportSecurity: env.https ? { maxAge: 15552000, includeSubDomains: false } : false,
  }));
  app.use(express.json({ limit: '1mb' }));
  app.use(cookieParser());

  app.use('/api/v1', routes);
  app.use('/api', (req, res) => res.status(404).json({ error: { code: 'not_found', message: 'Unknown API route' } }));

  // vendored chart libraries (served locally, no CDN)
  app.use('/vendor/chart.umd.js', express.static(path.join(__dirname, '..', 'node_modules', 'chart.js', 'dist', 'chart.umd.js')));
  app.use('/vendor/lightweight-charts.js', express.static(path.join(__dirname, '..', 'node_modules', 'lightweight-charts', 'dist',
    'lightweight-charts.standalone.production.js')));
  app.use('/vendor/pptxgen.bundle.js', express.static(path.join(__dirname, '..', 'node_modules', 'pptxgenjs', 'dist', 'pptxgen.bundle.js')));
  app.use(express.static(env.frontendDir, { extensions: ['html'], maxAge: env.nodeEnv === 'production' ? '1h' : 0 }));
  app.use((req, res) => res.status(404).sendFile(path.join(env.frontendDir, 'pages', '404.html')));
  app.use(errorHandler);

  return app;
}

async function main() {
  await db.connect();
  const app = createApp();
  const server = env.tlsCert
    ? https.createServer({ cert: fs.readFileSync(env.tlsCert), key: fs.readFileSync(env.tlsKey), minVersion: 'TLSv1.2' }, app)
    : app;
  const setup = await access.setupLink();
  server.listen(env.port, () => {
    console.log(`[gateway] ${env.tlsCert ? 'https' : 'http'}://localhost:${env.port}  (store: ${db.backend()}, engine: ${env.aiEngineUrl}, sign-up: ${env.registration})`);
    if (setup) console.log(`[setup] No accounts yet. Create the administrator account with this one-time link:\n  ${setup}`);
  });
}

if (require.main === module) {
  main().catch((err) => {
    console.error(err.message || err);
    process.exit(1);
  });
}

module.exports = { createApp, main };
