import './lecture_json.mjs';
import {createRequire} from 'node:module';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const require = createRequire(resolve(process.env.STUDY_DSH_RUNTIME, 'package.json'));
const clientModule = require.resolve('@modelcontextprotocol/client').replace(/\.cjs$/, '.mjs');
const {Protocol} = await import(pathToFileURL(clientModule));
const {Agent, fetch: localFetch} = require('undici');

// The pinned MCP SDK unconditionally calls setTimeout, including for zero.
// Leave cancellation and normal startup deadlines to the SDK.
const setupTimeout = Protocol?.prototype._setupTimeout;
if (typeof setupTimeout !== 'function') throw new Error('Unsupported study console MCP SDK version');
Protocol.prototype._setupTimeout = function (id, timeout, ...rest) {
  if (timeout !== 0) return setupTimeout.call(this, id, timeout, ...rest);
};

// Disable HTTP response timers on the dashboard connection only.
const mcp = new URL(process.env.STUDY_CONSOLE_MCP_URL);
const worker = new URL('worker', mcp);
const dispatcher = new Agent({headersTimeout: 0, bodyTimeout: 0});
const fetch = globalThis.fetch;
globalThis.fetch = (input, init) => {
  const url = new URL(input?.url ?? input);
  const local = url.origin === mcp.origin && (url.pathname === mcp.pathname || url.pathname === worker.pathname);
  return local ? localFetch(input, {...init, dispatcher}) : fetch(input, init);
};
