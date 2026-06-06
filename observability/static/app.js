const state = {
  snapshot: null,
  sse: null,
  ssePaused: false,
  selectedLogSource: null,
};

function esc(v) {
  if (v === null || v === undefined) return "";
  return String(v)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fmtNum(v, suffix = "") {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "--";
  return `${Number(v).toLocaleString("en-US")}${suffix}`;
}

function fmtBps(bps) {
  if (bps === null || bps === undefined) return "sampling...";
  if (bps >= 1024 * 1024) return `${(bps / (1024 * 1024)).toFixed(2)} MB/s`;
  if (bps >= 1024) return `${(bps / 1024).toFixed(1)} KB/s`;
  return `${Math.round(bps)} B/s`;
}

function statusBadge(status) {
  const s = String(status || "UNKNOWN").toUpperCase();
  const isAccent = s.includes("ONLINE") || s === "OK" || s === "DONE" || s === "VERIFIED" || s === "VERIFIED_PASS" || s === "READY" || s === "RUNNING";
  const cls = isAccent ? "badge badge-accent" : "badge badge-muted";
  return `<span class="${cls}">[${esc(s)}]</span>`;
}

function setupTabs() {
  const buttons = document.querySelectorAll(".tab-btn");
  const panels = document.querySelectorAll(".tab-panel");
  buttons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.tab;
      buttons.forEach((b) => b.classList.toggle("active", b === btn));
      panels.forEach((p) => p.classList.toggle("active", p.id === `tab-${target}`));
    });
  });
}

function renderKpis(hw, net, tok) {
  const cpu = hw?.cpu || {};
  document.getElementById("kpi-cpu").textContent =
    cpu.utilization_pct !== null && cpu.utilization_pct !== undefined ? `${cpu.utilization_pct}%` : "--";
  document.getElementById("kpi-cpu-meta").textContent = `${cpu.logical_cores || 0} logical cores | ${cpu.name || "CPU"}`;

  const mem = hw?.memory || {};
  document.getElementById("kpi-ram").textContent = mem.available
    ? `${mem.used_gib} / ${mem.total_gib} GiB`
    : "--";
  document.getElementById("kpi-ram-meta").textContent = mem.available
    ? `${mem.used_pct}% used | PageFile ${mem.pagefile_used_mb} MB`
    : "Unavailable";

  const gpu = hw?.gpu || {};
  document.getElementById("kpi-gpu").textContent = gpu.available
    ? `${gpu.vram_used_mb} / ${gpu.vram_total_mb} MiB`
    : "[OFFLINE]";
  document.getElementById("kpi-gpu-meta").textContent = gpu.available
    ? `${gpu.name} | Util ${gpu.gpu_util_pct ?? "--"}% | ${gpu.temperature_c ?? "--"} C`
    : gpu.error || "nvidia-smi unavailable";

  const tp = net?.throughput || {};
  document.getElementById("kpi-net").textContent =
    tp.rx_bytes_per_sec !== null && tp.rx_bytes_per_sec !== undefined
      ? `RX ${fmtBps(tp.rx_bytes_per_sec)}`
      : `RX ${tp.total_rx_mb ?? "--"} MB`;
  document.getElementById("kpi-net-meta").textContent =
    tp.tx_bytes_per_sec !== null && tp.tx_bytes_per_sec !== undefined
      ? `TX ${fmtBps(tp.tx_bytes_per_sec)} | Total TX ${tp.total_tx_mb} MB`
      : `Total TX ${tp.total_tx_mb ?? "--"} MB | ${tp.source || ""}`;

  const ls = tok?.llama_server?.summary || {};
  document.getElementById("kpi-tps").textContent =
    ls.latest_eval_tps !== null && ls.latest_eval_tps !== undefined
      ? `${ls.latest_eval_tps} tok/s`
      : "0 runs";
  document.getElementById("kpi-tps-meta").textContent = ls.latest_model
    ? `${ls.latest_model} | Prompt ${ls.latest_prompt_tps ?? "--"} tok/s`
    : "No llama_server.log completions";

  const ht = tok?.hermes_tokens?.totals || {};
  const nr = tok?.nine_router?.totals || {};
  const lt = tok?.live_trace_metrics || {};
  const totalTok =
    (ht.input_tokens || 0) +
    (ht.output_tokens || 0) +
    (nr.total_tokens || 0) +
    (lt.est_prompt_tokens || 0) +
    (lt.est_output_tokens || 0);
  document.getElementById("kpi-tokens").textContent = fmtNum(totalTok);
  document.getElementById("kpi-tokens-meta").textContent =
    `Hermes ${(ht.input_tokens || 0) + (ht.output_tokens || 0)} | 9Router ${nr.total_tokens || 0} | Probes ${(lt.est_prompt_tokens || 0) + (lt.est_output_tokens || 0)}`;
}

function renderTopology(snap) {
  const wrap = document.getElementById("topology-canvas");
  const topo = snap.topology || { nodes: [], edges: [] };
  const nodeMap = {};
  (topo.nodes || []).forEach((n) => {
    nodeMap[n.id] = n;
  });

  document.getElementById("topology-updated").textContent = `Last sync: ${snap.generated_at || "--"}`;

  const renderNode = (id) => {
    const n = nodeMap[id];
    if (!n) return "";
    const onlineCls = String(n.status).toUpperCase() === "ONLINE" || String(n.status).toUpperCase() === "DONE" ? "flow-node-online" : "";
    const portStr = n.port ? `:${n.port}` : "CLI/FSM";
    const latStr = n.latency_ms !== undefined && n.latency_ms !== null ? ` | ${n.latency_ms} ms` : "";
    return `
      <div class="flow-node ${onlineCls}">
        <div class="flow-node-head">
          <span class="flow-node-title">${esc(n.label)}</span>
          ${statusBadge(n.status)}
        </div>
        <div class="flow-node-meta">${esc(portStr)}${esc(latStr)}</div>
        <div class="flow-node-meta">${esc(n.metrics || "")}</div>
      </div>
    `;
  };

  const renderArrow = (label) => `<div class="flow-arrow">--&gt;<br/><span>${esc(label)}</span></div>`;

  wrap.innerHTML = `
    <div class="flow-track">
      <div class="flow-track-label">FLOW A // PBL6 STUDENT &amp; CLI EVAL INFERENCE PIPELINE</div>
      <div class="flow-row">
        ${renderNode("student_cli")}
        ${renderArrow("HTTP / SSE")}
        ${renderNode("pbl6_fastapi")}
        ${renderArrow("GGUF or RAG")}
        ${renderNode("llama_server")}
      </div>
    </div>
    <div class="flow-track">
      <div class="flow-track-label">FLOW B // DUAL-TRACK AUTONOMOUS FINE-TUNE LOOP</div>
      <div class="flow-row">
        ${renderNode("loop_supervisor")}
        ${renderArrow("Kaggle CLI")}
        ${renderNode("kaggle_t4")}
        ${renderArrow("Staging GGUF")}
        ${renderNode("student_cli")}
      </div>
    </div>
    <div class="flow-track">
      <div class="flow-track-label">FLOW C // AGENT ROUTING, TOKEN PROXY &amp; AST CACHE</div>
      <div class="flow-row">
        ${renderNode("hermes_agents")}
        ${renderArrow(":20128/v1")}
        ${renderNode("nine_router")}
        ${renderArrow(":8787 Fail-Open")}
        ${renderNode("headroom_sidecar")}
      </div>
    </div>
  `;

  renderServiceProbes(snap.network?.endpoints || []);
}

