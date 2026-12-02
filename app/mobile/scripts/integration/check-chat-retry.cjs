// Automatic chat retries: one resend after a timeout or lost reply, answer_pending collected with bounded backoff, never after a cancel. Run: node scripts/integration/check-chat-retry.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');
// Transpile only the pure service modules to plain .js files in the git-ignored .cache folder, then require them; never import native Expo modules.
const servicesDir = path.resolve(__dirname, '../../services');
const compiledDir = path.resolve(__dirname, '../../.cache/check-chat-retry');
fs.rmSync(compiledDir, { recursive: true, force: true });
fs.mkdirSync(compiledDir, { recursive: true });
function compile(name) {
  const output = path.join(compiledDir, name + '.js');
  if (fs.existsSync(output)) return output;
  const source = fs.readFileSync(path.join(servicesDir, name + '.ts'), 'utf8');
  fs.writeFileSync(output, ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText);
  // Sibling service modules it imports are transpiled next to it, so require resolves them
  for (const imported of ts.preProcessFile(source).importedFiles) {
    if (imported.fileName.startsWith('./')) compile(imported.fileName.slice(2));
  }
  return output;
}
function load(name) {
  return require(compile(name));
}

const { planRetry, askWithRetries, waitFor, startRetries, PENDING_TOTAL_MS } = load('chatRetry');
const { sendChat, ChatError, retryAfterMs } = load('chatApi');
const base = 'https://api.example.test';
const conversation = '3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34';
const message = '8d0c5a8e-2f4b-4c1a-9e3d-7b6a5f4e3d2c';
const noJitter = () => 0;
const pending = retryAfter => new ChatError(503, 'x', 'answer_pending', retryAfter);
const timedOut = () => new ChatError(504, 'x');
const lost = () => new ChatError(503, 'x', 'unconfirmed');
const sum = values => values.reduce((total, value) => total + value, 0);

// The delays planRetry gives for the same error until it gives up
function delays(error) {
  const found = [];
  let state = startRetries();
  for (let plan = planRetry(error, state, noJitter); plan; plan = planRetry(error, state, noJitter)) { found.push(plan.delayMs); state = plan.state; }
  return found;
}
// An instant wait that records each delay
function instantWait() { const waited = []; return { waited, wait: async ms => { waited.push(ms); } }; }
// A send that fails with the given errors in turn, then answers
function scripted(errors) { const sent = []; return { sent, send: async () => { sent.push(1); if (errors.length) throw errors.shift(); return 'answer'; } }; }
// A fake core-service that records each body and answers in turn; the last answer repeats
function core(...responses) {
  const bodies = [];
  const transport = async (_url, options) => { bodies.push(JSON.parse(options.body)); const next = responses.length > 1 ? responses.shift() : responses[0]; return next(); };
  return { bodies, transport };
}
const json = (body, status = 200, headers = {}) => () => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json', ...headers } });

