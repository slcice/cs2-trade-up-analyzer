(() => {
  const $ = (id) => document.getElementById(id);
  const fmtUsd = (n) => (n < 0 ? "-$" : "$") + Math.abs(n).toFixed(2);
  const fmtPct = (p) => (p * 100).toFixed(1) + "%";

  const RARITY_SHORT = {
    "rarity_common_weapon": "Consumer",
    "rarity_uncommon_weapon": "Industrial",
    "rarity_rare_weapon": "Mil-Spec",
    "rarity_mythical_weapon": "Restricted",
    "rarity_legendary_weapon": "Classified",
    "rarity_ancient_weapon": "Covert",
  };

  // Fallback rarity colors if the dataset doesn't provide one
  const RARITY_COLOR_DEFAULTS = {
    "rarity_common_weapon": "#b0c3d9",
    "rarity_uncommon_weapon": "#5e98d9",
    "rarity_rare_weapon": "#4b69ff",
    "rarity_mythical_weapon": "#8847ff",
    "rarity_legendary_weapon": "#d32ce6",
    "rarity_ancient_weapon": "#eb4b4b",
  };

  const esc = (s) => String(s).replace(/[&<>"']/g,
    (c) => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;" }[c]));

  const chevronSvg = `<svg class="chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 12 15 18 9"/></svg>`;

  function renderInputs(inputs) {
    // Group identical items by market_hash_name so 4× X shows once
    const groups = new Map();
    for (const it of inputs) {
      const k = it.name;
      if (!groups.has(k)) groups.set(k, { count: 0, total: 0, sample: it });
      const g = groups.get(k); g.count++; g.total += it.price;
    }
    return Array.from(groups.values()).map((g) => {
      const accent = g.sample.rarity_color || "";
      const img = g.sample.image_url
        ? `background-image:url('${esc(g.sample.image_url)}')` : "";
      return `<li>
        <span class="thumb" style="${img};--rarity-accent:${esc(accent)}"></span>
        <span>
          <span class="name">${g.count > 1 ? g.count + "× " : ""}${esc(g.sample.name)}</span><br>
          <span class="sub">float ${g.sample.float.toFixed(4)}${g.sample.collection ? " · " + esc(g.sample.collection) : ""}</span>
        </span>
        <span class="meta">${fmtUsd(g.total)}</span>
      </li>`;
    }).join("");
  }

  function renderOutcomes(outcomes) {
    return outcomes.map((o) => {
      const accent = o.rarity_color || "";
      const img = o.image_url ? `background-image:url('${esc(o.image_url)}')` : "";
      return `<li>
        <span class="thumb" style="${img};--rarity-accent:${esc(accent)}"></span>
        <span>
          <span class="name">${esc(o.name)}</span><br>
          <span class="sub">float ${o.float.toFixed(4)} · ${esc(o.wear)}</span>
        </span>
        <span class="meta"><span class="pct">${fmtPct(o.probability)}</span>${fmtUsd(o.price)}</span>
      </li>`;
    }).join("");
  }

  function renderCard(r, idx) {
    const profitClass = r.profit_expected > 0 ? "good" : "bad";
    const cardClass = r.profit_expected > 0 ? "profitable" : "losing";
    const rarityColor = r.rarity_color || RARITY_COLOR_DEFAULTS[r.rarity_id] || "#666";
    const rarityLabel = r.rarity_name || RARITY_SHORT[r.rarity_id] || r.rarity_id;

    return `<div class="trade-card ${cardClass}" style="--rarity:${esc(rarityColor)}">
      <div class="trade-head" data-idx="${idx}">
        <span class="trade-badge ${r.stattrak ? 'st' : ''}">
          <span class="dot"></span>${esc(rarityLabel)}${r.stattrak ? ' · ST' : ''}
        </span>
        <span class="trade-title">${r.inputs.length} inputs → ${r.outcomes.length} possible output${r.outcomes.length === 1 ? '' : 's'}</span>
        <div class="metric"><span class="label">Cost</span><span class="value">${fmtUsd(r.input_cost)}</span></div>
        <div class="metric"><span class="label">EV</span><span class="value">${fmtUsd(r.expected_value)}</span></div>
        <div class="metric"><span class="label">Profit</span><span class="value ${profitClass}">${fmtUsd(r.profit_expected)}</span></div>
        <div class="metric"><span class="label">Win Rate</span><span class="value">${fmtPct(r.profit_probability)}</span></div>
        ${chevronSvg}
      </div>
      <div class="trade-body">
        <div><h4>Inputs (10)</h4><ul>${renderInputs(r.inputs)}</ul></div>
        <div><h4>Possible Outcomes</h4><ul>${renderOutcomes(r.outcomes)}</ul></div>
      </div>
    </div>`;
  }

  function renderTab(id, results) {
    const el = $(id);
    if (!results || results.length === 0) {
      el.innerHTML = `<div class="empty">No trade-ups found for this ranking. ` +
        `Try enabling CSFloat prices or pick up a few more items in promising collections.</div>`;
      return;
    }
    el.innerHTML = results.map(renderCard).join("");
    // Wire up click-to-expand on each card head
    el.querySelectorAll(".trade-head").forEach((head) => {
      head.addEventListener("click", () => {
        head.parentElement.classList.toggle("expanded");
      });
    });
    // Auto-expand the top card
    const first = el.querySelector(".trade-card");
    if (first) first.classList.add("expanded");
  }

  // Tab switching
  document.querySelectorAll(".tab").forEach((t) => {
    t.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((x) => x.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((x) => x.classList.add("hidden"));
      t.classList.add("active");
      $("tab-" + t.dataset.tab).classList.remove("hidden");
    });
  });

  const btn = $("analyze-btn");
  if (btn) {
    const status = $("status");
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      btn.innerHTML = '<span class="spinner"></span> Analyzing…';
      status.classList.remove("error");
      status.innerHTML = `<span class="spinner"></span> Fetching inventory, looking up floats and prices…`;
      try {
        const resp = await fetch("/api/analyze", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            use_csfloat_prices: $("use-csfloat-prices").checked,
          }),
        });
        if (!resp.ok) {
          const body = await resp.text();
          throw new Error(`${resp.status}: ${body}`);
        }
        const data = await resp.json();
        $("inv-count").textContent = data.inventory_count;
        $("elig-count").textContent = data.eligible_count;
        $("priced-count").textContent = data.priced_count;
        $("cand-count").textContent = data.candidate_count;
        $("summary").classList.remove("hidden");
        $("results").classList.remove("hidden");
        renderTab("tab-by_ev", data.by_ev);
        renderTab("tab-by_win_rate", data.by_win_rate);
        renderTab("tab-already_owned", data.already_owned);
        status.textContent = `Done — ${data.candidate_count} trade-up candidates from ${data.priced_count} priced items.`;
      } catch (e) {
        status.classList.add("error");
        status.textContent = "Error: " + e.message;
      } finally {
        btn.disabled = false;
        btn.textContent = "Analyze my inventory";
      }
    });
  }
})();