function renderServiceProbes(endpoints) {
  const el = document.getElementById("service-probes-table");
  if (!endpoints.length) {
    el.innerHTML = `<div class="text-muted mono">No endpoints probed.</div>`;
    return;
  }
  const rows = endpoints
    .map((e) => {
      const st = e.online ? "ONLINE" : "OFFLINE";
      const detail = e.online
        ? e.detail
          ? esc(JSON.stringify(e.detail)).slice(0, 120)
          : "HTTP 200 OK"
        : esc(e.error || "Connection refused");
      return `
        <tr>
          <td>${esc(e.name)}</td>
          <td>:${esc(e.port)}</td>
          <td>${statusBadge(st)}</td>
          <td>${e.latency_ms ?? "--"} ms</td>
          <td class="text-muted">${detail}</td>
        </tr>
      `;
    })
    .join("");

  el.innerHTML = `
    <table>
      <thead>
        <tr><th>SERVICE</th><th>PORT</th><th>STATE</th><th>RTT</th><th>LIVE PROBE DETAIL</th></tr>
      </thead>
      <tbody>${rows}</tbody>
    </table>
  `;
}

function renderTokensAndSpeed(tok) {
  const ls = tok.llama_server || {};
  const sum = ls.summary || {};
  document.getElementById("llama-speed-summary").innerHTML = `
    <div class="stat-cell"><div class="stat-cell-k">COMPLETIONS</div><div class="stat-cell-v">${fmtNum(sum.total_completions || 0)}</div></div>
    <div class="stat-cell"><div class="stat-cell-k">AVG PROMPT TOK/S</div><div class="stat-cell-v">${sum.avg_prompt_tps ?? "--"}</div></div>
    <div class="stat-cell"><div class="stat-cell-k">AVG GEN TOK/S</div><div class="stat-cell-v">${sum.avg_eval_tps ?? "--"}</div></div>
    <div class="stat-cell"><div class="stat-cell-k">PROMPT + GEN TOKENS</div><div class="stat-cell-v">${fmtNum((sum.total_prompt_tokens || 0) + (sum.total_generated_tokens || 0))}</div></div>
  `;

  const timings = ls.timings || [];
  document.getElementById("llama-timings-table").innerHTML = timings.length
    ? `<table>
        <thead><tr><th>MODEL</th><th>SLOT/TASK</th><th>PROMPT TOK</th><th>PROMPT T/S</th><th>GEN TOK</th><th>GEN T/S</th><th>TOTAL MS</th></tr></thead>
        <tbody>
          ${timings
            .slice()
            .reverse()
            .map(
              (t) => `<tr>
                <td>${esc(t.model_name || "--")}</td>
                <td>${t.slot_id}/${t.task_id}</td>
                <td>${fmtNum(t.prompt_tokens)}</td>
                <td class="text-accent">${t.prompt_tps ?? "--"}</td>
                <td>${fmtNum(t.eval_tokens)}</td>
                <td class="text-accent">${t.eval_tps ?? "--"}</td>
                <td>${t.total_ms ?? "--"}</td>
              </tr>`
            )
            .join("")}
        </tbody>
      </table>`
    : `<div class="text-muted mono">No slot print_timing entries in llama_server.log yet.</div>`;

  // Hermes token ledger
  const ht = tok.hermes_tokens?.totals || {};
  document.getElementById("hermes-token-summary").innerHTML = `
    <div class="stat-cell"><div class="stat-cell-k">SESSIONS</div><div class="stat-cell-v">${fmtNum(ht.sessions || 0)}</div></div>
    <div class="stat-cell"><div class="stat-cell-k">INPUT TOKENS</div><div class="stat-cell-v">${fmtNum(ht.input_tokens || 0)}</div></div>
    <div class="stat-cell"><div class="stat-cell-k">OUTPUT TOKENS</div><div class="stat-cell-v">${fmtNum(ht.output_tokens || 0)}</div></div>
    <div class="stat-cell"><div class="stat-cell-k">REASONING TOKENS</div><div class="stat-cell-v">${fmtNum(ht.reasoning_tokens || 0)}</div></div>
    <div class="stat-cell"><div class="stat-cell-k">EST COST USD</div><div class="stat-cell-v">$${Number(ht.estimated_cost_usd || 0).toFixed(4)}</div></div>
  `;

  const profiles = tok.hermes_tokens?.profiles || [];
  const modelBreakdownRows = [];
  profiles.forEach((p) => {
    (p.model_breakdown || []).forEach((mb) => {
      modelBreakdownRows.push({ profile: p.profile, ...mb });
    });
  });

  document.getElementById("hermes-profiles-token-table").innerHTML = `
    <table>
      <thead><tr><th>PROFILE DB</th><th>SESS</th><th>MSGS</th><th>API CALLS</th><th>IN TOK</th><th>OUT TOK</th><th>REASON TOK</th><th>CACHE READ</th></tr></thead>
      <tbody>
        ${profiles
          .map(
            (p) => `<tr>
              <td>${esc(p.profile)}</td>
              <td>${p.sessions}</td>
              <td>${p.messages}</td>
              <td>${p.api_calls}</td>
              <td>${fmtNum(p.input_tokens)}</td>
              <td>${fmtNum(p.output_tokens)}</td>
              <td>${fmtNum(p.reasoning_tokens)}</td>
              <td>${fmtNum(p.cache_read_tokens)}</td>
            </tr>`
          )
          .join("")}
      </tbody>
    </table>
    ${
      modelBreakdownRows.length
        ? `<div class="table-wrap" style="margin-top:10px;">
            <table>
              <thead><tr><th>PROFILE</th><th>MODEL</th><th>PROVIDER</th><th>CALLS</th><th>IN</th><th>OUT</th><th>REASON</th></tr></thead>
              <tbody>${modelBreakdownRows
                .map(
                  (m) => `<tr>
                    <td>${esc(m.profile)}</td>
                    <td class="text-accent">${esc(m.model || "--")}</td>
                    <td>${esc(m.billing_provider || "--")}</td>
                    <td>${fmtNum(m.api_calls || 0)}</td>
                    <td>${fmtNum(m.input_tokens || 0)}</td>
                    <td>${fmtNum(m.output_tokens || 0)}</td>
                    <td>${fmtNum(m.reasoning_tokens || 0)}</td>
                  </tr>`
                )
                .join("")}</tbody>
            </table>
          </div>`
        : ""
    }
  `;

  // 9Router + Headroom
  const nr = tok.nine_router || {};
  const hr = tok.headroom || {};
  const combosHtml = (nr.combos || [])
    .map(
      (c) => `<tr>
        <td>${esc(c.name)}</td>
        <td>${esc(c.kind)}</td>
        <td>${(c.models || []).map((m) => `<span class="badge badge-muted">${esc(m)}</span>`).join(" ")}</td>
      </tr>`
    )
    .join("");
  const keysHtml = (nr.api_keys || [])
    .map((k) => `${esc(k.name)}: ${esc(k.key_masked)} (${k.is_active ? "ACTIVE" : "DISABLED"})`)
    .join(" | ");
  const provConns = nr.provider_connections || [];
  const provHtml = provConns.length
    ? provConns.map((c) => `${esc(c.provider)}/${esc(c.name || c.auth_type)} (${c.is_active ? "ACTIVE" : "OFF"})`).join(" | ")
    : `${fmtNum(nr.provider_connections_count || 0)} configured in SQLite`;
  const recentUsage = nr.recent_usage || [];
  const usageRowsHtml = recentUsage
    .slice(0, 15)
    .map(
      (u) => `<tr>
        <td>${esc(u.timestamp || "--")}</td>
        <td>${esc(u.provider || "--")}</td>
        <td class="text-accent">${esc(u.model || "--")}</td>
        <td>${fmtNum(u.promptTokens || 0)}</td>
        <td>${fmtNum(u.completionTokens || 0)}</td>
        <td>$${Number(u.cost || 0).toFixed(5)}</td>
        <td>${esc(u.status ?? "--")}</td>
      </tr>`
    )
    .join("");

  document.getElementById("router-headroom-panel").innerHTML = `
    <div class="stat-strip">
      <div class="stat-cell"><div class="stat-cell-k">9ROUTER USAGE ROWS</div><div class="stat-cell-v">${fmtNum(nr.usage_history_count || 0)}</div></div>
      <div class="stat-cell"><div class="stat-cell-k">9ROUTER TOTAL TOKENS</div><div class="stat-cell-v">${fmtNum(nr.totals?.total_tokens || 0)}</div></div>
      <div class="stat-cell"><div class="stat-cell-k">HEADROOM CACHE ROWS</div><div class="stat-cell-v">${fmtNum(hr.cached_compressions_count || 0)}</div></div>
      <div class="stat-cell"><div class="stat-cell-k">KOMPRESS WARMUP</div><div class="stat-cell-v">${hr.kompress_warmup_ms ? hr.kompress_warmup_ms + " ms" : "--"}</div></div>
    </div>
    <div class="kv-list">
      <div class="kv-k">9Router Settings</div><div class="kv-v">rtkEnabled=${esc(nr.settings?.rtk_enabled)} | headroomEnabled=${esc(nr.settings?.headroom_enabled)} | url=${esc(nr.settings?.headroom_url)} | timeout=${esc(nr.settings?.headroom_timeout_ms)}ms</div>
      <div class="kv-k">Masked API Keys</div><div class="kv-v">${keysHtml || "None"}</div>
      <div class="kv-k">Provider Conns</div><div class="kv-v">${provHtml}</div>
      <div class="kv-k">Headroom Parsers</div><div class="kv-v">${esc((hr.tree_sitter_languages || []).join(", ") || "None")}</div>
    </div>
    <div class="table-wrap" style="margin-top:10px;">
      <table>
        <thead><tr><th>COMBO</th><th>KIND</th><th>MODEL FALLBACK CHAIN</th></tr></thead>
        <tbody>${combosHtml || '<tr><td colspan="3" class="text-muted">No combos</td></tr>'}</tbody>
      </table>
    </div>
    ${
      usageRowsHtml
        ? `<details style="margin-top:10px;" open>
            <summary>RECENT 9ROUTER API CALLS (${recentUsage.length})</summary>
            <div class="table-wrap" style="padding:8px;">
              <table>
                <thead><tr><th>TIMESTAMP</th><th>PROVIDER</th><th>MODEL</th><th>IN</th><th>OUT</th><th>COST</th><th>HTTP</th></tr></thead>
                <tbody>${usageRowsHtml}</tbody>
              </table>
            </div>
          </details>`
        : ""
    }
  `;

  // Dataset & CLI Eval
  const dsEval = tok.datasets_and_eval || {};
  const dsRows = Object.entries(dsEval.datasets || {})
    .map(
      ([k, v]) => `<tr>
        <td>${esc(k)}</td>
        <td>${fmtNum(v.sample_count || 0)}</td>
        <td>${fmtNum(v.total_est_tokens || 0)}</td>
        <td>${fmtNum(v.p50_tokens || 0)}</td>
        <td class="text-accent">${fmtNum(v.p95_tokens || 0)}</td>
        <td>${fmtNum(v.max_tokens || 0)}</td>
      </tr>`
    )
    .join("");
  const evalReports = dsEval.eval_reports || [];
  const evalRowsHtml = evalReports
    .map(
      (r) => `<tr>
        <td>${esc(r.file)}</td>
        <td>${esc(r.tier || "--")} / ${esc(r.model_type || "--")}</td>
        <td>${statusBadge(r.server_online ? "ONLINE" : "OFFLINE")}</td>
        <td class="text-accent">${r.pass_rate !== undefined && r.pass_rate !== null ? (Number(r.pass_rate) * 100).toFixed(1) + "%" : "--"}</td>
        <td>${r.avg_citation_precision ?? "--"}</td>
        <td>${r.raw_llm_rate ?? "--"}</td>
        <td>${r.avg_latency_s ?? "--"}s</td>
      </tr>`
    )
    .join("");
  const audit = dsEval.enrichment_audit || {};
  const lt = tok.live_trace_metrics || {};

  document.getElementById("dataset-eval-panel").innerHTML = `
    <div class="stat-strip">
      <div class="stat-cell"><div class="stat-cell-k">HOLDOUT SHA-256</div><div class="stat-cell-v">${statusBadge(dsEval.holdout_sha256_status || "UNKNOWN")}</div></div>
      <div class="stat-cell"><div class="stat-cell-k">ENRICH ACCEPTED/REJECTED</div><div class="stat-cell-v">${audit.accepted_new_count ?? 0} / ${audit.rejected_leakage_count ?? 0}</div></div>
      <div class="stat-cell"><div class="stat-cell-k">LIVE TRACE INFERS</div><div class="stat-cell-v">${fmtNum(lt.inference_count || 0)}</div></div>
      <div class="stat-cell"><div class="stat-cell-k">AVG TRACE LATENCY</div><div class="stat-cell-v">${lt.avg_latency_ms ? lt.avg_latency_ms + " ms" : "--"}</div></div>
    </div>
    <div class="table-wrap">
      <table>
        <thead><tr><th>DATASET</th><th>SAMPLES</th><th>TOTAL EST TOK</th><th>P50 TOK</th><th>P95 TOK</th><th>MAX TOK</th></tr></thead>
        <tbody>${dsRows}</tbody>
      </table>
    </div>
    <div class="table-wrap" style="margin-top:10px;">
      <table>
        <thead><tr><th>EVAL REPORT</th><th>TIER / MODEL</th><th>LLM</th><th>PASS RATE</th><th>CIT PREC</th><th>RAW LLM</th><th>AVG LAT</th></tr></thead>
        <tbody>${evalRowsHtml || '<tr><td colspan="7" class="text-muted">No CLI eval report files in academic_governance/loop_runs/eval_reports/ yet.</td></tr>'}</tbody>
      </table>
    </div>
  `;
}

