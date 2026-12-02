import assert from "node:assert/strict";
import test from "node:test";
import { collectFindings } from "../app/findings.mjs";

function hit(host, suffix = "") {
  const url = "https://" + host + ".example/" + suffix;
  return {
    title: "Ocean currents",
    url,
    selection: url,
    snippet: "Provider snippet",
  };
}

test("combines three live sources despite a failed page and a duplicate host", async () => {
  const hits = [
    hit("failed"),
    hit("a"),
    hit("a", "second"),
    hit("b"),
    hit("c"),
    hit("d"),
  ];
  const called = [];
  let sources,
    running = 0,
    peak = 0;
  await collectFindings(
    "ocean currents",
    hits,
    async (result) => {
      called.push(result.url);
      peak = Math.max(peak, ++running);
      await Promise.resolve();
      running--;
      if (result === hits[0]) throw new Error("Blocked by site");
      return {
        text: "Menu\nOcean currents carry water from one part of the sea to another.",
      };
    },
    (results) => {
      sources = results;
    },
  );
  assert.deepEqual(called, [
    hits[0].url,
    hits[1].url,
    hits[3].url,
    hits[4].url,
  ]);
  assert.equal(peak, 2);
  assert.equal(sources[0].error, "Blocked by site");
  assert.equal(
    sources[1].excerpt,
    "Ocean currents carry water from one part of the sea to another.",
  );
  assert.equal(sources.filter((source) => source.page).length, 3);
});

test("prefers a fresh site and page prose over a dashboard login and navigation", async () => {
  let sources;
  const text =
    "Ocean Currents Home Features Login Get Started FAQ Ocean Currents? Ocean currents carry heat across the open sea and influence local climates.";
  await collectFindings(
    "ocean currents",
    [hit("sea"), hit("app.sea"), hit("map")],
    async () => ({ text }),
    (result) => {
      sources = result;
    },
  );
  assert.deepEqual(
    sources.map((source) => source.hit.url),
    [hit("sea").url, hit("map").url],
  );
  assert.ok(sources[0].excerpt.startsWith("Ocean currents carry heat"));
});

test("bounds failed requests and skips unrelated links", async () => {
  const hits = Array.from({ length: 8 }, (_, index) => hit(String(index)));
  hits.unshift({
    title: "Other",
    snippet: "Elsewhere",
    url: "https://other.example/",
    selection: "other",
  });
  let attempts = 0;
  await collectFindings(
    "ocean currents",
    hits,
    async (result) => {
      assert.notEqual(result.selection, "other");
      attempts++;
      throw new Error("Unavailable");
    },
    (sources) =>
      assert.ok(sources.every((source) => source.error && !source.excerpt)),
  );
  assert.equal(attempts, 5);
});
