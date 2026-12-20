/**
 * CDS Spread & Option-Implied Volatility Suite — Interactive Frontend Controller
 */

const state = {
  summary: null,
  sectorFilter: "ALL",
  currentTicker: "MLM",
  currentData: null,
  expMetric: "pfe",
  apiAvailable: false,
};

const els = {
  btnToggleBrief: document.getElementById("btn-toggle-brief"),
  execBriefGrid: document.getElementById("exec-brief-grid"),
  heading: document.getElementById("company-heading"),
  meta: document.getElementById("company-meta"),
  sectorRadios: document.querySelectorAll('input[name="sector-filter"]'),
  expRadios: document.querySelectorAll('input[name="exp-metric"]'),
  tickerRail: document.getElementById("ticker-rail"),
  kpiCds: document.getElementById("kpi-cds"),
  kpiUpfront: document.getElementById("kpi-upfront"),
  kpiRpv01: document.getElementById("kpi-rpv01"),
  kpiCs01: document.getElementById("kpi-cs01"),
  kpiRelContext: document.getElementById("kpi-rel-context"),
  kpiCvaCsa: document.getElementById("kpi-cva-csa"),
  kpiCvaNet: document.getElementById("kpi-cva-net"),
  kpiNetBenefit: document.getElementById("kpi-net-benefit"),
  kpiPfeCsa: document.getElementById("kpi-pfe-csa"),
  kpiPfeGross: document.getElementById("kpi-pfe-gross"),
  kpiEpe: document.getElementById("kpi-epe"),
  kpiAtmIv: document.getElementById("kpi-atm-iv"),
  kpiSkew: document.getElementById("kpi-skew"),
  kpiOptSignal: document.getElementById("kpi-opt-signal"),
  expChartTitle: document.getElementById("exp-chart-title"),
  exposureChart: document.getElementById("exposure-chart"),
  exposureReadout: document.getElementById("exposure-readout"),
  smileChart: document.getElementById("smile-chart"),
  smileReadout: document.getElementById("smile-readout"),
  briefForm: document.getElementById("brief-form"),
  briefCodeInput: document.getElementById("brief-access-code"),
  btnBrief: document.getElementById("btn-generate-brief"),
  briefOutput: document.getElementById("brief-output"),
  sliderThreshold: document.getElementById("slider-threshold"),
  sliderMpor: document.getElementById("slider-mpor"),
  sliderCorr: document.getElementById("slider-corr"),
  sliderShock: document.getElementById("slider-shock"),
  valThreshold: document.getElementById("val-threshold"),
  valMpor: document.getElementById("val-mpor"),
  valCorr: document.getElementById("val-corr"),
  valShock: document.getElementById("val-shock"),
  btnApply: document.getElementById("btn-apply-overrides"),
  btnReset: document.getElementById("btn-reset-overrides"),
  overrideStatus: document.getElementById("override-status"),
  specExpiry: document.getElementById("spec-expiry"),
  specRvol: document.getElementById("spec-rvol"),
  specRegime: document.getElementById("spec-regime"),
  cdsTbody: document.getElementById("cds-tbody"),
  universeTbody: document.getElementById("universe-tbody"),
  footerTimestamp: document.getElementById("footer-timestamp"),
};

async function init() {
  setupTabs();
  setupSliders();
  setupEvents();

  try {
    const h = await fetch("/health");
    state.apiAvailable = h.ok;
  } catch {
    state.apiAvailable = false;
  }

  const resp = await fetch("./snapshots/universe_summary.json");
  if (!resp.ok) {
    els.heading.textContent = "Unable to load counterparty snapshots";
    return;
  }
  state.summary = await resp.json();
  els.footerTimestamp.textContent = `Snapshot updated: ${new Date(
    state.summary.generated_at
  ).toLocaleDateString("en-US", { year: "numeric", month: "short", day: "numeric" })}`;

  renderTickerRail("ALL");
  renderUniverseTable();
  await loadTickerSnapshot(state.currentTicker);
}