function renderAgentsAndReasoning(ag) {
  const profiles = ag.hermes_profiles || [];
  const gw = ag.gateway_state || {};
  const sl = ag.spawn_ledger || [];
  const harness = ag.antigravity_harness || {};

  const cardsHtml = profiles
    .map((p) => {
      const sessHtml = (p.sessions || []).length
        ? p.sessions
            .map((s) => {
              const targetProf = s.storage_profile_id || p.id;
              return `<div class="step-row">
                <span>${esc(s.id)} (${esc(s.model || "--")}) | msgs=${s.message_count} | in=${s.input_tokens} out=${s.output_tokens}</span>
                <button class="btn btn-view-session" type="button" data-profile-id="${esc(targetProf)}" data-session-id="${esc(s.id)}">VIEW REASONING</button>
              </div>`;
            })
            .join("")
        : `<div class="text-muted mono" style="padding:6px 0;">0 persisted sessions in ${esc(p.profile_dir)}/state.db</div>`;

      const execsHtml = (p.worker_executions || []).length
        ? `<details>
            <summary>WORKER EXECUTIONS (${p.worker_executions.length})</summary>
            <div class="table-wrap" style="padding:8px;">
              <table>
                <thead><tr><th>EXEC ID</th><th>SESSION</th><th>KIND</th><th>STATUS</th><th>SEQ</th></tr></thead>
                <tbody>${p.worker_executions
                  .map(
                    (w) => `<tr><td>${esc(w.execution_id)}</td><td>${esc(w.session_id)}</td><td>${esc(w.kind)}</td><td>${statusBadge(w.status)}</td><td>${w.last_sequence ?? "--"}</td></tr>`
                  )
                  .join("")}</tbody>
              </table>
            </div>
          </details>`
        : "";

      return `
        <div class="agent-card">
          <div class="flow-node-head">
            <span class="agent-title">${esc(p.id)}</span>
            ${statusBadge(p.config_exists ? "CONFIGURED" : "MISSING")}
          </div>
          <div class="agent-sub">${esc(p.role)}</div>
          <div class="kv-list">
            <div class="kv-k">Workstation</div><div class="kv-v">${esc(p.workstation)}</div>
            <div class="kv-k">Model Binding</div><div class="kv-v text-accent">${esc(p.model_binding)}</div>
            <div class="kv-k">Upstream URL</div><div class="kv-v">${esc(p.base_url)}</div>
            <div class="kv-k">Aux Slots / SOUL</div><div class="kv-v">${p.aux_slots_count} slots | ${(p.soul_bytes / 1024).toFixed(1)} KB SOUL.md</div>
          </div>
          <details>
            <summary>SESSIONS IN STATE.DB (${(p.sessions || []).length})</summary>
            <div style="padding:8px 10px;">${sessHtml}</div>
          </details>
          ${execsHtml}
          <details>
            <summary>SOUL.MD &amp; CONFIG.YAML (REDACTED)</summary>
            <pre class="code-block">${esc(p.soul_preview)}\n\n--- CONFIG.YAML ---\n${esc(p.config_redacted)}</pre>
          </details>
        </div>
      `;
    })
    .join("");

  const harnessCard = `
    <div class="agent-card">
      <div class="flow-node-head">
        <span class="agent-title">antigravity_ide_and_gateway</span>
        ${statusBadge(gw.gateway_state || "STANDBY")}
      </div>
      <div class="agent-sub">IDE Harness Rules + Working-Kit Sync + Hermes Multiplex Gateway</div>
      <div class="kv-list">
        <div class="kv-k">GEMINI.md</div><div class="kv-v">${harness.gemini_md_exists ? harness.gemini_md_kb + " KB" : "MISSING"} (${esc(harness.gemini_md_path)})</div>
        <div class="kv-k">Working-Kit Sync</div><div class="kv-v">harness_sync=${harness.harness_sync_exists ? "[OK]" : "[MISSING]"} | ecosystem=${harness.ecosystem_config_exists ? "[OK]" : "[MISSING]"}</div>
        <div class="kv-k">Template Loop</div><div class="kv-v">${(harness.template_loop_files || []).length} files in autonomous-finetune-loop</div>
        <div class="kv-k">Gateway PID</div><div class="kv-v">${esc(gw.pid ?? "--")} | Served: ${esc((gw.served_profiles || []).join(", "))}</div>
        <div class="kv-k">Spawn Ledger</div><div class="kv-v">${sl.length} recorded CLI spawns</div>
      </div>
      <details>
        <summary>SPAWN LEDGER, HARNESS &amp; WORKING-KIT CONFIG</summary>
        <pre class="code-block">${esc(JSON.stringify({ gateway_state: gw, spawn_ledger: sl, harness_files: harness.source_truth_files, template_loop_files: harness.template_loop_files }, null, 2))}${harness.rules_config_redacted ? "\n\n--- WORKING-KIT rules/config.yaml (REDACTED) ---\n" + esc(harness.rules_config_redacted) : ""}</pre>
      </details>
    </div>
  `;

  document.getElementById("agent-roster-panel").innerHTML = `<div class="agent-grid">${cardsHtml}${harnessCard}</div>`;

  // LoopSupervisor
  const ls = ag.loop_supervisor || {};
  const st = ls.state || {};
  const historyHtml = (st.history || [])
    .slice()
    .reverse()
    .map((c) => {
      const steps = c.steps || {};
      const stepRows = Object.entries(steps)
        .map(
          ([k, v]) => `<div class="step-row">
            <span class="text-accent">${esc(k.toUpperCase())}</span>
            <span class="text-muted" style="max-width:75%;text-align:right;">${esc(JSON.stringify(v)).slice(0, 180)}</span>
          </div>`
        )
        .join("");
      return `
        <div class="cycle-card">
          <div class="flow-node-head">
            <span class="mono">CYCLE #${esc(c.cycle)}</span>
            ${statusBadge(c.error ? "FAIL" : "RECORDED")}
          </div>
          ${stepRows}
          <details>
            <summary>RAW CYCLE JSON</summary>
            <pre class="code-block">${esc(JSON.stringify(c, null, 2))}</pre>
          </details>
        </div>
      `;
    })
    .join("");

  const promptsHtml = (ls.worker_prompts || [])
    .map(
      (wp) => `<details>
        <summary>WORKER PROMPT: ${esc(wp.cycle_dir)} / ${esc(wp.file)} (${esc(wp.modified_at)})</summary>
        <pre class="code-block">${esc(wp.content)}</pre>
      </details>`
    )
    .join("");

  const kaggleHtml = (ls.kaggle_cycles || []).length
    ? `<details>
        <summary>KAGGLE TRACK A BUNDLES (${ls.kaggle_cycles.length})</summary>
        <pre class="code-block">${esc(JSON.stringify(ls.kaggle_cycles, null, 2))}</pre>
      </details>`
    : "";

  document.getElementById("loop-supervisor-panel").innerHTML = `
    <div class="stat-strip">
      <div class="stat-cell"><div class="stat-cell-k">CYCLE</div><div class="stat-cell-v">${esc(st.cycle ?? 0)}</div></div>
      <div class="stat-cell"><div class="stat-cell-k">PHASE</div><div class="stat-cell-v">${esc(st.phase ?? "INIT")}</div></div>
      <div class="stat-cell"><div class="stat-cell-k">STATUS</div><div class="stat-cell-v">${statusBadge(st.status || "IDLE")}</div></div>
      <div class="stat-cell"><div class="stat-cell-k">HERMES TOKENS</div><div class="stat-cell-v">${fmtNum(st.hermes_tokens_used || 0)}</div></div>
    </div>
    <div class="kv-list" style="margin-bottom:10px;">
      <div class="kv-k">Last Verification</div><div class="kv-v">${esc(st.last_verification || "--")}</div>
      <div class="kv-k">Weak Archetypes</div><div class="kv-v">${esc((st.last_weak_archetypes || []).join(", ") || "None")}</div>
      <div class="kv-k">Next Action</div><div class="kv-v">${esc(st.next_action || "--")}</div>
    </div>
    ${historyHtml || '<div class="text-muted mono">No cycles recorded yet.</div>'}
    ${promptsHtml}
    ${kaggleHtml}
  `;

  // PROGRESS.md
  const prog = ag.progress || {};
  const anchorRows = Object.entries(prog.anchor || {})
    .map(([k, v]) => `<div class="kv-k">${esc(k)}</div><div class="kv-v">${esc(v)}</div>`)
    .join("");
  const tasksHtml = (prog.tasks || []).length
    ? `<details style="margin-bottom:10px;">
        <summary>DEFAULT-FAIL CONTRACT TABLE (${prog.tasks.length} TASKS)</summary>
        <div class="table-wrap" style="padding:8px;">
          <table>
            <thead><tr><th>ID</th><th>TASK</th><th>STATE</th><th>EXIT</th><th>TIMESTAMP</th></tr></thead>
            <tbody>${prog.tasks
              .map(
                (t) => `<tr>
                  <td class="text-accent">${esc(t.id)}</td>
                  <td>${esc(t.name)}</td>
                  <td>${statusBadge(t.status)}</td>
                  <td>${esc(t.exit_code)}</td>
                  <td>${esc(t.timestamp)}</td>
                </tr>`
              )
              .join("")}</tbody>
          </table>
        </div>
      </details>`
    : "";
  const logHtml = (prog.handoff_logs || [])
    .map(
      (h) => `<div class="cycle-card">
        <div class="flow-node-head">
          <span class="mono text-accent">${esc(h.timestamp)} // ${esc(h.agent)}</span>
        </div>
        <div class="mono" style="margin-top:4px;">${esc(h.summary)}</div>
        ${(h.details || []).length ? `<pre class="code-block" style="margin-top:6px;">${esc(h.details.join("\n"))}</pre>` : ""}
      </div>`
    )
    .join("");

  document.getElementById("progress-panel").innerHTML = `
    <div class="kv-list" style="margin-bottom:10px;">${anchorRows}</div>
    ${tasksHtml}
    ${logHtml}
  `;
}