(async () => {
  // planRetry: a timeout or lost reply is asked again once, after 1-2s
  for (const error of [timedOut(), lost()]) {
    const first = planRetry(error, startRetries(), noJitter);
    assert.equal(first.delayMs, 1000);
    assert.equal(planRetry(error, first.state, noJitter), null);
    assert.equal(planRetry(error, startRetries(), () => 0.999).delayMs, 1999);
  }

  // answer_pending honours Retry-After, doubles up to 8s and stops at 45s in total
  const withRetryAfter = delays(pending(2000));
  assert.deepEqual(withRetryAfter, [2000, 2000, 4000, 8000, 8000, 8000, 8000, 5000]);
  assert.equal(sum(withRetryAfter), PENDING_TOTAL_MS);
  const withoutRetryAfter = delays(pending(undefined));
  assert.deepEqual(withoutRetryAfter.slice(0, 5), [1000, 2000, 4000, 8000, 8000]);
  assert.equal(sum(withoutRetryAfter), PENDING_TOTAL_MS);
  assert.equal(planRetry(pending(60000), startRetries(), noJitter).delayMs, 10000);

  // Everything else is shown to the citizen at once
  for (const error of [400, 401, 403, 404, 413, 429, 502].map(status => new ChatError(status, 'x')).concat(
    new ChatError(503, 'x', 'chat_unavailable'), new ChatError(503, 'x', 'chat_busy'), new ChatError(503, 'x'), new Error('x'), null,
  )) assert.equal(planRetry(error, startRetries(), noJitter), null);

  const signal = new AbortController().signal;
  const always = () => true;

  // askWithRetries: a timeout then an answer is two sends
  let script = scripted([timedOut()]);
  let waits = instantWait();
  assert.equal(await askWithRetries(script.send, signal, always, waits.wait, noJitter), 'answer');
  assert.equal(script.sent.length, 2);
  assert.deepEqual(waits.waited, [1000]);

  // Two timeouts: the second is shown after two sends
  script = scripted([timedOut(), timedOut()]);
  await assert.rejects(askWithRetries(script.send, signal, always, instantWait().wait, noJitter), e => e.status === 504);
  assert.equal(script.sent.length, 2);

  // A lost reply, then an answer still being made three times, then the answer
  script = scripted([lost(), pending(), pending(), pending()]);
  waits = instantWait();
  assert.equal(await askWithRetries(script.send, signal, always, waits.wait, noJitter), 'answer');
  assert.equal(script.sent.length, 5);
  assert.deepEqual(waits.waited, [1000, 1000, 2000, 4000]);

  // An answer that never comes stops at the 45s budget with answer_pending
  script = scripted(Array.from({ length: 100 }, () => pending(2000)));
  waits = instantWait();
  await assert.rejects(askWithRetries(script.send, signal, always, waits.wait, noJitter), e => e.code === 'answer_pending');
  assert.equal(sum(waits.waited), PENDING_TOTAL_MS);
  assert.equal(script.sent.length, waits.waited.length + 1);

  // A cancel during the wait sends nothing more and gives no answer
  let controller = new AbortController();
  script = scripted([timedOut()]);
  assert.equal(await askWithRetries(script.send, controller.signal, always, async () => { controller.abort(); }, noJitter), undefined);
  assert.equal(script.sent.length, 1);

  // A request replaced by New Chat or logout is dropped at once
  script = scripted([timedOut()]);
  waits = instantWait();
  assert.equal(await askWithRetries(script.send, signal, () => false, waits.wait, noJitter), undefined);
  assert.equal(script.sent.length, 1);
  assert.deepEqual(waits.waited, []);

  // waitFor ends at once on a cancelled request, even mid-wait on a long timer
  const started = Date.now();
  controller = new AbortController(); controller.abort();
  await waitFor(10000, controller.signal);
  controller = new AbortController();
  setTimeout(() => controller.abort(), 20);
  await waitFor(10000, controller.signal);
  assert.ok(Date.now() - started < 2000);

  // retryAfterMs reads whole seconds only
  assert.equal(retryAfterMs('2'), 2000);
  assert.equal(retryAfterMs(' 2 '), 2000);
  for (const value of ['abc', null, '', '2.5', '-1', '99999', '1e3']) assert.equal(retryAfterMs(value), undefined);

  // A lost connection is 'unconfirmed', so it is asked again
  await assert.rejects(sendChat(base, 'access', 'Question', signal, async () => { throw new Error('private transport'); }, conversation, message), e => e instanceof ChatError && e.status === 503 && e.code === 'unconfirmed');

  // answer_pending carries Retry-After through the bounded request
  let fake = core(json({ error: 'x', code: 'answer_pending' }, 503, { 'Retry-After': '2' }));
  await assert.rejects(sendChat(base, 'access', 'Question', signal, fake.transport, conversation, message), e => e.code === 'answer_pending' && e.retryAfterMs === 2000);

  // sendChat itself never retries: a 504 is one transport call
  fake = core(json({ error: 'x', code: 'chat_timeout' }, 504));
  await assert.rejects(sendChat(base, 'access', 'Question', signal, fake.transport, conversation, message), e => e.status === 504);
  assert.equal(fake.bodies.length, 1);

  // The screen's resend after a 504 sends the same message and IDs, and gets the answer
  fake = core(json({ error: 'x', code: 'chat_timeout' }, 504), json({ answer: 'Synthetic answer', sources: [], conversation_id: conversation }));
  const reply = await askWithRetries(() => sendChat(base, 'access', 'Question', signal, fake.transport, conversation, message), signal, always, instantWait().wait, noJitter);
  assert.equal(reply.answer, 'Synthetic answer');
  assert.equal(fake.bodies.length, 2);
  assert.deepEqual(fake.bodies[0], { message: 'Question', conversation_id: conversation, message_id: message });
  assert.deepEqual(fake.bodies[1], fake.bodies[0]);

  console.log('PASS: mobile chat resends once after a timeout or lost reply with the same IDs, collects answer_pending with Retry-After and doubling backoff within 45s, never retries after a cancel, logout or another error; sendChat itself never retries.');
})().catch(e => { console.error(e); process.exitCode = 1; });
