import { spawn } from 'node:child_process';
import { createHash, X509Certificate } from 'node:crypto';
import { once } from 'node:events';
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { isAbsolute, join, relative, resolve } from 'node:path';
import { connect } from 'node:tls';
import { setTimeout as sleep } from 'node:timers/promises';

const [browserExecutable, rawOrigin, caFile, passwordFile, mode, outputFile] = process.argv.slice(2);
const origin = new URL(rawOrigin);
if (origin.protocol !== 'https:' || origin.hostname !== 'localhost' || origin.href !== origin.origin + '/') {
  throw new Error('This probe requires a dedicated https://localhost:<port> origin');
}
if (!['fixture', 'qwen'].includes(mode) || !outputFile) throw new Error('Select fixture or qwen and an evidence path');

const query = 'Giải thích Điều 644 BLDS 2015. Người thuộc diện thừa kế không phụ thuộc nội dung di chúc được hưởng tối thiểu bao nhiêu phần của suất theo pháp luật? Trả lời trong tối đa 3 câu và nêu điều luật.';
const chatPath = '/api/v1/chat';
const sourcePath = '/api/v1/corpus/articles/BLDS2015_D644';
const expectedCitation = 'BLDS2015_D644';
const evidence = { mode, origin: origin.origin, query };

function check(condition, message) {
  if (!condition) throw new Error(message);
}

async function waitFor(callback, description, timeoutMs = 20_000) {
  const deadline = performance.now() + timeoutMs;
  while (performance.now() < deadline) {
    const result = await callback();
    if (result) return result;
    await sleep(100);
  }
  throw new Error('Timed out waiting for ' + description);
}

async function getVerifiedLeafPin() {
  const socket = connect({
    host: origin.hostname, port: Number(origin.port || 443),
    servername: origin.hostname, ca: await readFile(caFile),
  });
  try {
    await once(socket, 'secureConnect');
    check(socket.authorized, 'Fixture CA or hostname validation failed');
    const certificate = new X509Certificate(socket.getPeerCertificate().raw);
    const key = certificate.publicKey.export({ format: 'der', type: 'spki' });
    return createHash('sha256').update(key).digest('base64');
  } finally {
    socket.destroy();
  }
}

class DevTools {
  sequence = 0;
  pending = new Map();
  failures = [];
  events = [];

  constructor(websocket) {
    this.websocket = websocket;
    websocket.addEventListener('message', ({ data }) => this.onMessage(JSON.parse(data)));
  }

  command(method, params = {}) {
    const id = ++this.sequence;
    return new Promise((success, failure) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        failure(new Error('DevTools command timed out: ' + method));
      }, 12_000);
      this.pending.set(id, (message) => {
        clearTimeout(timer);
        if (message.error) failure(new Error(method + ': ' + message.error.message));
        else success(message.result);
      });
      this.websocket.send(JSON.stringify({ id, method, params }));
    });
  }

  onMessage(message) {
    if (message.id) {
      this.pending.get(message.id)?.(message);
      this.pending.delete(message.id);
      return;
    }
    if (message.method === 'Runtime.exceptionThrown') {
      this.failures.push(message.params.exceptionDetails.text);
    }
    const method = message.method;
    if ([
      'Network.requestWillBeSent', 'Network.responseReceived', 'Network.dataReceived',
      'Network.loadingFinished', 'Network.loadingFailed',
    ].includes(method)) {
      const { requestId, timestamp, request, response, dataLength, errorText } = message.params;
      this.events.push({
        method, requestId, timestamp, url: request?.url || response?.url,
        httpMethod: request?.method, status: response?.status, mimeType: response?.mimeType,
        dataLength, errorText,
      });
    }
    if (method === 'Fetch.requestPaused') {
      this.command('Fetch.continueRequest', { requestId: message.params.requestId })
        .catch(() => this.failures.push('Fetch.continueRequest'));
    }
    if (method === 'Fetch.authRequired') {
      const { requestId, authChallenge } = message.params;
      const isDemo = authChallenge.origin === origin.origin && authChallenge.source === 'Server';
      const authChallengeResponse = isDemo
        ? { response: 'ProvideCredentials', username: 'ops-demo', password: this.password }
        : { response: 'CancelAuth' };
      this.command('Fetch.continueWithAuth', { requestId, authChallengeResponse })
        .catch(() => this.failures.push('Fetch.continueWithAuth'));
    }
  }

  async evaluate(expression) {
    const result = await this.command('Runtime.evaluate', { expression, returnByValue: true });
    if (result.exceptionDetails) throw new Error('Browser assertion expression failed');
    return result.result.value;
  }
}