window.__openSessionTranscript = async (profileId, sessionId) => {
  const card = document.getElementById("session-transcript-card");
  const title = document.getElementById("session-transcript-title");
  const body = document.getElementById("session-transcript-body");
  card.style.display = "block";
  title.textContent = `TRANSCRIPT // ${profileId} / ${sessionId}`;
  body.innerHTML = `<div class="mono text-muted">Loading session messages...</div>`;
  try {
    const res = await fetch(`/api/observer/agent-session/${encodeURIComponent(profileId)}/${encodeURIComponent(sessionId)}`);
    const data = await res.json();
    if (!res.ok) {
      body.innerHTML = `<div class="mono text-muted">${esc(data.detail || "Failed to load")}</div>`;
      return;
    }
    const msgs = data.messages || [];
    body.innerHTML = msgs
      .map(
        (m) => `<div class="trace-item" style="margin-bottom:8px;">
          <div class="trace-head">
            <span class="text-accent">[${esc(m.role)}] ${esc(m.tool_name || "")}</span>
            <span class="text-muted">tokens=${m.token_count ?? "--"} | finish=${esc(m.finish_reason || "--")}</span>
          </div>
          ${m.reasoning || m.reasoning_content ? `<details open><summary>REASONING</summary><pre class="code-block">${esc(m.reasoning || m.reasoning_content)}</pre></details>` : ""}
          ${m.tool_calls ? `<details><summary>TOOL CALLS</summary><pre class="code-block">${esc(m.tool_calls)}</pre></details>` : ""}
          <pre class="code-block" style="border-top:none;">${esc(m.content || "")}</pre>
        </div>`
      )
      .join("");
  } catch (err) {
    body.innerHTML = `<div class="mono text-muted">Error: ${esc(err.message)}</div>`;
  }
};

