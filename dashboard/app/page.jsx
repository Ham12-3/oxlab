"use client";
import { useEffect, useState } from "react";
import { collectFindings } from "./findings.mjs";
import Findings from "./Findings";

async function request(path, body) {
  const response = await fetch("/v1/" + path, {
    method: body ? "POST" : "GET",
    cache: "no-store",
    ...(body && {
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(
      typeof data.detail === "string"
        ? data.detail
        : "Request failed (" + response.status + ")",
    );
  }
  return response.status === 204 ? null : response.json();
}

function RouteLabel({ network }) {
  return (
    <small>
      Docker route {network.route.toUpperCase()} · Private IP{" "}
      {network.container_ip} ·{" "}
      {network.upstream
        ? "Configured SOCKS5 proxy"
        : "Host internet connection"}
      {network.observed_ip && " · IPv4 seen by ipify: " + network.observed_ip}
    </small>
  );
}

export default function WebSearch() {
  const [account, setAccount] = useState(null);
  const [ready, setReady] = useState(false);
  const [route, setRoute] = useState("a");
  const [network, setNetwork] = useState(null);
  const [phrase, setPhrase] = useState("");
  const [publicIp, setPublicIp] = useState(null);
  const [results, setResults] = useState(null);
  const [page, setPage] = useState(null);
  const [autoRead, setAutoRead] = useState(true);
  const [alternate, setAlternate] = useState(false);
  const [sources, setSources] = useState([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  useEffect(() => {
    request("auth/me")
      .then(setAccount)
      .catch(() => {})
      .finally(() => setReady(true));
  }, []);
  useEffect(() => {
    let active = true;
    if (account) {
      request("web/status?route=" + route)
        .then((value) => {
          if (active) setNetwork(value);
        })
        .catch((e) => {
          if (active) setError(e.message);
        });
    }
    return () => {
      active = false;
    };
  }, [account, route]);
  async function act(action, fn) {
    setError("");
    setBusy(action);
    try {
      await fn();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy("");
    }
  }
  async function search(event) {
    event.preventDefault();
    setPage(null);
    setResults(null);
    setSources([]);
    await act("search", async () => {
      const data = await request("web/search", {
        phrase: phrase.trim(),
        route,
        alternate,
      });
      setResults({ ...data, phrase: phrase.trim(), autoRead, alternate });
      if (autoRead && data.hits.length) {
        setBusy("reading");
        await collectFindings(
          phrase,
          data.hits,
          (hit) => request("web/scrape", { selection: hit.selection }),
          setSources,
        );
      }
    });
  }
  return (
    <main className="web-workspace">
      <header>
        <div className="brand">
          <i aria-hidden="true">≋</i> Relay
        </div>
        <nav>
          <a href="/catalog">Bookstore demo</a>
        </nav>
        {account && (
          <button
            className="quiet"
            disabled={!!busy}
            onClick={() =>
              act("logout", async () => {
                await request("auth/logout", {});
                setAccount(null);
                setSources([]);
                setResults(null);
                setNetwork(null);
                setPage(null);
                setPhrase("");
                setPublicIp(null);
              })
            }
          >
            Sign out
          </button>
        )}
      </header>
      {error && <p role="alert">{error}</p>}
      {!ready ? (
        <p>Loading workspace…</p>
      ) : !account ? (
        <section className="login">
          <div className="poster">
            <h1>Search the web.</h1>
            <p>
              Search by keyword and read findings from several pages together.
            </p>
          </div>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              const credentials = Object.fromEntries(
                new FormData(event.currentTarget),
              );
              act("login", async () =>
                setAccount(await request("auth/login", credentials)),
              );
            }}
          >
            <h2>Sign in to Relay</h2>
            <label>
              Email
              <input
                name="email"
                type="email"
                autoComplete="username"
                required
              />
            </label>
            <label>
              Password
              <input
                name="password"
                type="password"
                autoComplete="current-password"
                required
              />
            </label>
            <button disabled={!!busy}>Sign in</button>
          </form>
        </section>
      ) : (
        <>
          <section className="heading">
            <div>
              <h1>Search the web.</h1>
              <p>
                Search for a phrase to see what relevant pages say, with a link
                to each source.
              </p>
            </div>
          </section>
          <form className="search-box" onSubmit={search}>
            <div className="search-inputs">
              <label>
                Search phrase
                <input
                  type="search"
                  required
                  maxLength={300}
                  value={phrase}
                  onChange={(e) => setPhrase(e.target.value)}
                  placeholder="e.g. how tidal energy works"
                />
              </label>
              <label>
                Docker route
                <select
                  value={route}
                  disabled={!!busy}
                  onChange={(e) => {
                    if (e.target.value === route) return;
                    setRoute(e.target.value);
                    setNetwork(null);
                    setPublicIp(null);
                    setError("");
                  }}
                >
                  <option value="a">Route A</option>
                  <option value="b">Route B</option>
                </select>
              </label>
              <button
                disabled={
                  !!busy ||
                  !phrase.trim() ||
                  network?.search_configured === false
                }
              >
                {busy === "search"
                  ? "Searching…"
                  : busy === "reading"
                    ? "Reading pages…"
                    : "Search web"}
              </button>
            </div>
            <label className="check">
              <input
                type="checkbox"
                checked={autoRead}
                disabled={!!busy}
                onChange={(e) => setAutoRead(e.target.checked)}
              />{" "}
              Read up to 3 relevant pages together
            </label>
            <label className="check">
              <input
                type="checkbox"
                checked={alternate}
                disabled={!!busy}
                onChange={(e) => {
                  setAlternate(e.target.checked);
                  setPublicIp(null);
                }}
              />
              Alternate A and B for page reads (requires two different public
              IPs)
            </label>
            {network && (
              <div className="route-line">
                <RouteLabel network={network} />
                <button
                  type="button"
                  className="quiet"
                  disabled={!!busy}
                  onClick={() =>
                    act("ip", async () => {
                      setPublicIp(null);
                      if (alternate) {
                        const [a, b] = await Promise.all(
                          ["a", "b"].map((r) =>
                            request("web/public-ip?ipv4=true&route=" + r, {}),
                          ),
                        );
                        setPublicIp({ pair: true, a: a.ip, b: b.ip });
                      } else {
                        setPublicIp(
                          await request("web/public-ip?route=" + route, {}),
                        );
                      }
                    })
                  }
                >
                  {busy === "ip"
                    ? "Checking…"
                    : alternate
                      ? "Check both public IPs"
                      : "Check public IP"}
                </button>
                {publicIp && (
                  <small role="status">
                    {publicIp.pair
                      ? `A · ${publicIp.a} / B · ${publicIp.b} — ${publicIp.a === publicIp.b ? "shared public IP" : "distinct public IPs"}`
                      : "Public IP seen by ipify · " + publicIp.ip}
                  </small>
                )}
              </div>
            )}
            {network && (
              <small>
                Search provider ·{" "}
                {network.provider === "Mwmbl"
                  ? "Mwmbl, with Exa for weak or empty matches"
                  : network.provider}
              </small>
            )}
          </form>
          {results && (
            <section className="web-results">
              <h2>Results for “{results.phrase}”</h2>
              <p>
                Results from{" "}
                {results.network.provider === "Mwmbl" ? (
                  <a href="https://mwmbl.org/" target="_blank" rel="noreferrer">
                    Mwmbl
                  </a>
                ) : (
                  results.network.provider
                )}
              </p>
              <RouteLabel network={results.network} />
              {results.alternate && (
                <p>Page reads alternate between verified routes A and B.</p>
              )}
              {!results.hits.length && (
                <p>
                  {results.network.provider} returned no eligible HTTPS links.
                  Try another phrase.
                </p>
              )}
              {results.autoRead && results.hits.length > 0 && (
                <Findings sources={sources} reading={busy === "reading"} />
              )}
              {results.hits.map((hit) => (
                <article key={hit.selection}>
                  <small>{new URL(hit.url).hostname}</small>
                  <h3>
                    <a href={hit.url} target="_blank" rel="noreferrer">
                      {hit.title}
                    </a>
                  </h3>
                  {hit.snippet && <p>{hit.snippet}</p>}
                  <button
                    className="quiet"
                    disabled={!!busy}
                    onClick={() =>
                      act(hit.selection, async () => {
                        setPage(null);
                        const saved = sources.find(
                          (source) => source.hit.selection === hit.selection,
                        )?.page;
                        const data =
                          saved ||
                          (await request("web/scrape", {
                            selection: hit.selection,
                          }));
                        setPage({ ...data, selection: hit.selection });
                      })
                    }
                  >
                    {busy === hit.selection
                      ? "Reading page…"
                      : sources.some(
                            (source) =>
                              source.hit.selection === hit.selection &&
                              source.page,
                          )
                        ? "View full extract"
                        : "Scrape this page"}
                  </button>
                  {page?.selection === hit.selection && (
                    <section className="extraction" aria-live="polite">
                      <h3>
                        {page.text_source === "description"
                          ? "Site-provided page description"
                          : page.text_source === "rendered"
                            ? "Browser-rendered page text"
                            : "Extracted page text"}
                      </h3>
                      <a href={page.url} target="_blank" rel="noreferrer">
                        {page.title || page.url}
                      </a>
                      <small>
                        {page.total_characters > page.text.length
                          ? "Showing the first " +
                            page.text.length.toLocaleString() +
                            " of "
                          : ""}
                        {page.total_characters.toLocaleString()} characters
                      </small>
                      <p className="page-text">{page.text}</p>
                      <RouteLabel network={page.network} />
                      <small>
                        Fetched {new Date(page.fetched_at).toLocaleString()}
                      </small>
                    </section>
                  )}
                </article>
              ))}
            </section>
          )}
        </>
      )}
    </main>
  );
}