function setupTabs() {
  const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
  const panels = Array.from(document.querySelectorAll('[role="tabpanel"]'));

  function activateTab(selectedTab, moveFocus = false) {
    tabs.forEach((t, i) => {
      const isSelected = t === selectedTab;
      t.setAttribute("aria-selected", String(isSelected));
      t.tabIndex = isSelected ? 0 : -1;
      const panel = panels[i];
      if (isSelected) {
        panel.removeAttribute("hidden");
        panel.tabIndex = 0;
      } else {
        panel.setAttribute("hidden", "until-found");
        panel.removeAttribute("tabindex");
      }
    });
    if (moveFocus) selectedTab.focus();
  }

  tabs.forEach((tab, idx) => {
    tab.addEventListener("click", () => activateTab(tab));
    tab.addEventListener("keydown", (e) => {
      if (e.key === "ArrowRight") {
        e.preventDefault();
        activateTab(tabs[(idx + 1) % tabs.length], true);
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        activateTab(tabs[(idx - 1 + tabs.length) % tabs.length], true);
      }
    });
  });

  panels.forEach((panel, idx) => {
    panel.addEventListener("beforematch", () => activateTab(tabs[idx]));
  });
}

function syncSlider(input, labelEl, formatter) {
  const update = () => {
    input.style.setProperty("--attr-min", input.min || "0");
    input.style.setProperty("--attr-max", input.max || "100");
    input.style.setProperty("--control-value", input.value);
    const formatted = formatter(Number(input.value));
    labelEl.textContent = formatted;
    input.setAttribute("aria-valuetext", formatted);
  };
  update();
  input.addEventListener("input", update);
}

function setupSliders() {
  syncSlider(els.sliderThreshold, els.valThreshold, (v) => `$${v.toFixed(1)}M`);
  syncSlider(els.sliderMpor, els.valMpor, (v) => `${v} days`);
  syncSlider(els.sliderCorr, els.valCorr, (v) => `${v.toFixed(2)}`);
  syncSlider(els.sliderShock, els.valShock, (v) => `${v > 0 ? "+" : ""}${v} bps`);
}

function setupEvents() {
  const chev = els.btnToggleBrief.querySelector(".brief-chevron");
  function setBriefOpen(open) {
    if (open) {
      els.execBriefGrid.removeAttribute("hidden");
    } else {
      els.execBriefGrid.setAttribute("hidden", "");
    }
    if (chev) chev.classList.toggle("is-open", open);
    els.btnToggleBrief.setAttribute("aria-expanded", String(open));
    try { sessionStorage.setItem("credit_suite_brief_open", open ? "1" : "0"); } catch {}
  }
  try {
    if (sessionStorage.getItem("credit_suite_brief_open") === "0") setBriefOpen(false);
  } catch {}
  els.btnToggleBrief.addEventListener("click", () => {
    setBriefOpen(els.execBriefGrid.hasAttribute("hidden"));
  });

  els.sectorRadios.forEach((r) => {
    r.addEventListener("change", () => {
      if (!r.checked) return;
      state.sectorFilter = r.value;
      renderTickerRail(state.sectorFilter);
      const first = els.tickerRail.querySelector("input");
      if (first && !els.tickerRail.querySelector(`input[value="${state.currentTicker}"]`)) {
        loadTickerSnapshot(first.value);
      }
    });
  });

  els.expRadios.forEach((r) => {
    r.addEventListener("change", () => {
      if (!r.checked) return;
      state.expMetric = r.value;
      if (state.currentData) renderExposureChart(state.currentData.isda_cva.profile);
    });
  });

  els.btnApply.addEventListener("click", recomputeWithOverrides);
  els.btnReset.addEventListener("click", async () => {
    els.sliderThreshold.value = "2";
    els.sliderMpor.value = "10";
    els.sliderCorr.value = "-0.35";
    els.sliderShock.value = "0";
    els.sliderThreshold.dispatchEvent(new Event("input"));
    els.sliderMpor.dispatchEvent(new Event("input"));
    els.sliderCorr.dispatchEvent(new Event("input"));
    els.sliderShock.dispatchEvent(new Event("input"));
    els.overrideStatus.textContent = "Reset to ISDA defaults.";
    await loadTickerSnapshot(state.currentTicker);
  });

  els.briefForm.addEventListener("submit", (e) => {
    e.preventDefault();
    generateCreditBrief();
  });
}