function renderNetwork(net) {
  const tp = net.throughput || {};
  document.getElementById("net-source-meta").textContent = tp.source || "--";
  const adaptersHtml = (tp.adapters || [])
    .map(
      (a) => `<tr>
        <td>${esc(a.name)}</td>
        <td>${fmtNum(a.rx_mb)} MB</td>
        <td>${fmtNum(a.tx_mb)} MB</td>
        <td>${fmtNum(a.rx_packets)}</td>
        <td>${fmtNum(a.tx_packets)}</td>
      </tr>`
    )
    .join("");

  document.getElementById("net-throughput-panel").innerHTML = `
    <div class="stat-strip">
      <div class="stat-cell"><div class="stat-cell-k">RX RATE</div><div class="stat-cell-v text-accent">${fmtBps(tp.rx_bytes_per_sec)}</div></div>
      <div class="stat-cell"><div class="stat-cell-k">TX RATE</div><div class="stat-cell-v text-accent">${fmtBps(tp.tx_bytes_per_sec)}</div></div>
      <div class="stat-cell"><div class="stat-cell-k">TOTAL RX</div><div class="stat-cell-v">${fmtNum(tp.total_rx_mb)} MB</div></div>
      <div class="stat-cell"><div class="stat-cell-k">TOTAL TX</div><div class="stat-cell-v">${fmtNum(tp.total_tx_mb)} MB</div></div>
    </div>
    <div class="table-wrap">
      <table>
        <thead><tr><th>INTERFACE</th><th>RX TOTAL</th><th>TX TOTAL</th><th>RX PKTS</th><th>TX PKTS</th></tr></thead>
        <tbody>${adaptersHtml || '<tr><td colspan="5" class="text-muted">Aggregate counters only (netstat -e)</td></tr>'}</tbody>
      </table>
    </div>
  `;

  const sc = net.sockets?.state_counts || {};
  const pm2 = net.pm2 || {};
  const statesStr = Object.entries(sc)
    .map(([k, v]) => `<div class="stat-cell"><div class="stat-cell-k">${esc(k)}</div><div class="stat-cell-v">${v}</div></div>`)
    .join("");
  const pm2Rows = (pm2.apps || [])
    .map(
      (a) => `<tr>
        <td>${esc(a.name)}</td>
        <td>${statusBadge(a.status)}</td>
        <td>${esc(a.pid)}</td>
        <td>${a.memory_mb} MB</td>
        <td>${a.restarts}</td>
      </tr>`
    )
    .join("");

  document.getElementById("net-states-pm2-panel").innerHTML = `
    <div class="stat-strip">${statesStr || '<div class="text-muted mono">No TCP states</div>'}</div>
    <div class="table-wrap">
      <table>
        <thead><tr><th>PM2 APP</th><th>STATUS</th><th>PID</th><th>MEM</th><th>RESTARTS</th></tr></thead>
        <tbody>${pm2Rows || `<tr><td colspan="5" class="text-muted">${esc(pm2.note || "No active PM2 processes")}</td></tr>`}</tbody>
      </table>
    </div>
  `;

  const sysSock = net.sockets?.system_sockets || [];
  document.getElementById("system-sockets-table").innerHTML = sysSock.length
    ? `<table>
        <thead><tr><th>SERVICE</th><th>LOCAL</th><th>REMOTE</th><th>STATE</th><th>PID</th><th>PROCESS</th></tr></thead>
        <tbody>${sysSock
          .map(
            (s) => `<tr>
              <td>${esc(s.service)}</td>
              <td>${esc(s.local)}</td>
              <td>${esc(s.remote)}</td>
              <td>${statusBadge(s.state)}</td>
              <td>${s.pid}</td>
              <td>${esc(s.process)}</td>
            </tr>`
          )
          .join("")}</tbody>
      </table>`
    : `<div class="text-muted mono">No active TCP bindings found on :8000, :8088, :20128, :8787, :5173, :8099.</div>`;

  const extSock = net.sockets?.external_established || [];
  document.getElementById("external-sockets-table").innerHTML = extSock.length
    ? `<table>
        <thead><tr><th>LOCAL</th><th>REMOTE</th><th>STATE</th><th>PID</th><th>PROCESS</th></tr></thead>
        <tbody>${extSock
          .map(
            (s) => `<tr>
              <td>${esc(s.local)}</td>
              <td>${esc(s.remote)}</td>
              <td>${statusBadge(s.state)}</td>
              <td>${s.pid}</td>
              <td>${esc(s.process)}</td>
            </tr>`
          )
          .join("")}</tbody>
      </table>`
    : `<div class="text-muted mono">No external ESTABLISHED connections right now.</div>`;
}

