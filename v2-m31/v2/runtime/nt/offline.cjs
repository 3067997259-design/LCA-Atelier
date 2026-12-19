'use strict';
// Defense in depth for pinned, cooperative code. This is not a sandbox for
// untrusted JavaScript. No graph-supplied code or provider is ever imported.
const { syncBuiltinESMExports } = require('node:module');
function denied() {
  const error = new Error('Atelier runs offline');
  error.code = 'ATELIER_OFFLINE';
  throw error;
}
function block(object, fields) {
  for (const key of fields) {
    if (key in object) {
      Object.defineProperty(object, key, {
        value: denied, writable: false, configurable: false
      });
    }
  }
}
const net = require('node:net');
block(net, ['connect', 'createConnection', 'createServer']);
block(net.Socket.prototype, ['connect']);
block(net.Server.prototype, ['listen']);
block(require('node:tls'), ['connect', 'createServer']);
for (const mod of ['node:http', 'node:https']) {
  block(require(mod), ['createServer', 'request', 'get']);
}
block(require('node:http2'), ['createServer', 'createSecureServer', 'connect']);
block(require('node:dgram'), ['createSocket']);
for (const mod of ['node:dns', 'node:dns/promises']) {
  const dns = require(mod);
  const names = Object.keys(dns).filter(k => /^(lookup|resolve|reverse)/.test(k));
  block(dns, names);
  block(dns.Resolver.prototype, names);
}
block(globalThis, ['WebSocket', 'fetch', 'EventSource']);
syncBuiltinESMExports();