function renderTickerRail(etf) {
  const list = state.summary.issuers
    .filter((i) => etf === "ALL" || i.etf === etf)
    .sort((a, b) => b.cds_5y_bps - a.cds_5y_bps);

  els.tickerRail.innerHTML = "";
  for (const item of list) {
    const label = document.createElement("label");
    label.className = "ticker-choice";
    const checked = item.ticker === state.currentTicker ? "checked" : "";
    const dotCls =
      item.cds_5y_bps > 100 ? "dot-warn" : item.cds_5y_bps >= 70 ? "dot-mid" : "dot-safe";
    label.innerHTML = `
      <input type="radio" name="issuer-choice" value="${escapeHtml(item.ticker)}" ${checked} />
      <span>${escapeHtml(item.ticker)} <small>${item.cds_5y_bps.toFixed(0)}bp<i class="risk-dot ${dotCls}"></i></small></span>
    `;
    const input = label.querySelector("input");
    input.addEventListener("change", () => {
      if (input.checked) loadTickerSnapshot(item.ticker);
    });
    els.tickerRail.appendChild(label);
  }
}

async function loadTickerSnapshot(ticker) {
  state.currentTicker = ticker;
  els.briefOutput.hidden = true;
  els.overrideStatus.textContent = "";

  const match = els.tickerRail.querySelector(`input[value="${ticker}"]`);
  if (match) match.checked = true;

  const resp = await fetch(`./snapshots/${ticker}.json`);
  if (!resp.ok) return;
  const data = await resp.json();
  state.currentData = data;
  renderAll(data);
  highlightActiveRow(ticker);
}

async function recomputeWithOverrides() {
  if (!state.currentData) return;

  const payload = {
    ticker: state.currentTicker,
    csa_threshold_m: Number(els.sliderThreshold.value),
    mpor_days: Number(els.sliderMpor.value),
    trade_correlation: Number(els.sliderCorr.value),
    cds_spread_shock_bps: Number(els.sliderShock.value),
  };

  if (state.apiAvailable) {
    els.overrideStatus.textContent = "Recomputing...";
    try {
      const resp = await fetch("/api/v1/cds/override", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (resp.ok) {
        const updated = await resp.json();
        state.currentData = updated;
        renderAll(updated);
        els.overrideStatus.textContent = "Updated with custom ISDA/CSA terms.";
        return;
      }
    } catch {
      // Fallback below
    }
  }
  els.overrideStatus.textContent = "Connect to the live model service for custom overrides.";
}

async function generateCreditBrief() {
  const accessCode = (els.briefCodeInput.value || "").trim();
  if (!accessCode) {
    els.briefOutput.hidden = false;
    els.briefOutput.innerHTML = `<p class="muted-copy">Enter the access code provided with the application to generate a brief.</p>`;
    els.briefCodeInput.focus();
    return;
  }

  els.btnBrief.disabled = true;
  els.btnBrief.textContent = "Generating...";
  els.briefOutput.hidden = false;

  if (!state.apiAvailable) {
    els.briefOutput.innerHTML = `<p class="muted-copy">Executive brief generation is available when connected to the live model service.</p>`;
    els.btnBrief.disabled = false;
    els.btnBrief.textContent = "Generate credit brief";
    return;
  }

  try {
    const resp = await fetch(`/api/v1/cds/${state.currentTicker}/brief`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ access_code: accessCode }),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || "Unable to generate brief.");

    const { brief, verification, usage } = data;
    const bulletsHtml = (brief.bullets || []).map((b) => `<li>${escapeHtml(b)}</li>`).join("");
    const verifyText = verification.passed
      ? "All figures verified against current model outputs."
      : `Verification note: review ${verification.unverified_floats.join(", ")}.`;
    const quotaText = usage ? ` Remaining allowance: ${usage.remaining} of ${usage.limit}.` : "";

    els.briefOutput.innerHTML = `
      <p><strong>${escapeHtml(brief.headline || "")}</strong></p>
      <ul>${bulletsHtml}</ul>
      <p><strong>Primary risk:</strong> ${escapeHtml(brief.key_risk || "")}</p>
      <p class="muted-copy">${escapeHtml(verifyText + quotaText)}</p>
    `;
  } catch (err) {
    els.briefOutput.innerHTML = `<p class="muted-copy">${escapeHtml(err.message)}</p>`;
  } finally {
    els.btnBrief.disabled = false;
    els.btnBrief.textContent = "Generate credit brief";
  }
}