async function openDevTools(profile, pin) {
  const browser = spawn(browserExecutable, [
    '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
    '--disable-background-networking', '--disable-sync', '--no-proxy-server',
    '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost',
    '--ignore-certificate-errors-spki-list=' + pin,
    '--remote-debugging-port=0', '--user-data-dir=' + profile, 'about:blank',
  ], { stdio: 'ignore', windowsHide: true });
  let spawnError;
  browser.on('error', (error) => { spawnError = error.message; });
  try {
    const port = await waitFor(async () => {
      if (spawnError || browser.exitCode !== null) {
        throw new Error(spawnError || 'Headless browser exited ' + browser.exitCode);
      }
      try {
        const text = await readFile(join(profile, 'DevToolsActivePort'), 'utf8');
        return Number(text.split(/\r?\n/)[0]);
      } catch (error) {
        if (!['ENOENT', 'EPERM', 'EACCES', 'EBUSY'].includes(error.code)) throw error;
        return 0;
      }
    }, 'DevTools port', 30_000);
    const debuggerBase = 'http://127.0.0.1:' + port;
    const browserVersion = await (await fetch(debuggerBase + '/json/version')).json();
    const targets = await (await fetch(debuggerBase + '/json/list')).json();
    const target = targets.find(({ type }) => type === 'page');
    check(target, 'Browser has no page target');
    const websocket = new WebSocket(target.webSocketDebuggerUrl);
    await once(websocket, 'open');
    evidence.browser = browserVersion.Browser;
    return { browser, client: new DevTools(websocket) };
  } catch (error) {
    browser.kill();
    throw error;
  }
}

const composer = 'textarea[aria-label="Nhập câu hỏi pháp luật hoặc bài tập tình huống"]';
const submit = 'button[aria-label="Gửi câu hỏi và giải đề"]';
const sourceButton = 'Array.from(document.querySelectorAll("button")).find((button) => /BLDS2015\\s*•\\s*Điều 644\\b/.test(button.textContent))';
const bodyHasQuestion = 'document.body.innerText.includes(' + JSON.stringify(query) + ')';
const bodyHasAnswer = '/hai phần ba|2\\s*\\/\\s*3|⅔/i.test(document.body.innerText)';
const hasTranscript = bodyHasQuestion + ' && ' + bodyHasAnswer + ' && !!(' + sourceButton + ')';

function observeChatStream() {
  const fetchResponse = window.fetch.bind(window);
  window.fetch = async (...args) => {
    const started = performance.now();
    const response = await fetchResponse(...args);
    const path = new URL(response.url).pathname;
    if (path !== '/api/v1/chat' || args[1]?.method !== 'POST' || !response.body) return response;
    const sample = { started, text: '', ended: false };
    window.opsDemoStream = sample;
    const reader = response.clone().body.getReader();
    const decoder = new TextDecoder();
    void (async () => {
      try {
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          sample.first ||= performance.now();
          sample.text += decoder.decode(value, { stream: true });
        }
        sample.text += decoder.decode();
      } catch (error) {
        sample.error = error.message;
      } finally {
        sample.ended = performance.now();
      }
    })();
    return response;
  };
}