function renderInfrastructure(hw) {
  const cpu = hw.cpu || {};
  const mem = hw.memory || {};
  const gpu = hw.gpu || {};
  const stor = hw.storage || {};
  const rt = hw.runtimes || {};

  document.getElementById("infra-compute-panel").innerHTML = `
    <div class="kv-list">
      <div class="kv-k">CPU</div><div class="kv-v">${esc(cpu.name)} (${cpu.logical_cores} threads) — <span class="text-accent">${cpu.utilization_pct ?? "--"}%</span></div>
      <div class="kv-k">Physical RAM</div><div class="kv-v">${mem.used_gib ?? "--"} / ${mem.total_gib ?? "--"} GiB (${mem.used_pct ?? "--"}%)</div>
      <div class="kv-k">GPU Hardware</div><div class="kv-v">${gpu.available ? `${esc(gpu.name)} (Driver ${esc(gpu.driver_version)})` : esc(gpu.error || "Unavailable")}</div>
      <div class="kv-k">GPU VRAM</div><div class="kv-v">${gpu.available ? `${gpu.vram_used_mb} / ${gpu.vram_total_mb} MiB (${gpu.vram_used_pct}% used, ${gpu.vram_free_mb} MiB free)` : "--"}</div>
      <div class="kv-k">GPU Metrics</div><div class="kv-v">${gpu.available ? `Util=${gpu.gpu_util_pct ?? "--"}% | Temp=${gpu.temperature_c ?? "--"} C | Power=${gpu.power_draw_w ?? "--"} W` : "--"}</div>
    </div>
    <div class="meter" style="margin-top:10px;"><div class="meter-fill" style="width:${Math.min(100, cpu.utilization_pct || 0)}%"></div></div>
    <div class="meter"><div class="meter-fill" style="width:${Math.min(100, mem.used_pct || 0)}%"></div></div>
    <div class="meter"><div class="meter-fill" style="width:${Math.min(100, gpu.vram_used_pct || 0)}%"></div></div>
    ${
      gpu.compute_apps && gpu.compute_apps.length
        ? `<div class="table-wrap" style="margin-top:10px;"><table><thead><tr><th>CUDA PID</th><th>PROCESS</th><th>VRAM</th></tr></thead><tbody>${gpu.compute_apps
            .map((c) => `<tr><td>${c.pid}</td><td>${esc(c.process_name)}</td><td>${c.used_vram_mb} MiB</td></tr>`)
            .join("")}</tbody></table></div>`
        : ""
    }
  `;

  const diskRows = (stor.disks || [])
    .map((d) => `<tr><td>${esc(d.drive)}</td><td>${d.used_gb} / ${d.total_gb} GB</td><td>${d.free_gb} GB</td><td>${d.used_pct}%</td></tr>`)
    .join("");
  const ggufRows = (stor.gguf_models || [])
    .map((g) => `<tr><td>${esc(g.relative_path)}</td><td>${g.size_mb} MB</td><td>${g.is_staging ? "STAGING" : "ACTIVE"}</td></tr>`)
    .join("");

  document.getElementById("infra-storage-panel").innerHTML = `
    <div class="kv-list" style="margin-bottom:10px;">
      <div class="kv-k">llama-server.exe</div><div class="kv-v">${stor.llama_server_bin_exists ? "[OK]" : "[MISSING]"} | CUDA DLLs: ${esc((stor.cuda_dlls || []).join(", ") || "None")}</div>
      <div class="kv-k">law_corpus.db</div><div class="kv-v">${stor.law_corpus_db_kb} KB</div>
      <div class="kv-k">Venvs / CLI</div><div class="kv-v">pbl6=${rt.pbl6_venv_ok} | hermes=${rt.hermes_env_ok} | headroom=${rt.headroom_env_ok} | kaggle=${rt.kaggle_cli_available} (creds=${rt.kaggle_credentials_configured})</div>
    </div>
    <div class="table-wrap">
      <table><thead><tr><th>DRIVE</th><th>USED / TOTAL</th><th>FREE</th><th>%</th></tr></thead><tbody>${diskRows}</tbody></table>
    </div>
    <div class="table-wrap" style="margin-top:10px;">
      <table><thead><tr><th>GGUF WEIGHT</th><th>SIZE</th><th>TIER</th></tr></thead><tbody>${ggufRows || '<tr><td colspan="3" class="text-muted">No .gguf files found</td></tr>'}</tbody></table>
    </div>
  `;

  const procs = hw.processes || [];
  document.getElementById("infra-processes-table").innerHTML = procs.length
    ? `<table>
        <thead><tr><th>PID</th><th>PPID</th><th>NAME</th><th>ROLE</th><th>RSS MB</th><th>CPU S</th><th>COMMAND LINE (REDACTED)</th></tr></thead>
        <tbody>${procs
          .map(
            (p) => `<tr>
              <td>${p.pid}</td>
              <td>${p.ppid}</td>
              <td>${esc(p.name)}</td>
              <td class="text-accent">${esc(p.role)}</td>
              <td>${p.rss_mb}</td>
              <td>${p.cpu_s}</td>
              <td class="text-muted" style="max-width:480px;word-break:break-all;">${esc(p.command_line)}</td>
            </tr>`
          )
          .join("")}</tbody>
      </table>`
    : `<div class="text-muted mono">No matching processes running.</div>`;
}

