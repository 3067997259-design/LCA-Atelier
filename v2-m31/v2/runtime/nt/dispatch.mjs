// NodeTool is the only graph scheduler. This adapter gives it a synchronous
// per-node contract over an asynchronous pipe. Only opaque handles travel back.
import { createInterface } from 'node:readline';
import { isDeepStrictEqual } from 'node:util';
import { pathToFileURL } from 'node:url';
import { join } from 'node:path';

const moduleFile = join(process.cwd(), 'node_modules', '@nodetool-ai',
                        'execution-core', 'dist', 'index.js');
const { Graph, WorkflowRunner, withExplicitNodeFlags } =
  await import(pathToFileURL(moduleFile).href);

const lines = createInterface({input: process.stdin, terminal: false, crlfDelay: Infinity});
const reader = lines[Symbol.asyncIterator]();
const send = value => process.stdout.write(JSON.stringify(value) + '\n');
async function receive() {
  const {done, value} = await reader.next();
  if (done || value.length > 2 ** 20) throw new Error('closed');
  return JSON.parse(value);
}
function check(condition) {
  if (!condition) throw new Error('contract');
}

function hydrate(job) {
  const graph = Graph.fromDict(job.graph, {
    skipErrors: false, validateNodeType: type => Object.hasOwn(job.types, type)
  });
  graph.validate();
  check(graph.topologicalSort().flat().length === graph.nodes.length);
  // Only fixed, single-shot data actors are exposed. Never deserialize control,
  // bypass, retry, streaming, script or trigger flags.
  const executable = withExplicitNodeFlags(graph);
  const nodes = executable.nodes.map(node => {
    const {properties, is_streaming_input, is_streaming_output, is_controlled,
           is_join_node, retry_safe, ...rest} = node;
    for (const flag of [is_streaming_input, is_streaming_output, is_controlled,
                        is_join_node, retry_safe]) check(flag === false);
    return {...rest, data: properties};
  });
  const loaded = {nodes, edges: executable.edges};
  check(isDeepStrictEqual(loaded, job.graph));
  send({event: 'loaded', graph: loaded});
  return executable;
}

async function start() {
  const job = await receive();
  const graph = hydrate(job);
  if (job.mode === 'verify') {
    send({event: 'done', status: 'verified'});
    return;
  }
  check(job.mode === 'run');
  const runner = new WorkflowRunner(job.job_id, {
    strict: true,
    resolveExecutor(node) {
      const base = job.types[node.type];
      const {inputs, outputs} = base.instances && Object.hasOwn(base.instances, node.id)
        ? base.instances[node.id] : base;
      return {
        async process(properties) {
          const values = Object.fromEntries(
            inputs.filter(p => Object.hasOwn(properties, p)).map(p => [p, properties[p]])
          );
          send({event: 'call', id: node.id, type: node.type, inputs: values});
          // read() calls are queued in emission order. Python answers in that
          // same order, including when several independent actors become ready.
          const reply = await receive();
          check(reply.id === node.id);
          check(isDeepStrictEqual(Object.keys(reply.outputs).sort(), [...outputs].sort()));
          return reply.outputs;
        }
      };
    }
  });
  const result = await runner.run({
    job_id: job.job_id, workflow_id: job.workflow_id
  }, graph);
  const events = result.messages
    .filter(m => m.type === 'job_update' || m.type === 'node_update')
    .map(m => ({type: m.type, id: m.node_id || '', status: m.status}));
  send({event: 'done', status: result.status, result: result.outputs, events});
}
try {
  await start();
} catch {
  // Keep diagnostics free of request text, keys, machine paths and stack data.
  send({event: 'error'});
  process.exitCode = 1;
} finally {
  lines.close();
  process.stdin.unref();
}