async function run(client) {
  client.password = (await readFile(passwordFile, 'utf8')).trim();
  await client.command('Runtime.enable');
  await client.command('Network.enable', { maxTotalBufferSize: 10_000_000, maxResourceBufferSize: 2_000_000 });
  await client.command('Page.enable');
  await client.command('Page.addScriptToEvaluateOnNewDocument', { source: '(' + observeChatStream.toString() + ')()' });
  await client.command('Fetch.enable', {
    handleAuthRequests: true,
    patterns: [{ urlPattern: origin.origin + '/*', requestStage: 'Request' }],
  });
  await client.command('Emulation.setDeviceMetricsOverride', {
    width: 1440, height: 900, deviceScaleFactor: 1, mobile: false,
  });
  await client.command('Page.navigate', { url: origin.origin + '/' });
  await waitFor(() => client.evaluate('!!document.querySelector(' + JSON.stringify(composer) + ')'), 'desktop composer', 40_000);
  evidence.desktop = await client.evaluate('({ width: innerWidth, height: innerHeight, title: document.title })');
  await client.evaluate('document.querySelector(' + JSON.stringify(composer) + ').focus()');
  await client.command('Input.insertText', { text: query });
  await waitFor(() => client.evaluate('!document.querySelector(' + JSON.stringify(submit) + ').disabled'), 'enabled send');
  await client.evaluate('document.querySelector(' + JSON.stringify(submit) + ').click()');

  const response = await waitFor(async () => {
    await client.evaluate('document.readyState');
    return client.events.find(({ method, url }) => method === 'Network.responseReceived' && url === origin.origin + chatPath);
  }, 'chat response', 50_000);
  check(response.status === 200 && response.mimeType === 'text/event-stream', 'SSE HTTP response invalid');
  const measured = await waitFor(() => client.evaluate('window.opsDemoStream?.ended && window.opsDemoStream'),
    'SSE completion', mode === 'qwen' ? 220_000 : 25_000);
  check(measured.first && !measured.error, 'Browser SSE stream could not be read');
  const stream = measured.text;
  const lines = stream.split(/\r?\n/).filter((line) => line.startsWith('data: ')).map((line) => line.slice(6));
  const events = lines.filter((line) => line !== '[DONE]').map((line) => JSON.parse(line));
  const telemetry = events.find(({ type }) => type === 'telemetry')?.data;
  const answer = events.find(({ type }) => type === 'answer')?.content;
  evidence.sse = {
    httpStatus: response.status, mimeType: response.mimeType,
    firstDataMs: Math.round(measured.first - measured.started),
    durationMs: Math.round(measured.ended - measured.started),
    done: lines.at(-1) === '[DONE]', telemetry, answer, events,
  };
  check(evidence.sse.done && events[0]?.type === 'provenance', 'SSE provenance or terminal [DONE] missing');
  check(!events.some(({ type }) => type === 'error'), 'SSE included an error response');
  check(telemetry?.answer_source === 'llm' && telemetry?.raw_llm_used, 'Expected an answer from the configured model');
  check(/hai phần ba|2\s*\/\s*3|⅔/i.test(answer), 'Answer did not state the expected share');
  check(JSON.stringify(events[0]).includes(expectedCitation), 'Retrieved Article 644 is missing');
  await waitFor(() => client.evaluate(hasTranscript), 'rendered answer and citation');

  await client.evaluate('(' + sourceButton + ').click()');
  const source = await waitFor(async () => {
    await client.evaluate('document.readyState');
    return client.events.find(({ method, url }) => method === 'Network.responseReceived' &&
      url?.startsWith(origin.origin + sourcePath));
  }, 'Article 644 document response');
  check(source.status === 200, 'Article 644 source HTTP ' + source.status);
  await waitFor(() => client.evaluate('!!document.querySelector(\'[aria-label="Đóng ngăn đối chiếu điều luật"]\')'), 'article drawer');
  evidence.source = { articleId: expectedCitation, status: source.status, drawer: true };

  const stored = '(JSON.parse(localStorage.getItem("vietlaw_cloud_v2_sessions") || "[]"))' +
    '.some(({ messages }) => messages.some((m) => m.role === "user" && m.content === ' + JSON.stringify(query) +
    ') && messages.some((m) => m.role === "assistant" && /hai phần ba|2\\s*\\/\\s*3|⅔/i.test(m.answer)))';
  await waitFor(() => client.evaluate(stored), 'completed turn in browser storage');
  evidence.savedHistory = true;

  async function reloadAndSeeTranscript(viewport) {
    const oldTimeOrigin = await client.evaluate('performance.timeOrigin');
    await client.command('Page.reload', { ignoreCache: true });
    await waitFor(async () => {
      try {
        return await client.evaluate('performance.timeOrigin !== ' + oldTimeOrigin + ' && !!document.body && ' + hasTranscript);
      } catch (error) {
        if (/context|navigat/i.test(error.message)) return false;
        throw error;
      }
    }, viewport + ' reload');
  }

  await reloadAndSeeTranscript('desktop');
  evidence.desktop.reloadHistory = true;
  await client.command('Emulation.setDeviceMetricsOverride', {
    width: 390, height: 844, deviceScaleFactor: 2, mobile: true,
  });
  await client.command('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 1 });
  await reloadAndSeeTranscript('mobile');
  evidence.mobile = await client.evaluate('({ width: innerWidth, height: innerHeight, scrollWidth: document.documentElement.scrollWidth, touchPoints: navigator.maxTouchPoints })');
  check(evidence.mobile.width === 390 && evidence.mobile.scrollWidth <= 391 && evidence.mobile.touchPoints > 0, 'Mobile layout overflow or emulation inactive');
  evidence.mobile.reloadHistory = true;
  const turns = new Set(client.events.filter(({ method, url, httpMethod }) =>
    method === 'Network.requestWillBeSent' && url === origin.origin + chatPath && httpMethod === 'POST')
    .map(({ requestId }) => requestId));
  evidence.chatRequests = turns.size;
  check(turns.size === 1, 'Reload unexpectedly generated another model request');
  check(client.failures.length === 0, 'Browser page raised an unhandled exception');
}

const tempRoot = resolve(tmpdir());
const profile = await mkdtemp(join(tempRoot, 'vietlaw-demo-edge-'));
let session;
try {
  session = await openDevTools(profile, await getVerifiedLeafPin());
  await run(session.client);
  evidence.pass = true;
} catch (error) {
  evidence.pass = false;
  evidence.failure = error.message;
  process.exitCode = 1;
} finally {
  evidence.pageExceptions = session?.client.failures || [];
  if (session) {
    try { await session.client.command('Browser.close'); } catch { session.browser.kill(); }
    session.client.websocket.close();
  }
  const pathInTemp = relative(tempRoot, profile);
  check(pathInTemp.startsWith('vietlaw-demo-edge-') && !isAbsolute(pathInTemp), 'Browser profile cleanup path is invalid');
  try { await rm(profile, { recursive: true, force: true, maxRetries: 3, retryDelay: 300 }); } catch (error) {
    evidence.profileCleanup = error.code;
  }
  await writeFile(outputFile, JSON.stringify(evidence, null, 2) + '\n', 'utf8');
  console.log(JSON.stringify({ pass: evidence.pass, mode, browser: evidence.browser, chatRequests: evidence.chatRequests,
    desktop: evidence.desktop, mobile: evidence.mobile, source: evidence.source, failure: evidence.failure }));
}