function renderTraces(traces) {
  const el = document.getElementById("traces-list");
  document.getElementById("traces-count-meta").textContent = `${traces.length} events`;
  if (!traces.length) {
    el.innerHTML = `<div class="text-muted mono">No events recorded in telemetry_events.jsonl yet. Run a probe or PBL6 query to capture live step traces.</div>`;
    return;
  }
  el.innerHTML = traces
    .map(
      (t) => `<div class="trace-item">
        <div class="trace-head">
          <span><span class="text-accent">${esc(t.actor)}</span> // ${esc(t.event_type)} (${esc(t.source)})</span>
          <span>${statusBadge(t.status)} <span class="text-muted">${esc(t.ts)}</span></span>
        </div>
        <div class="trace-body">
          ${t.payload?.query_preview ? `<div>Query: ${esc(t.payload.query_preview)}</div>` : ""}
          ${t.payload?.archetype ? `<div>Archetype: ${esc(t.payload.archetype)} | Latency: ${t.payload.latency_ms ?? "--"} ms | Est Tokens: in=${t.payload.est_prompt_tokens ?? "--"} out=${t.payload.est_output_tokens ?? "--"}</div>` : ""}
          ${t.payload?.model_source ? `<div>Source: ${esc(t.payload.model_source)} | RawLLM=${t.payload.raw_llm_used} | Fallback=${esc(t.payload.fallback_reason || "none")} | Guardrail=${esc(t.payload.guardrail_status)} (${t.payload.citation_precision})</div>` : ""}
          ${t.payload?.think_preview ? `<div class="text-muted">Think: ${esc(t.payload.think_preview)}</div>` : ""}
          <details>
            <summary>RAW TRACE JSON</summary>
            <pre class="code-block">${esc(JSON.stringify(t.payload, null, 2))}</pre>
          </details>
        </div>
      </div>`
    )
    .join("");
}

function populateLogSources(sources) {
  const sel = document.getElementById("log-source-select");
  const prev = state.selectedLogSource || sel.value;
  sel.innerHTML = (sources || [])
    .map(
      (s) =>
        `<option value="${esc(s.id)}">${esc(s.label)} [${s.exists ? s.size_kb + " KB" : "MISSING"}]</option>`
    )
    .join("");
  if (prev && sources.some((s) => s.id === prev)) {
    sel.value = prev;
  } else if (sources.length) {
    sel.value = sources[0].id;
  }
  state.selectedLogSource = sel.value;
}

async function fetchSelectedLog() {
  const source = document.getElementById("log-source-select").value;
  const tail = document.getElementById("log-tail-select").value;
  const q = document.getElementById("log-search-input").value;
  state.selectedLogSource = source;
  try {
    const url = `/api/observer/logs?source=${encodeURIComponent(source)}&tail=${encodeURIComponent(tail)}&q=${encodeURIComponent(q)}`;
    const res = await fetch(url);
    const data = await res.json();
    const log = data.log || {};
    const info = log.info || {};
    document.getElementById("log-meta-bar").textContent =
      `${info.path || "--"} | exists=${info.exists} | total_lines=${log.total_lines ?? 0} | matched=${log.matched_lines ?? 0} | modified=${info.modified_at || "--"}`;
    document.getElementById("log-viewer").textContent =
      (log.lines && log.lines.length) ? log.lines.join("\n") : "[EMPTY OR NO MATCHING LINES]";
  } catch (err) {
    document.getElementById("log-meta-bar").textContent = `Log fetch failed: ${err.message}`;
  }
}

async function loadFullSnapshot() {
  try {
    const res = await fetch("/api/observer/snapshot");
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    const snap = await res.json();
    state.snapshot = snap;
    renderKpis(snap.hardware, snap.network, snap.tokens_and_speed);
    renderTopology(snap);
    renderTokensAndSpeed(snap.tokens_and_speed);
    renderAgentsAndReasoning(snap.agents);
    renderNetwork(snap.network);
    renderInfrastructure(snap.hardware);
    renderTraces(snap.traces || []);
    populateLogSources(snap.log_sources || []);
    await fetchSelectedLog();
  } catch (err) {
    document.getElementById("topology-updated").textContent = `Snapshot sync error: ${err.message}`;
  }
}

