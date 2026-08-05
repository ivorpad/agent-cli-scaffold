# Reversing a web app into a client

No generic code here, because every site differs. This is the procedure, in the
order that worked, with the dead ends marked so nobody spends the afternoon
again.

## 1. Capture the real calls

**Do not start with network-capture tooling.** On orly, `read_network_requests`
returned analytics beacons and nothing else. The calls that mattered were
invisible to it. That is an hour gone before you have a single endpoint.

Start by patching the page. Paste this in DevTools before you do the thing you
want to capture:

```js
(() => {
  const log = [];
  window.__cap = log;
  const of = window.fetch;
  window.fetch = async (...a) => {
    const [input, init = {}] = a;
    const url = typeof input === 'string' ? input : input.url;
    const res = await of(...a);
    log.push({ kind: 'fetch', url, method: init.method || 'GET',
               headers: init.headers, body: init.body,
               status: res.status });
    return res;
  };
  const oo = XMLHttpRequest.prototype.open;
  const os = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function (m, u, ...r) {
    this.__m = m; this.__u = u; return oo.call(this, m, u, ...r);
  };
  XMLHttpRequest.prototype.send = function (b) {
    log.push({ kind: 'xhr', url: this.__u, method: this.__m, body: b });
    return os.call(this, b);
  };
  const OE = window.EventSource, OW = window.WebSocket;
  if (OE) window.EventSource = function (u, c) {
    log.push({ kind: 'sse', url: u }); return new OE(u, c);
  };
  if (OW) window.WebSocket = function (u, p) {
    log.push({ kind: 'ws', url: u }); return new OW(u, p);
  };
  console.log('capturing; read window.__cap');
})();
```

Then `copy(JSON.stringify(window.__cap, null, 2))`.

Streaming endpoints are the reason `EventSource` and `WebSocket` are in there.
orly was built for streaming that did not exist, because nobody checked which
of these fired.

A HAR export is the other reliable route, and it is the one to prefer if you
also want the credential: it is what mercadona ships as `import-har`, and it
works on any OS and browser.

## 2. Find the minimal authenticating set

Do not assume which cookie is the session. orly asserted `groot_sessionid` was,
built around it, and was wrong: alone it 401s, and dropping it entirely still
returns 200. The real pair was `orm-jwt` plus `orm-rt`.

Bisect instead. Take the full jar, drop half, re-request, keep whichever half
still authenticates, repeat:

```python
def minimal_set(jar: dict, works) -> list[str]:
    """Shrink `jar` to the smallest subset that still authenticates."""
    keep = list(jar)
    changed = True
    while changed:
        changed = False
        for name in list(keep):
            trial = [k for k in keep if k != name]
            if works({k: jar[k] for k in trial}):
                keep = trial
                changed = True
    return keep
```

`works` should make one real request and check for 200 plus a field only a
logged-in response has. A 200 on a login page is not authentication.

Run it before designing auth, not after. Every hour spent on refresh logic for
a cookie that turns out to be unused is an hour spent twice.

## 3. Probe the lifecycle

Three questions, answered by experiment:

- Does the answer stream, or do you poll for it? Check what fired in step 1.
- Does a freshly created resource exist immediately? orly crashed on a
  roughly two-second window where a POSTed question 404s before it resolves.
  If that window exists, retry the first read.
- Do responses re-issue the session? If `Set-Cookie` comes back on ordinary
  calls, the tokens rotate, and a client that ignores them goes stale.

## 4. Only now write the client

Ship the captured parameters as last-known-good rather than as constants, with
a `rediscover()` that re-reads them from the live app bundle on a stale signal.
The generated `api.py` has the retry shape already; you supply the regex that
pulls the ids out.

## Dead ends, already paid for

- Reading Chrome's cookie database from a shell call. Blocked by the permission
  classifier, correctly, and it forced credential handling into the CLI where
  it belongs. Do not retry it.
- `read_network_requests` as a capture tool. See above.
- Searching X/Twitter for prior art on agent-CLI design. Five queries, about 90
  results, roughly one relevant. Not a source for this topic.
