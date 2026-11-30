"""Dependency-free dark dashboard for a single evaluation run.

The page is fully self-contained: inline CSS, vanilla JS, no CDN assets. It
renders server-side data immediately and then polls the API endpoints
``GET /runs/{id}/summary`` and ``GET /runs/{id}/results``.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from .summary import build_summary

if TYPE_CHECKING:
    from fastapi.responses import HTMLResponse

__all__ = ["build_report_html", "render_report"]

_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="data:,">
<title>EvalHarness &middot; Run __RUN_ID__</title>
<style>
  :root { color-scheme: dark; }
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 0 0 48px;
    background: #0d1117; color: #e6edf3;
    font: 14px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto,
          Helvetica, Arial, sans-serif;
  }
  header, main { max-width: 1100px; margin: 0 auto; padding: 0 20px; }
  header {
    display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between;
    gap: 8px; padding-top: 28px; padding-bottom: 20px;
    border-bottom: 1px solid #30363d; margin-bottom: 24px;
  }
  h1 { margin: 0; font-size: 22px; font-weight: 650; letter-spacing: -0.01em; }
  h2 { margin: 0 0 14px; font-size: 15px; font-weight: 600; color: #c9d1d9; }
  .muted { color: #8b949e; }
  #status { font-size: 12px; color: #8b949e; }
  #status.live { color: #3fb950; }
  #status.offline { color: #f85149; }
  .cards {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 14px; margin-bottom: 22px;
  }
  .card {
    background: #161b22; border: 1px solid #30363d; border-radius: 10px;
    padding: 16px 18px;
  }
  .card .label {
    font-size: 11px; text-transform: uppercase; letter-spacing: 0.08em;
    color: #8b949e; margin-bottom: 8px;
  }
  .card .value { font-size: 26px; font-weight: 650; font-variant-numeric: tabular-nums; }
  .card .sub { font-size: 12px; color: #8b949e; margin-top: 6px; min-height: 18px; }
  .panel {
    background: #161b22; border: 1px solid #30363d; border-radius: 10px;
    padding: 16px 18px; margin-bottom: 20px;
  }
  .scroll { overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid #21262d; }
  th { color: #8b949e; font-weight: 600; font-size: 11px; text-transform: uppercase;
       letter-spacing: 0.06em; }
  tbody tr:last-child td { border-bottom: 0; }
  td.num { text-align: right; font-variant-numeric: tabular-nums; }
  .pass { color: #3fb950; font-weight: 600; }
  .fail { color: #f85149; font-weight: 600; }
  .empty { color: #8b949e; font-style: italic; }
  footer { max-width: 1100px; margin: 0 auto; padding: 0 20px; color: #6e7681; font-size: 11px; }
</style>
</head>
<body>
<header>
  <h1>EvalHarness &middot; Run __RUN_ID__</h1>
  <div>
    <span class="muted">status</span>
    <strong id="run-status">loading</strong>
    &nbsp;&middot;&nbsp;
    <span id="run-counts" class="muted">&mdash;</span>
    &nbsp;&middot;&nbsp;
    <span id="status">Connecting&hellip;</span>
  </div>
</header>
<main>
  <section class="cards" aria-label="Run score cards">
    <div class="card"><div class="label">Pass rate</div><div class="value" id="card-pass-rate">&mdash;</div><div class="sub" id="judge-errors"></div></div>
    <div class="card"><div class="label">p95 latency</div><div class="value" id="card-p95">&mdash;</div><div class="sub">95th percentile</div></div>
    <div class="card"><div class="label">Cost</div><div class="value" id="card-cost">&mdash;</div><div class="sub">estimated USD</div></div>
    <div class="card"><div class="label">Violations</div><div class="value" id="card-violations">&mdash;</div><div class="sub" id="flaky"></div></div>
  </section>
  <section class="panel">
    <h2>Violations by rule</h2>
    <div class="scroll">
      <table>
        <thead><tr><th>Rule</th><th class="num">Count</th></tr></thead>
        <tbody id="violations-body"><tr><td class="empty" colspan="2">No violations recorded</td></tr></tbody>
      </table>
    </div>
  </section>
  <section class="panel">
    <h2>Results</h2>
    <div class="scroll">
      <table>
        <thead><tr><th>Case</th><th class="num">Rep</th><th>Result</th><th class="num">Latency</th><th class="num">Cost</th><th>Error</th></tr></thead>
        <tbody id="results-body"><tr><td class="empty" colspan="6">Waiting for results&hellip;</td></tr></tbody>
      </table>
    </div>
  </section>
</main>
<footer>Auto-refresh every 5 seconds &middot; data from /runs/__RUN_ID__/summary and /runs/__RUN_ID__/results</footer>
<script type="application/json" id="initial-summary">__INITIAL_SUMMARY__</script>
<script>
(function () {
  'use strict';
  var RUN_ID = __RUN_ID__;
  var POLL_MS = 5000;
  var byId = function (id) { return document.getElementById(id); };
  var initial = null;
  try { initial = JSON.parse(byId('initial-summary').textContent || 'null'); } catch (e) { initial = null; }

  function num(value) {
    var n = Number(value);
    return isFinite(n) ? n : 0;
  }
  function setText(id, value) { byId(id).textContent = String(value); }
  function fmtPct(v) { return num(v).toFixed(1) + '%'; }
  function fmtMs(v) { return num(v).toFixed(1) + ' ms'; }
  function fmtUsd(v) { return '$' + num(v).toFixed(4); }
  function cell(row, value) {
    var td = document.createElement('td');
    td.textContent = value === null || value === undefined ? '' : String(value);
    row.appendChild(td);
    return td;
  }
  function emptyRow(tbody, text, colspan) {
    var tr = document.createElement('tr');
    var td = document.createElement('td');
    td.className = 'empty';
    td.colSpan = colspan;
    td.textContent = text;
    tr.appendChild(td);
    tbody.appendChild(tr);
  }

  function renderSummary(summary) {
    if (!summary) { return; }
    setText('card-pass-rate', fmtPct(summary.pass_rate));
    setText('card-p95', fmtMs(summary.p95_latency_ms));
    setText('card-cost', fmtUsd(summary.total_cost_usd));
    var rules = summary.violations_by_rule || {};
    var keys = Object.keys(rules).sort();
    var total = 0;
    keys.forEach(function (k) { total += num(rules[k]); });
    setText('card-violations', String(total));
    setText('run-status', summary.status || 'unknown');
    setText('run-counts', num(summary.passed) + ' / ' + num(summary.total) + ' passed');
    setText('judge-errors', 'Judge errors: ' + num(summary.judge_error_count));
    var flaky = summary.flaky_cases || [];
    setText('flaky', flaky.length ? 'Flaky: ' + flaky.join(', ') : '');

    var tbody = byId('violations-body');
    tbody.textContent = '';
    if (!keys.length) {
      emptyRow(tbody, 'No violations recorded', 2);
    } else {
      keys.forEach(function (key) {
        var tr = document.createElement('tr');
        cell(tr, key);
        cell(tr, num(rules[key])).className = 'num';
        tbody.appendChild(tr);
      });
    }
  }

  function normalise(payload) {
    if (Array.isArray(payload)) { return payload; }
    if (payload && Array.isArray(payload.results)) { return payload.results; }
    if (payload && Array.isArray(payload.items)) { return payload.items; }
    return [];
  }

  function renderResults(payload) {
    var rows = normalise(payload);
    var tbody = byId('results-body');
    tbody.textContent = '';
    if (!rows.length) {
      emptyRow(tbody, 'No results yet', 6);
      return;
    }
    rows.forEach(function (row) {
      var tr = document.createElement('tr');
      var caseKey = row.case_key !== undefined && row.case_key !== null
        ? row.case_key : row.case_id;
      cell(tr, caseKey === undefined || caseKey === null ? '-' : caseKey);
      cell(tr, row.repetition === undefined || row.repetition === null
        ? '-' : row.repetition).className = 'num';
      var passed = row.passed === true;
      cell(tr, passed ? 'PASS' : 'FAIL').className = passed ? 'pass' : 'fail';
      cell(tr, fmtMs(row.latency_ms)).className = 'num';
      cell(tr, fmtUsd(row.cost_usd)).className = 'num';
      cell(tr, row.error === undefined || row.error === null ? '' : row.error);
      tbody.appendChild(tr);
    });
  }

  function poll() {
    fetch('/runs/' + RUN_ID + '/summary', {
      headers: { 'Accept': 'application/json' }, cache: 'no-store'
    }).then(function (res) {
      if (!res.ok) { throw new Error('HTTP ' + res.status); }
      return res.json();
    }).then(function (data) {
      renderSummary(data);
      setText('status', 'Live · updated ' + new Date().toLocaleTimeString());
      byId('status').className = 'live';
    }).catch(function () {
      setText('status', 'Offline — retrying');
      byId('status').className = 'offline';
    });

    fetch('/runs/' + RUN_ID + '/results', {
      headers: { 'Accept': 'application/json' }, cache: 'no-store'
    }).then(function (res) {
      return res.ok ? res.json() : null;
    }).then(function (data) {
      if (data !== null) { renderResults(data); }
    }).catch(function () { /* keep last-known results */ });
  }

  renderSummary(initial);
  poll();
  setInterval(poll, POLL_MS);
})();
</script>
</body>
</html>
"""


async def build_report_html(run_id: int, session: Any) -> str:
    """Return the self-contained dashboard page for ``run_id``.

    The current summary is embedded as JSON so the cards are populated before
    the first poll completes.
    """
    summary = await build_summary(run_id, session)
    payload = json.dumps(summary.model_dump(mode="json"), ensure_ascii=False)
    # Keep the JSON inside its <script type="application/json"> element.
    payload = (
        payload.replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
    safe_run_id = str(int(run_id))
    return (
        _PAGE.replace("__RUN_ID__", safe_run_id)
        .replace("__INITIAL_SUMMARY__", payload)
    )


async def render_report(run_id: int, session: Any) -> HTMLResponse:
    """Return the dashboard page as an ``HTMLResponse``."""
    from fastapi.responses import HTMLResponse

    return HTMLResponse(content=await build_report_html(run_id, session))
