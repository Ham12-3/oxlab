"use client";
import { useEffect, useState } from "react";

async function request(path, { key, method, body } = {}) {
  const response = await fetch("/v1/" + path, {
    method: method || "GET",
    cache: "no-store",
    headers: {
      "Content-Type": "application/json",
      ...(key ? { "X-API-Key": key } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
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

export default function Workspace() {
  const [account, setAccount] = useState(null);
  const [ready, setReady] = useState(false);
  const [key, setKey] = useState("");
  const [keys, setKeys] = useState([]);
  const [jobs, setJobs] = useState([]);
  const [credits, setCredits] = useState(null);
  const [selected, select] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [poll, refresh] = useState(0);
  const [render, setRender] = useState(false);
  const [parser, setParser] = useState("catalog");
  const [copilot, enableCopilot] = useState(false);
  useEffect(() => {
    request("auth/me")
      .then(setAccount)
      .catch(() => {})
      .finally(() => setReady(true));
  }, []);
  useEffect(() => {
    let active = true;
    if (account)
      request("keys")
        .then((data) => {
          if (active) setKeys(data);
        })
        .catch((e) => {
          if (active) setError(e.message);
        });
    return () => {
      active = false;
    };
  }, [account, poll]);
  useEffect(() => {
    let active = true,
      timer;
    if (key && account) {
      const update = async () => {
        try {
          const [recent, balance] = await Promise.all([
            request("jobs", { key }),
            request("credits", { key }),
          ]);
          if (!active) return;
          setJobs(recent);
          setCredits(balance);
          if (recent.some((j) => j.status === "queued"))
            timer = setTimeout(update, 3500);
        } catch (e) {
          if (active) setError(e.message);
        }
      };
      update();
    }
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [account, key, poll]);
  async function act(fn) {
    setError("");
    setBusy(true);
    try {
      await fn();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  async function activate(value) {
    const available = await request("parsers", { key: value });
    setKey(value);
    enableCopilot(available.copilot);
    setParser("catalog");
    refresh((v) => v + 1);
  }
  const current = jobs.find((j) => j.id === selected) || jobs[0];
  return (
    <main>
      <header>
        <div className="brand">
          <i aria-hidden="true">≋</i> Relay
        </div>
        <span>Scrape workspace</span>
        {account && (
          <button
            className="quiet"
            onClick={() =>
              act(async () => {
                await request("auth/logout", { method: "POST" });
                setAccount(null);
                setKey("");
                setJobs([]);
                setKeys([]);
                setCredits(null);
                select(null);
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
            <div className="spines" aria-hidden="true">
              <b />
              <b />
              <b />
              <b />
              <b />
            </div>
            <h1>
              The bookstore
              <br />
              workspace.
            </h1>
            <p>Collect book titles and prices from the Relay test catalog.</p>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const f = new FormData(e.currentTarget);
              act(async () =>
                setAccount(
                  await request("auth/login", {
                    method: "POST",
                    body: Object.fromEntries(f),
                  }),
                ),
              );
            }}
          >
            <h2>Sign in</h2>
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
                type="password"
                name="password"
                autoComplete="current-password"
                required
              />
            </label>
            <button disabled={busy}>Open workspace</button>
          </form>
        </section>
      ) : (
        <>
          <section className="heading">
            <div>
              <h1>Bookstore console</h1>
              <p>{account.email}</p>
            </div>
            {credits && (
              <strong>
                {credits.available} <small>credits available</small>
              </strong>
            )}
          </section>
          <div className="columns">
            <section>
              <h2>New scrape</h2>
              {!key ? (
                <>
                  <p>Connect an API key to run jobs and view results.</p>
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      const v = new FormData(e.currentTarget).get("key");
                      act(() => activate(v));
                    }}
                  >
                    <label>
                      Existing API key
                      <input name="key" type="password" required />
                    </label>
                    <button disabled={busy}>Use key</button>
                  </form>
                  <button
                    className="secondary"
                    disabled={busy}
                    onClick={() =>
                      act(async () => {
                        const result = await request("keys", {
                          method: "POST",
                          body: { name: "Dashboard" },
                        });
                        await activate(result.key);
                      })
                    }
                  >
                    Create dashboard key
                  </button>
                </>
              ) : (
                <>
                  <label>
                    Target
                    <input value="Relay test bookstore" readOnly />
                  </label>
                  <label>
                    Parser
                    <select
                      value={parser}
                      onChange={(e) => setParser(e.target.value)}
                    >
                      <option value="catalog">Catalog</option>
                      <option disabled={!copilot} value="copilot">
                        Copilot · Anthropic
                      </option>
                    </select>
                  </label>
                  <label className="check">
                    <input
                      type="checkbox"
                      checked={render}
                      onChange={(e) => setRender(e.target.checked)}
                    />{" "}
                    Render JavaScript
                  </label>
                  <button
                    disabled={busy || credits?.available === 0}
                    onClick={() =>
                      act(async () => {
                        const j = await request("scrape", {
                          key,
                          method: "POST",
                          body: {
                            url: "http://target-sim:8080/books",
                            render,
                            parser,
                          },
                        });
                        select(j.id);
                        refresh((v) => v + 1);
                      })
                    }
                  >
                    Run scrape · 1 credit
                  </button>
                  <details>
                    <summary>Show active API key</summary>
                    <code>{key}</code>
                  </details>
                </>
              )}
              <h2 className="sub">API keys</h2>
              {keys
                .filter((k) => k.is_active)
                .map((k) => (
                  <div className="row" key={k.id}>
                    <span>
                      {k.name}
                      <small>{k.prefix}</small>
                    </span>
                    <button
                      className="quiet"
                      disabled={busy}
                      onClick={() =>
                        act(async () => {
                          await request("keys/" + k.id, { method: "DELETE" });
                          if (key.startsWith("rk_" + k.prefix + "_")) {
                            setKey("");
                            setJobs([]);
                            setCredits(null);
                          }
                          refresh((v) => v + 1);
                        })
                      }
                    >
                      Revoke
                    </button>
                  </div>
                ))}
            </section>
            <section>
              <h2>Job history</h2>
              {!jobs.length && (
                <p>
                  {key
                    ? "Your submitted jobs appear here."
                    : "Connect a key to load job history."}
                </p>
              )}
              {jobs.map((j) => (
                <button
                  className={"job " + (j.id === current?.id ? "chosen" : "")}
                  key={j.id}
                  onClick={() => select(j.id)}
                >
                  <span>
                    {j.render ? "Browser" : "HTML"} scrape
                    <small>{new Date(j.created_at).toLocaleString()}</small>
                  </span>
                  <em>{j.status}</em>
                </button>
              ))}
              {current && (
                <div className="results">
                  <h2>Job result</h2>
                  {current.error && <p>{current.error}</p>}
                  {current.books?.map((b, i) => (
                    <div className="row" key={i}>
                      {b.title}
                      <span>
                        {b.currency} {b.price}
                      </span>
                    </div>
                  ))}
                  {current.status === "queued" && (
                    <p>Waiting for the worker…</p>
                  )}
                  {current.books && (
                    <button
                      className="secondary"
                      onClick={() =>
                        act(async () => {
                          const r = await fetch(
                            "/v1/jobs/" + current.id + "/markdown",
                            { headers: { "X-API-Key": key } },
                          );
                          if (!r.ok) throw Error("Download failed");
                          const url = URL.createObjectURL(await r.blob());
                          const a = document.createElement("a");
                          a.href = url;
                          a.download = "relay-books.md";
                          a.click();
                          setTimeout(() => URL.revokeObjectURL(url), 1000);
                        })
                      }
                    >
                      Download Markdown
                    </button>
                  )}
                </div>
              )}
            </section>
          </div>
        </>
      )}
    </main>
  );
}
