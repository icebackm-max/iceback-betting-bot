(() => {
  const button = document.getElementById("scan-now");
  const status = document.getElementById("scan-status");
  const results = document.getElementById("scan-results");
  if (!button || !status || !results) return;

  const el = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  };

  function render(data) {
    results.replaceChildren();
    const summary = el("div", "scan-summary");
    summary.append(
      el("span", "", "Fixtures scanned: " + data.fixtures_scanned),
      el("span", "", "Qualified signals: " + data.qualified_signals),
      el("span", "", "New fixtures: " + (data.sync?.inserted ?? 0))
    );
    results.append(summary);

    if (!data.signals || data.signals.length === 0) {
      results.append(el("div", "empty", "No upcoming fixtures were returned by the football data provider."));
      return;
    }

    const grid = el("div", "scan-results");
    const names = {home_win:"Home",draw:"Draw",away_win:"Away",over_1_5:"Over 1.5",over_2_5:"Over 2.5",btts_yes:"BTTS"};
    data.signals.forEach((pick) => {
      const card = el("article", "scan-card");
      const head = el("div", "scan-card-head");
      head.append(
        el("span", "", "#" + pick.rank + " · " + (pick.league || "Football")),
        el("span", "", new Date(pick.kickoff).toLocaleString())
      );
      card.append(head);

      const title = el("h3");
      title.append(document.createTextNode(pick.home + " "));
      title.append(el("small", "", "vs"));
      title.append(document.createTextNode(" " + pick.away));
      card.append(title);

      const mainPick = el("div", "scan-pick");
      mainPick.append(
        el("span", "", "TOP MODEL MARKET"),
        el("b", "", pick.market),
        el("strong", "", pick.probability + "%")
      );
      card.append(mainPick);
      card.append(el("span", "scan-risk", pick.risk_level + " · " + pick.data_quality + " data · " + pick.sample_matches + " recent games"));

      const markets = el("div", "scan-markets");
      Object.entries(pick.probabilities || {}).forEach(([key, value]) => {
        markets.append(el("span", "", (names[key] || key) + " " + value + "%"));
      });
      card.append(markets);
      card.append(el("p", "scan-note", "Estimated goals: " + pick.home_xg + " – " + pick.away_xg + ". Model estimate only; not a guaranteed outcome."));
      grid.append(card);
    });
    results.append(grid);
  }

  button.addEventListener("click", async () => {
    button.disabled = true;
    button.textContent = "SCANNING…";
    status.textContent = "Refreshing fixtures and calculating match probabilities. The first scan may take a minute.";
    results.replaceChildren();
    try {
      const response = await fetch("/api/scan", {method:"POST", headers:{"Accept":"application/json"}});
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Scanner request failed.");
      render(data);
      status.textContent = "Scan complete · " + new Date(data.scanned_at).toLocaleString() + ". " + data.notice;
    } catch (error) {
      status.textContent = error.message || "Could not complete scan. Check Render logs and API key configuration.";
    } finally {
      button.disabled = false;
      button.textContent = "⌕ SCAN NOW";
    }
  });
})();