function syncTopologyWithLiveEndpoints(snap, endpoints, ts) {
  if (!snap || !snap.topology || !Array.isArray(snap.topology.nodes)) return;
  const epByPort = {};
  (endpoints || []).forEach((e) => {
    epByPort[e.port] = e;
  });
  snap.generated_at = ts || snap.generated_at;
  snap.topology.nodes.forEach((n) => {
    if (n.port && epByPort[n.port]) {
      const ep = epByPort[n.port];
      n.status = ep.online ? "ONLINE" : (n.id === "headroom_sidecar" ? "OFFLINE (FAIL-OPEN)" : "OFFLINE");
      n.latency_ms = ep.latency_ms;
    }
  });
}

function startSseStream() {
  if (state.sse) {
    state.sse.close();
  }
  const badge = document.getElementById("sse-badge");
  const sse = new EventSource("/api/observer/stream");
  state.sse = sse;

  sse.onmessage = (ev) => {
    if (state.ssePaused) return;
    try {
      const msg = JSON.parse(ev.data);
      if (msg.error) return;
      if (state.snapshot) {
        state.snapshot.hardware.cpu = msg.cpu;
        state.snapshot.hardware.memory = msg.memory;
        state.snapshot.hardware.gpu = msg.gpu;
        state.snapshot.hardware.processes = msg.processes;
        state.snapshot.network.endpoints = msg.endpoints;
        state.snapshot.network.throughput = msg.throughput;
        if (state.snapshot.network.sockets) {
          state.snapshot.network.sockets.state_counts = msg.socket_states;
          if (Array.isArray(msg.system_sockets)) {
            state.snapshot.network.sockets.system_sockets = msg.system_sockets;
          }
          if (Array.isArray(msg.external_established)) {
            state.snapshot.network.sockets.external_established = msg.external_established;
          }
        }
        if (msg.llama_summary && state.snapshot.tokens_and_speed?.llama_server) {
          state.snapshot.tokens_and_speed.llama_server.summary = msg.llama_summary;
        }
        state.snapshot.tokens_and_speed.live_trace_metrics = msg.live_trace_metrics;
        syncTopologyWithLiveEndpoints(state.snapshot, msg.endpoints || [], msg.ts);
        renderKpis(state.snapshot.hardware, state.snapshot.network, state.snapshot.tokens_and_speed);
        renderTopology(state.snapshot);
        renderNetwork(state.snapshot.network);
        renderInfrastructure(state.snapshot.hardware);
        if (Array.isArray(msg.traces)) {
          renderTraces(msg.traces);
        }
      }
      badge.textContent = "[LIVE SSE]";
    } catch (_) {
      // ignore malformed chunk
    }
  };

  sse.onerror = () => {
    badge.textContent = "[SSE RECONNECTING]";
  };
}

async function runPreflightProbe() {
  const out = document.getElementById("probe-output");
  const modelSize = document.getElementById("probe-model-size").value;
  const probeWsl = document.getElementById("probe-wsl").checked;
  out.textContent = "Executing 0-token hardware_preflight...";
  try {
    const res = await fetch("/api/observer/probe/preflight", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model_size: modelSize, probe_wsl: probeWsl }),
    });
    const data = await res.json();
    out.textContent = JSON.stringify(data, null, 2);
    const tracesRes = await fetch("/api/observer/traces?limit=40");
    const tracesData = await tracesRes.json();
    renderTraces(tracesData.traces || []);
  } catch (err) {
    out.textContent = `Preflight probe failed: ${err.message}`;
  }
}

async function runInferenceProbe() {
  const out = document.getElementById("probe-output");
  const query = document.getElementById("probe-query").value.trim();
  const modelType = document.getElementById("probe-infer-model").value;
  if (!query) {
    out.textContent = "[WARN] Query is empty. Enter a legal question to run the live X-Ray probe.";
    return;
  }
  out.textContent = "Running live RAG + Solver + GGUF/Fallback + Guardrail probe...";
  try {
    const res = await fetch("/api/observer/probe/inference", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, model_type: modelType }),
    });
    const data = await res.json();
    if (!res.ok) {
      out.textContent = `HTTP ${res.status}: ${JSON.stringify(data, null, 2)}`;
      return;
    }
    const tel = data.result?.telemetry || {};
    const ragHits = (data.rag?.hits || [])
      .map((h) => `[#${h.rank}] ${h.article_id} (${h.law_code}) rrf=${h.rrf_score}`)
      .join(" | ");
    const gr = tel.guardrail || {};
    const stageSummary = [
      `STAGE 1 // PREPROCESS (${data.latency_ms} ms total): ${data.preprocessed_query}`,
      `STAGE 2 // HYBRID RAG (${data.rag?.latency_ms ?? "--"} ms, ${data.rag?.sparse_engine || ""}+${data.rag?.dense_engine || ""}): ${ragHits || "no hits"}`,
      `STAGE 3 // MODEL & SOLVER: source=${tel.model_source || "--"} | archetype=${tel.archetype || "--"} | raw_llm=${tel.raw_llm_used} | fallback=${tel.fallback_reason || "none"}`,
      `STAGE 4 // GUARDRAIL: status=${gr.status || "--"} | precision=${gr.precision ?? "--"} | overwritten=${tel.guardrail_overwritten}`,
      `--- THINK PREVIEW ---\n${(data.result?.think || "").slice(0, 600)}`,
      `--- RAW PROBE JSON ---\n${JSON.stringify(data, null, 2)}`,
    ].join("\n");
    out.textContent = stageSummary;
    const tracesRes = await fetch("/api/observer/traces?limit=40");
    const tracesData = await tracesRes.json();
    renderTraces(tracesData.traces || []);
  } catch (err) {
    out.textContent = `Inference probe failed: ${err.message}`;
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  setupTabs();
  document.getElementById("btn-refresh").addEventListener("click", loadFullSnapshot);
  document.getElementById("btn-fetch-log").addEventListener("click", fetchSelectedLog);
  document.getElementById("log-source-select").addEventListener("change", fetchSelectedLog);
  document.getElementById("log-search-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      fetchSelectedLog();
    }
  });
  document.getElementById("agent-roster-panel").addEventListener("click", (e) => {
    const btn = e.target.closest(".btn-view-session");
    if (btn && btn.dataset.profileId && btn.dataset.sessionId) {
      window.__openSessionTranscript(btn.dataset.profileId, btn.dataset.sessionId);
    }
  });
  document.getElementById("btn-run-preflight").addEventListener("click", runPreflightProbe);
  document.getElementById("btn-run-inference").addEventListener("click", runInferenceProbe);
  document.getElementById("btn-close-transcript").addEventListener("click", () => {
    document.getElementById("session-transcript-card").style.display = "none";
  });
  document.getElementById("btn-toggle-sse").addEventListener("click", (e) => {
    state.ssePaused = !state.ssePaused;
    e.target.textContent = state.ssePaused ? "RESUME STREAM" : "PAUSE STREAM";
    document.getElementById("sse-badge").textContent = state.ssePaused ? "[PAUSED]" : "[LIVE SSE]";
  });

  await loadFullSnapshot();
  startSseStream();
});