function renderAll(data) {
  const { company, cds, isda_cva, options, market_context } = data;
  const fy = cds.five_y;
  const sig = options.signal;

  els.heading.innerHTML = `${escapeHtml(company.name)} <span class="font-quant" style="font-size:0.84em;color:var(--ink-muted);font-weight:600;">(${escapeHtml(company.ticker)})</span>`;
  els.meta.innerHTML = `${escapeHtml(company.etf)} ${escapeHtml(company.sector)} &middot; Rating <span class="font-quant" style="color:var(--ink);">${escapeHtml(company.rating)}</span> &middot; Spot <span class="font-quant" style="color:var(--ink);">$${company.spot_price.toFixed(
    2
  )}</span> &middot; Benchmark ${escapeHtml(market_context.as_of_date)}`;

  // KPIs
  els.kpiCds.textContent = `${fy.par_spread_bps.toFixed(1)} bps`;
  const upSign = fy.upfront_pct >= 0 ? "+" : "";
  els.kpiUpfront.textContent = `${upSign}${fy.upfront_pct.toFixed(2)}% upf`;
  els.kpiRpv01.textContent = `RPV01 ${fy.rpv01.toFixed(2)}`;
  els.kpiCs01.textContent = `CS01 ($10M): $${Number(fy.cs01_usd).toLocaleString()} / bp`;

  if (state.summary && els.kpiRelContext) {
    const peers = state.summary.issuers
      .filter((i) => i.etf === company.etf)
      .map((i) => i.cds_5y_bps)
      .sort((a, b) => a - b);
    if (peers.length) {
      const med = peers[Math.floor(peers.length / 2)];
      const diff = fy.par_spread_bps - med;
      const dSign = diff >= 0 ? "+" : "\u2212";
      els.kpiRelContext.innerHTML = `vs. ${escapeHtml(company.etf)} median <span class="font-quant" style="color:var(--ink);font-weight:600;">${med.toFixed(0)}bp</span> (${dSign}${Math.abs(diff).toFixed(0)}bp)`;
    }
  }

  els.kpiCvaCsa.textContent = `$${isda_cva.cva_csa_k.toFixed(1)}k`;
  els.kpiCvaNet.textContent = `Netted $${isda_cva.cva_netted_k.toFixed(1)}k`;
  els.kpiNetBenefit.textContent = `Netting -${isda_cva.netting_benefit_pct.toFixed(0)}% | CSA -${isda_cva.csa_mitigation_pct.toFixed(0)}%`;

  els.kpiPfeCsa.textContent = `$${isda_cva.peak_pfe_csa_m.toFixed(1)}M`;
  els.kpiPfeGross.textContent = `Gross $${isda_cva.peak_pfe_gross_m.toFixed(1)}M`;
  els.kpiEpe.textContent = `Avg EPE: $${isda_cva.epe_csa_m.toFixed(2)}M CSA vs. $${isda_cva.epe_netted_m.toFixed(2)}M Netted`;

  els.kpiAtmIv.textContent = `${sig.atm_iv_pct.toFixed(1)}%`;
  els.kpiSkew.textContent = `${sig.skew_25d_pts > 0 ? "+" : ""}${sig.skew_25d_pts.toFixed(1)}pt skew`;
  els.kpiOptSignal.textContent = `Option-implied spread: ${sig.option_implied_cds_bps.toFixed(0)} bps`;

  els.specExpiry.textContent = options.expiry;
  els.specRvol.textContent = `${options.realized_vol_60d_pct.toFixed(1)}%`;
  els.specRegime.textContent = sig.signal_regime;

  renderExposureChart(isda_cva.profile);
  renderSmileChart(options.smile, sig);
  renderCdsTable(cds.curve);
}

