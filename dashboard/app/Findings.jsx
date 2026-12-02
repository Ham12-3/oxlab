export default function Findings({ sources, reading }) {
  const available = sources.filter((source) => source.page);
  const failed = sources.filter((source) => source.error);
  return (
    <section className="findings">
      <h2>Combined findings</h2>
      <p role="status">
        {reading
          ? "Reading relevant pages…"
          : available.length
            ? `Read ${available.length} of ${sources.length} checked pages.`
            : sources.length
              ? "None of the checked pages could be read."
              : "No matching page was selected from these results."}
      </p>
      {available.length > 0 && (
        <ul>
          {available.map(({ hit, page, excerpt }) => (
            <li key={hit.selection}>
              <a href={page.url} target="_blank" rel="noreferrer">
                {new URL(page.url).hostname}
              </a>
              {page.network?.observed_ip && (
                <small>
                  {" "}
                  · Route {page.network.route.toUpperCase()} · IPv4 seen by
                  ipify {page.network.observed_ip}
                </small>
              )}
              {page.text_source === "description" && (
                <small> · Site-provided description</small>
              )}
              <p>{excerpt}</p>
            </li>
          ))}
        </ul>
      )}
      {failed.length > 0 && (
        <details>
          <summary>
            Couldn’t read {failed.length}{" "}
            {failed.length === 1 ? "page" : "pages"}
          </summary>
          <ul>
            {failed.map(({ hit, error }) => (
              <li key={hit.selection}>
                <a href={hit.url} target="_blank" rel="noreferrer">
                  {new URL(hit.url).hostname}
                </a>{" "}
                · {error}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
