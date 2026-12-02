const ignored = new Set(
  "a an the of for and in to how what is are find online".split(" "),
);

function words(text) {
  return text.toLowerCase().match(/[\p{L}\p{N}]+/gu) || [];
}

function coverage(text, terms) {
  const tokens = new Set(words(text));
  return terms.filter((term) => tokens.has(term)).length;
}

function candidates(hits, terms) {
  const seen = new Set();
  return hits
    .map((hit) => {
      const host = new URL(hit.url).hostname.replace(/^www\./, "");
      const score =
        coverage(hit.title + " " + host, terms) * 2 +
        coverage(hit.snippet, terms);
      return { hit, host, score };
    })
    .filter((item) => !terms.length || item.score > 0)
    .sort((a, b) => b.score - a.score)
    .filter(({ host }) => {
      if (
        [...seen].some(
          (previous) =>
            host === previous ||
            host.endsWith("." + previous) ||
            previous.endsWith("." + host),
        )
      )
        return false;
      seen.add(host);
      return true;
    })
    .slice(0, 5)
    .map((item) => item.hit);
}

function excerpt(text, terms, hit) {
  const context = [
    ...new Set(
      words(hit.title + " " + hit.snippet).filter(
        (word) => word.length > 3 && !ignored.has(word),
      ),
    ),
  ];
  const sentences = text
    .split(/\n+|(?<=[.!?])\s+/u)
    .map((s) => s.trim())
    .filter(Boolean);
  const substantial = sentences.filter((s) => s.length >= 45);
  // Flattened HTML often starts with a whole menu of title-cased links.
  const prose = substantial.filter((sentence) => {
    const tokens = sentence.match(/\p{L}+/gu) || [];
    const capitals = tokens.filter((token) => /^\p{Lu}/u.test(token)).length;
    return (
      capitals < tokens.length / 2 &&
      !/\b(log ?in|sign up|get started)\b.*\b(menu|features|login|get started|pricing)\b/i.test(
        sentence,
      )
    );
  });
  const ranked = (
    prose.length ? prose : substantial.length ? substantial : sentences
  )
    .map((s, index) => ({
      s,
      index,
      score:
        coverage(s, terms) * 3 +
        Math.min(5, coverage(s, context)) -
        (/skip to content/i.test(s) ? 5 : 0),
    }))
    .sort((a, b) => b.score - a.score || a.index - b.index);
  const best = ranked[0]?.s || "";
  if (best.length <= 350) return best;
  const cut = best.slice(0, 349).replace(/\s+\S*$/, "");
  return (cut || best.slice(0, 349)) + "…";
}

// Two in flight at most. Keep source order stable even when pages finish out of order.
export async function collectFindings(phrase, hits, readPage, onProgress) {
  const terms = [
    ...new Set(words(phrase).filter((term) => !ignored.has(term))),
  ];
  const queued = candidates(hits, terms);
  let read = 0;
  const sources = [];
  while (queued.length && read < 3) {
    const batch = queued.splice(0, Math.min(2, 3 - read));
    const completed = await Promise.all(
      batch.map(async (hit) => {
        try {
          const page = await readPage(hit);
          return { hit, page, excerpt: excerpt(page.text, terms, hit) };
        } catch (error) {
          return { hit, error: error.message || "The page could not be read." };
        }
      }),
    );
    sources.push(...completed);
    read += completed.filter((source) => source.page).length;
    onProgress([...sources]);
  }
}