function renderExposureChart(profile) {
  const isPfe = state.expMetric === "pfe";
  els.expChartTitle.textContent = isPfe
    ? "ISDA 95% PFE profile (Gross vs. Netted vs. CSA)"
    : "ISDA Expected Exposure (EE) profile (Gross vs. Netted vs. CSA)";

  const kG = isPfe ? "pfe95_gross_m" : "ee_gross_m";
  const kN = isPfe ? "pfe95_netted_m" : "ee_netted_m";
  const kC = isPfe ? "pfe95_csa_m" : "ee_csa_m";

  const W = 580;
  const H = 265;
  const pad = { top: 20, right: 20, bottom: 32, left: 52 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const maxY = Math.max(...profile.map((p) => p[kG]), 1) * 1.1;
  const xS = (i) => pad.left + (i / (profile.length - 1)) * plotW;
  const yS = (v) => pad.top + plotH - (v / maxY) * plotH;

  const pathG = profile.map((p, i) => `${i === 0 ? "M" : "L"}${xS(i).toFixed(1)},${yS(p[kG]).toFixed(1)}`).join(" ");
  const pathN = profile.map((p, i) => `${i === 0 ? "M" : "L"}${xS(i).toFixed(1)},${yS(p[kN]).toFixed(1)}`).join(" ");
  const pathC = profile.map((p, i) => `${i === 0 ? "M" : "L"}${xS(i).toFixed(1)},${yS(p[kC]).toFixed(1)}`).join(" ");
  const areaC = `${pathC} L${xS(profile.length - 1).toFixed(1)},${(pad.top + plotH).toFixed(1)} L${xS(0).toFixed(1)},${(pad.top + plotH).toFixed(1)} Z`;

  const midIdx = Math.floor(profile.length / 2);

  els.exposureChart.innerHTML = `
    <svg id="exp-svg" viewBox="0 0 ${W} ${H}">
      <line x1="${pad.left}" y1="${pad.top}" x2="${W - pad.right}" y2="${pad.top}" stroke="#e4e4e7" stroke-width="1" />
      <line x1="${pad.left}" y1="${pad.top + plotH / 2}" x2="${W - pad.right}" y2="${pad.top + plotH / 2}" stroke="#e4e4e7" stroke-width="1" />
      <line x1="${pad.left}" y1="${pad.top + plotH}" x2="${W - pad.right}" y2="${pad.top + plotH}" stroke="#d4d4d8" stroke-width="1" />

      <path d="${areaC}" fill="#18181b" fill-opacity="0.08" />
      <path d="${pathG}" fill="none" stroke="#a1a1aa" stroke-width="1.6" stroke-dasharray="2 3" />
      <path d="${pathN}" fill="none" stroke="#52525b" stroke-width="1.8" stroke-dasharray="5 4" />
      <path d="${pathC}" fill="none" stroke="#09090b" stroke-width="2.2" />

      <line id="exp-line" x1="${xS(midIdx).toFixed(1)}" y1="${pad.top}" x2="${xS(midIdx).toFixed(1)}" y2="${pad.top + plotH}" stroke="#09090b" stroke-opacity="0.3" />
      <circle id="exp-dot" cx="${xS(midIdx).toFixed(1)}" cy="${yS(profile[midIdx][kC]).toFixed(1)}" r="4.5" fill="#09090b" stroke="#ffffff" stroke-width="2" />

      <text x="${pad.left - 8}" y="${pad.top + 4}" text-anchor="end" font-size="11" fill="#71717a">$${maxY.toFixed(0)}M</text>
      <text x="${pad.left - 8}" y="${pad.top + plotH}" text-anchor="end" font-size="11" fill="#71717a">$0M</text>

      <text x="${pad.left}" y="${H - 8}" text-anchor="start" font-size="11" fill="#71717a">0.25Y</text>
      <text x="${pad.left + plotW / 2}" y="${H - 8}" text-anchor="middle" font-size="11" fill="#71717a">2.5Y</text>
      <text x="${W - pad.right}" y="${H - 8}" text-anchor="end" font-size="11" fill="#71717a">5.0Y</text>
    </svg>
  `;

  const svg = document.getElementById("exp-svg");
  const line = document.getElementById("exp-line");
  const dot = document.getElementById("exp-dot");

  function setPt(idx) {
    const pt = profile[idx];
    const x = xS(idx).toFixed(1);
    line.setAttribute("x1", x);
    line.setAttribute("x2", x);
    dot.setAttribute("cx", x);
    dot.setAttribute("cy", yS(pt[kC]).toFixed(1));
    els.exposureReadout.textContent = `Year ${pt.year.toFixed(2)} | Gross $${pt[kG].toFixed(
      2
    )}M | ISDA Netted $${pt[kN].toFixed(2)}M | CSA Collateralized $${pt[kC].toFixed(2)}M`;
  }

  setPt(midIdx);

  svg.addEventListener("pointermove", (e) => {
    const rect = svg.getBoundingClientRect();
    const relX = ((e.clientX - rect.left) / rect.width) * W;
    const clamped = Math.max(pad.left, Math.min(W - pad.right, relX));
    const idx = Math.round(((clamped - pad.left) / plotW) * (profile.length - 1));
    setPt(idx);
  });
}

function renderSmileChart(smile, sig) {
  const W = 540;
  const H = 265;
  const pad = { top: 20, right: 20, bottom: 32, left: 48 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const minIv = Math.max(0, Math.min(...smile.map((s) => s.iv_pct)) - 4);
  const maxIv = Math.max(...smile.map((s) => s.iv_pct)) + 4;
  const xS = (i) => pad.left + (i / (smile.length - 1)) * plotW;
  const yS = (v) => pad.top + plotH - ((v - minIv) / Math.max(maxIv - minIv, 1e-6)) * plotH;

  const line = smile.map((s, i) => `${i === 0 ? "M" : "L"}${xS(i).toFixed(1)},${yS(s.iv_pct).toFixed(1)}`).join(" ");
  const atmIdx = smile.findIndex((s) => s.moneyness_pct === 100);
  const atmX = xS(atmIdx >= 0 ? atmIdx : 5).toFixed(1);

  els.smileChart.innerHTML = `
    <svg id="smile-svg" viewBox="0 0 ${W} ${H}">
      <line x1="${pad.left}" y1="${pad.top}" x2="${W - pad.right}" y2="${pad.top}" stroke="#e4e4e7" stroke-width="1" />
      <line x1="${pad.left}" y1="${pad.top + plotH / 2}" x2="${W - pad.right}" y2="${pad.top + plotH / 2}" stroke="#e4e4e7" stroke-width="1" />
      <line x1="${pad.left}" y1="${pad.top + plotH}" x2="${W - pad.right}" y2="${pad.top + plotH}" stroke="#d4d4d8" stroke-width="1" />
      <line x1="${atmX}" y1="${pad.top}" x2="${atmX}" y2="${pad.top + plotH}" stroke="#d4d4d8" stroke-dasharray="3 3" />

      <path d="${line}" fill="none" stroke="#09090b" stroke-width="2.2" />
      <circle id="smile-dot" cx="${atmX}" cy="${yS(sig.atm_iv_pct).toFixed(1)}" r="4.5" fill="#09090b" stroke="#ffffff" stroke-width="2" />

      <text x="${pad.left - 8}" y="${pad.top + 4}" text-anchor="end" font-size="11" fill="#71717a">${maxIv.toFixed(0)}%</text>
      <text x="${pad.left - 8}" y="${pad.top + plotH}" text-anchor="end" font-size="11" fill="#71717a">${minIv.toFixed(0)}%</text>

      <text x="${pad.left}" y="${H - 8}" text-anchor="start" font-size="11" fill="#71717a">75% (Put wing)</text>
      <text x="${atmX}" y="${H - 8}" text-anchor="middle" font-size="11" fill="#09090b">100% ATM</text>
      <text x="${W - pad.right}" y="${H - 8}" text-anchor="end" font-size="11" fill="#71717a">125% (Call)</text>
    </svg>
  `;

  const svg = document.getElementById("smile-svg");
  const dot = document.getElementById("smile-dot");

  function setSmile(idx) {
    const pt = smile[idx];
    dot.setAttribute("cx", xS(idx).toFixed(1));
    dot.setAttribute("cy", yS(pt.iv_pct).toFixed(1));
    els.smileReadout.textContent = `${pt.moneyness_pct}% Moneyness (Strike $${pt.strike.toFixed(
      2
    )}) | Implied Vol ${pt.iv_pct.toFixed(1)}% | ${sig.signal_regime}`;
  }

  setSmile(atmIdx >= 0 ? atmIdx : 5);

  svg.addEventListener("pointermove", (e) => {
    const rect = svg.getBoundingClientRect();
    const relX = ((e.clientX - rect.left) / rect.width) * W;
    const clamped = Math.max(pad.left, Math.min(W - pad.right, relX));
    const idx = Math.round(((clamped - pad.left) / plotW) * (smile.length - 1));
    setSmile(idx);
  });
}

function renderCdsTable(rows) {
  els.cdsTbody.innerHTML = rows
    .map(
      (r) => `
      <tr>
        <td><strong>${r.tenor_years}Y</strong></td>
        <td>${r.par_spread_bps.toFixed(1)}</td>
        <td>${r.forward_hazard_bps.toFixed(1)} bps/yr</td>
        <td>${r.survival_pct.toFixed(2)}%</td>
        <td>${r.cum_pd_pct.toFixed(2)}%</td>
        <td>${r.rpv01.toFixed(3)}</td>
        <td>${r.upfront_pct > 0 ? "+" : ""}${r.upfront_pct.toFixed(2)}%</td>
        <td>$${Number(r.cs01_usd).toLocaleString()}</td>
      </tr>`
    )
    .join("");
}

function renderUniverseTable() {
  els.universeTbody.innerHTML = "";
  const sorted = [...state.summary.issuers].sort((a, b) => b.cds_5y_bps - a.cds_5y_bps);
  for (const row of sorted) {
    const tr = document.createElement("tr");
    tr.dataset.ticker = row.ticker;
    tr.innerHTML = `
      <th scope="row">${escapeHtml(row.ticker)} &middot; ${escapeHtml(row.name)}</th>
      <td>${escapeHtml(row.etf)}</td>
      <td>${escapeHtml(row.rating)}</td>
      <td><strong>${row.cds_5y_bps.toFixed(1)} bp</strong></td>
      <td>$${row.cva_gross_k.toFixed(1)}k</td>
      <td>$${row.cva_csa_k.toFixed(1)}k</td>
      <td>$${row.peak_pfe_csa_m.toFixed(1)}M</td>
      <td>${row.atm_iv_pct.toFixed(1)}%</td>
      <td>${row.skew_25d_pts > 0 ? "+" : ""}${row.skew_25d_pts.toFixed(1)}pt</td>
    `;
    tr.addEventListener("click", async () => {
      await loadTickerSnapshot(row.ticker);
      document.getElementById("tab-overview").click();
      window.scrollTo({ top: 0, behavior: "smooth" });
    });
    els.universeTbody.appendChild(tr);
  }
}

function highlightActiveRow(ticker) {
  document.querySelectorAll("#universe-tbody tr").forEach((tr) => {
    tr.classList.toggle("active-row", tr.dataset.ticker === ticker);
  });
}

function escapeHtml(str) {
  return String(str)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

init();
