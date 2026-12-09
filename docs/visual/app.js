"use strict";
/* Interactive figures for fi-job-contract, drawn from FACTS in facts.js using Kit helpers. */
{
  const { $, $$, esc, md, press } = Kit;

  function fitMinHeight(el, renderAll) {
    const prev = el.innerHTML;
    let maxH = 0;
    for (const html of renderAll()) {
      el.innerHTML = html;
      maxH = Math.max(maxH, el.offsetHeight);
    }
    el.innerHTML = prev;
    if (maxH > 0) el.style.minHeight = `${maxH}px`;
  }

  /* 1. Execution lifecycle (lanes + stepper) */
  Kit.lanes($("#execfig"), FACTS.execution);
  Kit.stepper($("#execution figure"), {
    steps: FACTS.execution.steps,
    questions: [
      ["What happens", "what"],
      ["Code and contract", "code"],
      ["On disk", "disk"],
      ["If it fails", "fail"],
    ],
  });

  /* 2. Exit codes and pod classification */
  const KNOWN_PHASES = new Set(["started", "loaded", "publishing", "done"]);
  const OUTCOME_TO_EXIT = {
    ok: 0,
    error: 1,
    usage: 2,
    not_ready: 3,
    unavailable: 4,
    invalid_data: 5,
    partial_publish: 6,
    partial_rejected: 7,
  };
  const IMAGE_PULL = new Set(["ImagePullBackOff", "ErrImagePull"]);
  const CONFIG_ERR = new Set(["CreateContainerConfigError", "CreateContainerError", "InvalidImageName"]);

  function parseStatusJS(st) {
    if (!st.has_status) return { status: null, note: "No termination status payload present." };
    const phase = st.phase;
    if (!phase) return { status: null, note: "Empty phase rejected." };
    let sideEffects = st.side_effects;
    let downgraded = false;
    if (!KNOWN_PHASES.has(phase) && sideEffects === "none") {
      sideEffects = "unknown";
      downgraded = true;
    }
    const exitNum = st.exit_code === "" ? null : Number(st.exit_code);
    const payloadExit = exitNum !== null && [0, 1, 2, 3, 4, 5, 6, 7].includes(exitNum) ? exitNum : null;
    const outcome = st.outcome || null;
    if (phase === "done") {
      if (!outcome || payloadExit === null || !(outcome in OUTCOME_TO_EXIT) || OUTCOME_TO_EXIT[outcome] !== payloadExit) {
        return {
          status: null,
          note: "Invalid phase='done' payload (requires matching outcome and exit_code). parse_termination_status returns None.",
        };
      }
    } else if (outcome && payloadExit !== null && outcome in OUTCOME_TO_EXIT && OUTCOME_TO_EXIT[outcome] !== payloadExit) {
      return { status: null, note: "Outcome disagrees with exit_code. parse_termination_status returns None." };
    }
    return {
      status: {
        schema_version: 1,
        phase,
        outcome,
        exit_code: payloadExit,
        side_effects: sideEffects,
        summary: st.summary || "",
      },
      downgraded,
      note: downgraded
        ? `Phase '${phase}' is outside KNOWN_PHASES, so side_effects is downgraded from 'none' to 'unknown'.`
        : "Valid v1 TerminationStatus payload.",
    };
  }

  function disruptionVerdict(reason, status, retrySafe) {
    const prePublish = status !== null && (status.phase === "started" || status.phase === "loaded") && status.side_effects === "none";
    if (prePublish || retrySafe) {
      const detail = prePublish ? `${reason}; proven before publishing` : `${reason}; job is retry_safe`;
      return { action: "retry", category: "pod_disrupted", reason: detail, status };
    }
    return { action: "fail", category: "pod_disrupted", reason: `${reason}; side effects unknown and job is not retry_safe`, status };
  }

  function classifyPodJS(st) {
    const parsed = parseStatusJS(st);
    const status = parsed.status;
    const exitCode = st.exit_code === "" ? null : Number(st.exit_code);

    if (st.vanished) {
      return st.retry_safe
        ? { rule: "Rule 1: pod vanished (404)", action: "retry", category: "pod_vanished", reason: "pod disappeared from cluster (404); job is retry_safe", parsed }
        : { rule: "Rule 1: pod vanished (404)", action: "fail", category: "pod_vanished", reason: "pod disappeared from cluster (404) and job is not retry_safe", parsed };
    }
    if (st.disruption_target) {
      return { rule: "Rule 2: DisruptionTarget condition", ...disruptionVerdict("pod marked DisruptionTarget by Kubernetes", status, st.retry_safe), parsed };
    }
    if (st.pod_reason === "Evicted") {
      return {
        rule: "Rule 3: Evicted without DisruptionTarget",
        action: "fail",
        category: "ephemeral_storage_evicted",
        reason: "pod evicted without DisruptionTarget (exceeded ephemeral-storage/emptyDir limit)",
        parsed,
      };
    }
    if (IMAGE_PULL.has(st.waiting_reason)) {
      return {
        rule: "Rule 4: image pull waiting reason",
        action: "retry",
        category: "image_pull_error",
        reason: `container failed to pull image (${st.waiting_reason}); container never started`,
        parsed,
      };
    }
    if (CONFIG_ERR.has(st.waiting_reason)) {
      return {
        rule: "Rule 5: container config waiting reason",
        action: "fail",
        category: "container_config_error",
        reason: `container configuration error (${st.waiting_reason})`,
        parsed,
      };
    }
    if (st.terminated_reason === "OOMKilled") {
      return {
        rule: "Rule 6: OOMKilled",
        action: "fail",
        category: "oom_killed",
        reason: "container terminated with OOMKilled (137); review compute_profile",
        parsed,
      };
    }
    if (exitCode === 137) {
      return { rule: "Rule 7: SIGKILL (137) without OOMKilled", ...disruptionVerdict("container received SIGKILL (137) without OOMKilled", status, st.retry_safe), parsed };
    }
    if (exitCode === 143) {
      return {
        rule: "Rule 8: SIGTERM (143) without DisruptionTarget",
        action: "fail",
        category: "terminated_sigterm",
        reason: "container received SIGTERM (143) without DisruptionTarget (timeout or cancel)",
        parsed,
      };
    }
    if (exitCode === 0) {
      return {
        rule: "Rule 9: clean exit 0",
        action: "succeed",
        category: "ok",
        reason: status && status.summary ? status.summary : "job succeeded",
        parsed,
      };
    }
    if (!status || status.phase !== "done" || status.exit_code !== exitCode) {
      return {
        rule: "Rule 10: non-zero exit without matching done status",
        action: "fail",
        category: "unclassified_error",
        reason: `container exited with code=${exitCode === null ? "None" : exitCode} without a matching termination status payload`,
        parsed,
      };
    }
    if (exitCode === 3 && status.outcome === "not_ready") {
      return { rule: "Rule 10: exit 3 not_ready", action: "reschedule", category: "not_ready", reason: status.summary || "upstream data not ready", parsed };
    }
    if (exitCode === 4 && status.outcome === "unavailable") {
      if (status.side_effects === "none") {
        return { rule: "Rule 10: exit 4 unavailable (no side effects)", action: "retry", category: "unavailable", reason: status.summary || "transient dependency outage before writes", parsed };
      }
      return {
        rule: "Rule 10: exit 4 unavailable with side effects",
        action: "fail",
        category: "partial_publish",
        reason: `unavailable reported with side_effects='${status.side_effects}'; refusing automatic retry`,
        parsed,
      };
    }
    if (exitCode === 7 && status.outcome === "partial_rejected") {
      return { rule: "Rule 10: exit 7 partial_rejected", action: "succeed_warn", category: "partial_rejected", reason: status.summary || "completed with rejected portfolios", parsed };
    }
    return {
      rule: "Rule 10: non-zero application exit",
      action: "fail",
      category: status.outcome || "error",
      reason: status.summary || `job failed with exit_code=${exitCode}`,
      parsed,
    };
  }

  function actionRole(action) {
    return action === "fail" ? "bad" : "";
  }

  function roleAttr(role) {
    return role ? ` data-role="${role}"` : "";
  }

  const clsChips = $("#cls-presets");
  clsChips.innerHTML = FACTS.classification.presets
    .map(p => `<button class="chip" data-preset="${esc(p.id)}" aria-pressed="false">${esc(p.label)}</button>`)
    .join("");
  const clsBtns = $$("button", clsChips);

  const clsInputs = {
    vanished: $("#cls-vanished"),
    disruption_target: $("#cls-disruption"),
    pod_reason: $("#cls-pod-reason"),
    waiting_reason: $("#cls-waiting"),
    terminated_reason: $("#cls-terminated"),
    exit_code: $("#cls-exit"),
    has_status: $("#cls-has-status"),
    phase: $("#cls-phase"),
    outcome: $("#cls-outcome"),
    side_effects: $("#cls-side-effects"),
    retry_safe: $("#cls-retry-safe"),
  };
  let clsSummary = "";

  function readClsState() {
    return {
      vanished: clsInputs.vanished.checked,
      disruption_target: clsInputs.disruption_target.checked,
      pod_reason: clsInputs.pod_reason.value,
      waiting_reason: clsInputs.waiting_reason.value,
      terminated_reason: clsInputs.terminated_reason.value,
      exit_code: clsInputs.exit_code.value,
      has_status: clsInputs.has_status.checked,
      phase: clsInputs.phase.value,
      outcome: clsInputs.outcome.value,
      side_effects: clsInputs.side_effects.value,
      summary: clsSummary,
      retry_safe: clsInputs.retry_safe.checked,
    };
  }

  function renderCls() {
    const st = readClsState();
    const v = classifyPodJS(st);
    const role = actionRole(v.action);
    $("#cls-verdict").innerHTML = `
      <div class="verdict-head">
        <span class="tag"${roleAttr(role)}>${esc(v.action)}</span>
        <span class="verdict-cat">${esc(v.category)}</span>
      </div>
      <div class="say"${roleAttr(role)}>${esc(v.reason)}</div>
      <p class="verdict-meta">Matched: <code>${esc(v.rule)}</code></p>
    `;
    const payloadText = v.parsed.status ? JSON.stringify(v.parsed.status, null, 2) : "None";
    $("#cls-status").innerHTML = `
      <div class="src"><b>parse_termination_status(...)</b><pre>${esc(payloadText)}</pre></div>
      <p class="verdict-meta">${esc(v.parsed.note)}</p>
    `;
  }

  function applyClsPreset(presetId) {
    const p = FACTS.classification.presets.find(x => x.id === presetId) || FACTS.classification.presets[0];
    press(clsBtns, clsBtns.find(b => b.dataset.preset === p.id));
    clsInputs.vanished.checked = p.state.vanished;
    clsInputs.disruption_target.checked = p.state.disruption_target;
    clsInputs.pod_reason.value = p.state.pod_reason;
    clsInputs.waiting_reason.value = p.state.waiting_reason;
    clsInputs.terminated_reason.value = p.state.terminated_reason;
    clsInputs.exit_code.value = p.state.exit_code;
    clsInputs.has_status.checked = p.state.has_status;
    clsInputs.phase.value = p.state.phase;
    clsInputs.outcome.value = p.state.outcome;
    clsInputs.side_effects.value = p.state.side_effects;
    clsInputs.retry_safe.checked = p.state.retry_safe;
    clsSummary = p.state.summary;
    renderCls();
  }

  clsChips.addEventListener("click", e => {
    const b = e.target.closest("button[data-preset]");
    if (b) applyClsPreset(b.dataset.preset);
  });
  Object.values(clsInputs).forEach(el => {
    el.addEventListener("change", () => {
      press(clsBtns, null);
      clsSummary = "";
      renderCls();
    });
  });
  applyClsPreset("p_not_ready");

  $("#exit-codes-table tbody").innerHTML = FACTS.classification.exit_codes
    .map(r => {
      const softTag = r.soft ? `<span class="tag">requires log</span>` : `<span class="tag">fail fast / ok</span>`;
      const actRole = actionRole(r.action);
      return `<tr>
        <td data-l="Code" class="n"><code>${esc(r.code)}</code></td>
        <td data-l="Enum"><code>${esc(r.member)}</code></td>
        <td data-l="Outcome"><code>${esc(r.outcome)}</code></td>
        <td data-l="Soft outcome">${softTag}</td>
        <td data-l="Action"><span class="tag"${roleAttr(actRole)}>${esc(r.action)}</span></td>
        <td data-l="Rule">${md(r.rule)}</td>
      </tr>`;
    })
    .join("");

  /* 3. Two-layer architecture and import boundary */
  const wireMods = FACTS.layers.modules.filter(m => m.layer === "wire");
  const helperMods = FACTS.layers.modules.filter(m => m.layer === "helper");
  const modById = Object.fromEntries(FACTS.layers.modules.map(m => [m.id, m]));
  const usedBy = Object.fromEntries(FACTS.layers.modules.map(m => [m.id, []]));
  FACTS.layers.modules.forEach(m => m.imports.forEach(dep => usedBy[dep].push(m.id)));

  function modCard(m) {
    const deps = m.imports.length ? `imports ${m.imports.join(", ")}` : "stdlib only";
    return `<button class="mod-card" data-mod="${esc(m.id)}" data-role="${esc(m.role)}" aria-pressed="false"><b>${esc(m.id)}.py</b><small>${esc(deps)}</small></button>`;
  }

  const lintClaim = FACTS.layers.claims[0];
  $("#layer-map").innerHTML = `
    <div class="layer-stack" role="group" aria-label="${FACTS.layers.modules.length} modules in two import-linted layers. Wire layer holds ${wireMods.length} modules, and orchestrator-helper layer holds ${helperMods.length} modules.">
      <div class="layer-band" data-role="wire">
        <div class="layer-head"><b>Wire layer (${wireMods.length} modules)</b><span>what jobs write and orchestrators read</span></div>
        <div class="mod-grid">${wireMods.map(modCard).join("")}</div>
      </div>
      <div class="boundary-bar" id="layer-boundary">
        <b>import-linter forbids wire-layer imports of orchestrator helpers</b>
        <span><code>${esc(lintClaim.ran)}</code> (${esc(lintClaim.summary)})</span>
      </div>
      <div class="layer-band" data-role="helper">
        <div class="layer-head"><b>Orchestrator-helper layer (${helperMods.length} modules)</b><span>pure logic built on the wire layer</span></div>
        <div class="mod-grid three">${helperMods.map(modCard).join("")}</div>
      </div>
    </div>
  `;

  const modBtns = $$("#layer-map .mod-card");
  const layerCap = $("#layers figcaption");

  function renderModCaption(m) {
    const impText = m.imports.length ? m.imports.map(x => `<code>${esc(x)}.py</code>`).join(", ") : "Python standard library only";
    const users = usedBy[m.id];
    const userText = users.length ? users.map(x => `<code>${esc(x)}.py</code>`).join(", ") : "None inside package (consumed by external callers)";
    return `<dl class="steps" style="--q:3">
      <div><dt>Module</dt><dd><code>${esc(m.file)}</code> (${esc(m.layer)} layer). ${md(m.summary)}</dd></div>
      <div><dt>Internal imports</dt><dd>${impText}</dd></div>
      <div><dt>Imported by</dt><dd>${userText}</dd></div>
      <div><dt>Key exports</dt><dd>${m.exports.map(x => `<code>${esc(x)}</code>`).join(" ")}</dd></div>
    </dl>`;
  }

  function selectMod(id) {
    const m = modById[id] || modById.manifest;
    const deps = new Set(m.imports);
    const callers = new Set(usedBy[m.id]);
    modBtns.forEach(b => {
      const k = b.dataset.mod;
      b.setAttribute("aria-pressed", String(k === m.id));
      b.classList.toggle("is-dep", deps.has(k));
      b.classList.toggle("is-used", callers.has(k));
      b.classList.toggle("is-dim", k !== m.id && !deps.has(k) && !callers.has(k));
    });
    $("#layer-show-all").setAttribute("aria-pressed", "false");
    layerCap.innerHTML = renderModCaption(m);
  }

  function showAllLayers() {
    modBtns.forEach(b => {
      b.setAttribute("aria-pressed", "false");
      b.classList.remove("is-dep", "is-used", "is-dim");
    });
    $("#layer-show-all").setAttribute("aria-pressed", "true");
    const helperNames = helperMods.map(m => `<code>${esc(m.id)}</code>`).join(", ");
    layerCap.innerHTML = `<dl class="steps" style="--q:3">
      <div><dt>Import contract</dt><dd><code>pyproject.toml</code> forbids any of the ${wireMods.length} wire-layer modules from importing ${helperNames}.</dd></div>
      <div><dt>Dependencies</dt><dd>${md(FACTS.intro.claims[0].text)}</dd></div>
      <div><dt>Orchestrator boundary</dt><dd>${md(FACTS.intro.claims[1].text)}</dd></div>
      <div><dt>Verification</dt><dd>${md(lintClaim.text)}</dd></div>
    </dl>`;
  }

  $("#layer-map").addEventListener("click", e => {
    const b = e.target.closest("button[data-mod]");
    if (b) selectMod(b.dataset.mod);
  });
  $("#layer-show-all").addEventListener("click", showAllLayers);
  fitMinHeight(layerCap, () => FACTS.layers.modules.map(renderModCaption));
  selectMod("manifest");

  /* 4. Flat v2 manifest and schema compatibility */
  const manChips = $("#man-presets");
  manChips.innerHTML = FACTS.manifest.scenarios
    .map(s => `<button class="chip" data-sc="${esc(s.id)}" aria-pressed="false">${esc(s.label)}</button>`)
    .join("");
  const manBtns = $$("button", manChips);
  const manCap = $("#manifest figcaption");

  function highlightTokens(snippet, tokens) {
    let out = esc(snippet);
    for (const tok of tokens) {
      const escaped = esc(tok);
      out = out.split(escaped).join(`<mark>${escaped}</mark>`);
    }
    return out;
  }

  function renderManifestScenario(s) {
    const role = s.status === "rejected" ? "bad" : "";
    $("#man-view").innerHTML = `
      <div class="two">
        <div class="src"><b>manifest.json excerpt (${esc(s.mode)})</b><pre>${highlightTokens(s.snippet, s.highlight)}</pre></div>
        <div class="panel-card">
          <div class="verdict-head">
            <span class="tag"${roleAttr(role)}>${esc(s.status)}</span>
            <span class="verdict-cat">${esc(s.mode)}</span>
          </div>
          <div class="say"${roleAttr(role)}>${md(s.result)}</div>
        </div>
      </div>
    `;
    manCap.innerHTML = md(s.detail);
  }

  function selectManifest(id) {
    const s = FACTS.manifest.scenarios.find(x => x.id === id) || FACTS.manifest.scenarios[0];
    press(manBtns, manBtns.find(b => b.dataset.sc === s.id));
    renderManifestScenario(s);
  }

  manChips.addEventListener("click", e => {
    const b = e.target.closest("button[data-sc]");
    if (b) selectManifest(b.dataset.sc);
  });
  fitMinHeight(manCap, () => FACTS.manifest.scenarios.map(s => md(s.detail)));
  selectManifest("golden_v2");

  $("#assets-table tbody").innerHTML = FACTS.manifest.asset_rules
    .map(r => `<tr>
      <td data-l="Call"><code>${esc(r.call)}</code></td>
      <td data-l="Result"><code>${esc(r.output)}</code></td>
      <td data-l="Rule">${md(r.rule)}</td>
    </tr>`)
    .join("");

  /* 5. Fail-closed secret classification and environments.toml */
  const SEC = FACTS.secrets.constants;
  const SAFE_VARS_SET = new Set(SEC.safe_vars);
  const SAFE_KEYS_SET = new Set(SEC.safe_keys);

  function evaluateSecretJS(varName, keyPath, allowlisted) {
    const steps = [];
    if (allowlisted) {
      steps.push({ step: 1, title: "1. Explicit allowlist", hit: true, role: "", text: `${JSON.stringify(varName)} is in extra_non_secret_vars. Returns False (ConfigMap).` });
      steps.push({ step: 2, title: "2. Sensitive indicators", hit: false, role: "", text: "Skipped because explicit allowlist matched first." });
      steps.push({ step: 3, title: "3. Safe names and suffixes", hit: false, role: "", text: "Not evaluated." });
      steps.push({ step: 4, title: "4. Safe leaf keys or fail closed", hit: false, role: "", text: "Not evaluated." });
      return { secret: false, steps };
    }
    steps.push({ step: 1, title: "1. Explicit allowlist", hit: false, role: "", text: "Not in extra_non_secret_vars." });

    const varUpper = varName.toUpperCase();
    const pathUpper = keyPath.toUpperCase();
    const hitVar = SEC.sensitive_indicators.find(ind => varUpper.includes(ind));
    const hitPath = SEC.sensitive_indicators.find(ind => pathUpper.includes(ind));
    if (hitVar || hitPath) {
      const where = [hitVar ? `var contains ${hitVar}` : "", hitPath ? `key_path contains ${hitPath}` : ""].filter(Boolean).join(", ");
      steps.push({ step: 2, title: "2. Sensitive indicators", hit: true, role: "bad", text: `Matched sensitive indicator (${where}). Returns True (Secret).` });
      steps.push({ step: 3, title: "3. Safe names and suffixes", hit: false, role: "", text: "Skipped because sensitive indicators always win." });
      steps.push({ step: 4, title: "4. Safe leaf keys or fail closed", hit: false, role: "", text: "Not evaluated." });
      return { secret: true, steps };
    }
    steps.push({ step: 2, title: "2. Sensitive indicators", hit: false, role: "", text: "No sensitive substring in variable name or key_path." });

    const hitSuffix = SEC.safe_suffixes.find(suf => varUpper.endsWith(suf));
    if (SAFE_VARS_SET.has(varUpper) || hitSuffix) {
      const why = SAFE_VARS_SET.has(varUpper) ? `${varUpper} is in SAFE_NON_SECRET_VARS` : `ends with safe suffix ${hitSuffix}`;
      steps.push({ step: 3, title: "3. Safe names and suffixes", hit: true, role: "", text: `Matched (${why}). Returns False (ConfigMap).` });
      steps.push({ step: 4, title: "4. Safe leaf keys or fail closed", hit: false, role: "", text: "Not evaluated." });
      return { secret: false, steps };
    }
    steps.push({ step: 3, title: "3. Safe names and suffixes", hit: false, role: "", text: "Not a safe name and does not end with a safe suffix." });

    const leaf = (keyPath.split(".").pop() || "").toLowerCase();
    if (SAFE_KEYS_SET.has(leaf)) {
      steps.push({ step: 4, title: "4. Safe leaf keys or fail closed", hit: true, role: "", text: `Leaf key ${JSON.stringify(leaf)} is in SAFE_NON_SECRET_KEYS. Returns False (ConfigMap).` });
      return { secret: false, steps };
    }
    steps.push({ step: 4, title: "4. Safe leaf keys or fail closed", hit: true, role: "bad", text: `Leaf key ${leaf ? JSON.stringify(leaf) : "(empty)"} is not allowlisted. Fails closed and returns True (Secret).` });
    return { secret: true, steps };
  }

  const secChips = $("#sec-presets");
  secChips.innerHTML = FACTS.secrets.presets
    .map(p => `<button class="chip" data-sec="${esc(p.id)}" aria-pressed="false">${esc(p.label)}</button>`)
    .join("");
  const secBtns = $$("button", secChips);
  const secVarEl = $("#sec-var");
  const secPathEl = $("#sec-path");
  const secAllowEl = $("#sec-allow");
  const secCap = $("#secrets figcaption");

  function renderSecret() {
    const varName = secVarEl.value;
    const keyPath = secPathEl.value;
    const allowlisted = secAllowEl.checked;
    const res = evaluateSecretJS(varName, keyPath, allowlisted);
    const role = res.secret ? "bad" : "";
    const dest = res.secret ? "Secret" : "Plain env var (ConfigMap)";
    $("#sec-result").innerHTML = `
      <div class="verdict-head">
        <span class="tag"${roleAttr(role)}>${esc(dest)}</span>
        <span class="verdict-cat">is_secret_var(${esc(JSON.stringify(varName))}, key_path=${esc(JSON.stringify(keyPath))}) = ${res.secret ? "True" : "False"}</span>
      </div>
      <div class="rule-steps">
        ${res.steps
          .map(s => `<div class="rule-step${s.hit ? " hit" : ""}"${roleAttr(s.role)}><b>${esc(s.title)}</b>${esc(s.text)}</div>`)
          .join("")}
      </div>
    `;
  }

  function applySecPreset(id) {
    const p = FACTS.secrets.presets.find(x => x.id === id) || FACTS.secrets.presets[0];
    press(secBtns, secBtns.find(b => b.dataset.sec === p.id));
    secVarEl.value = p.var_name;
    secPathEl.value = p.key_path;
    secAllowEl.checked = p.allowlisted;
    secCap.innerHTML = md(p.why);
    renderSecret();
  }

  secChips.addEventListener("click", e => {
    const b = e.target.closest("button[data-sec]");
    if (b) applySecPreset(b.dataset.sec);
  });
  [secVarEl, secPathEl, secAllowEl].forEach(el => {
    el.addEventListener("input", () => {
      press(secBtns, null);
      secCap.textContent = "Custom input evaluated through the four ordered checks of env_secrets.is_secret_var.";
      renderSecret();
    });
    el.addEventListener("change", () => {
      press(secBtns, null);
      secCap.textContent = "Custom input evaluated through the four ordered checks of env_secrets.is_secret_var.";
      renderSecret();
    });
  });
  fitMinHeight(secCap, () => FACTS.secrets.presets.map(p => md(p.why)));
  applySecPreset("sec_indicator_wins");

  $("#env-res-strip").innerHTML = FACTS.secrets.env_resolution
    .map(r => `<li data-role="artifact"><b>${esc(r.order)}. ${md(r.source)}</b>${md(r.detail)}</li>`)
    .join("");

  /* 6. MSSQL connection builder */
  const connChips = $("#conn-presets");
  connChips.innerHTML = FACTS.connections.presets
    .map(p => `<button class="chip" data-conn="${esc(p.id)}" aria-pressed="false">${esc(p.label)}</button>`)
    .join("");
  const connBtns = $$("button", connChips);
  const connCap = $("#connections figcaption");

  function renderConn(p) {
    const role = p.ok ? "" : "bad";
    const badge = p.ok ? "ODBC string emitted" : "Rejected (ValueError)";
    $("#conn-view").innerHTML = `
      <div class="two">
        <div class="src"><b>environments.toml input</b><pre>${esc(p.toml)}</pre></div>
        <div class="panel-card">
          <div class="verdict-head"><span class="tag"${roleAttr(role)}>${esc(badge)}</span></div>
          <div class="say"${roleAttr(role)}>${esc(p.output)}</div>
          <p class="verdict-meta"><code>describe_mssql_target(...)</code> returns: <code>${esc(p.target)}</code></p>
        </div>
      </div>
    `;
    connCap.innerHTML = `
      <p>${md(p.note)}</p>
      <div class="gap">
        <span class="verdict-meta">Inherited by nested blocks (credentials never inherit):</span>
        <div class="tag-wrap">${FACTS.connections.inherited_keys.map(k => `<span class="tag" data-role="artifact">${esc(k)}</span>`).join("")}</div>
      </div>
      <div class="gap">
        <span class="verdict-meta">Blocked keys in <code>options</code> (case-insensitive):</span>
        <div class="tag-wrap">${FACTS.connections.reserved_options.map(k => `<span class="tag" data-role="bad">${esc(k)}</span>`).join("")}</div>
      </div>
    `;
  }

  function selectConn(id) {
    const p = FACTS.connections.presets.find(x => x.id === id) || FACTS.connections.presets[0];
    press(connBtns, connBtns.find(b => b.dataset.conn === p.id));
    renderConn(p);
  }

  connChips.addEventListener("click", e => {
    const b = e.target.closest("button[data-conn]");
    if (b) selectConn(b.dataset.conn);
  });
  selectConn("conn_write_inherit");

  /* 7A. US bond calendar */
  const calSeg = $("#cal-years");
  calSeg.innerHTML = FACTS.calendar_alerts.years
    .map(y => `<button data-yr="${esc(y.id)}" aria-pressed="false">${esc(y.year)}</button>`)
    .join("");
  const calBtns = $$("button", calSeg);
  const calCap = $("#cal-fig figcaption");

  function renderYear(y) {
    const items = [
      ...y.holidays.map(d => ({ date: d, label: d === y.good_friday ? "Good Friday (closed)" : "Bond holiday", early: false })),
      ...y.early_closes.map(d => ({ date: d, label: "Good Friday (12:00 PM ET)", early: true })),
    ].sort((a, b) => a.date.localeCompare(b.date));

    $("#cal-body").innerHTML = `
      <div class="meta-row">
        <span>Full closures: <strong>${esc(y.count)}</strong></span>
        <span>Good Friday (<code>${esc(y.good_friday)}</code>): <span class="tag">${esc(y.good_friday_status)}</span></span>
      </div>
      <div class="date-grid">
        ${items.map(it => `<div class="date-pill${it.early ? " early" : ""}"><b>${esc(it.date)}</b><span>${esc(it.label)}</span></div>`).join("")}
      </div>
    `;
    calCap.innerHTML = md(y.note);
  }

  function selectYear(id) {
    const y = FACTS.calendar_alerts.years.find(x => x.id === id) || FACTS.calendar_alerts.years[2];
    press(calBtns, calBtns.find(b => b.dataset.yr === y.id));
    renderYear(y);
  }

  calSeg.addEventListener("click", e => {
    const b = e.target.closest("button[data-yr]");
    if (b) selectYear(b.dataset.yr);
  });
  fitMinHeight(calCap, () => FACTS.calendar_alerts.years.map(y => md(y.note)));
  selectYear("y2026");

  /* 7B. Alert formatters */
  const alertChips = $("#alert-views");
  alertChips.innerHTML = FACTS.calendar_alerts.alert_views
    .map(v => `<button class="chip" data-av="${esc(v.id)}" aria-pressed="false">${esc(v.label)}</button>`)
    .join("");
  const alertBtns = $$("button", alertChips);
  const alertCap = $("#alert-fig figcaption");

  function selectAlertView(id) {
    const v = FACTS.calendar_alerts.alert_views.find(x => x.id === id) || FACTS.calendar_alerts.alert_views[0];
    press(alertBtns, alertBtns.find(b => b.dataset.av === v.id));
    $("#alert-body").innerHTML = `<div class="src"><b>${esc(v.fn)}</b><pre>${esc(v.output)}</pre></div>`;
    alertCap.innerHTML = md(v.note);
  }

  alertChips.addEventListener("click", e => {
    const b = e.target.closest("button[data-av]");
    if (b) selectAlertView(b.dataset.av);
  });
  fitMinHeight(alertCap, () => FACTS.calendar_alerts.alert_views.map(v => md(v.note)));
  selectAlertView("fmt_slack");

  /* 8. Golden fixtures and verification ladder */
  $("#checks-table tbody").innerHTML = FACTS.checks.rows
    .map(r => `<tr>
      <td data-l="Check">${md(r.check)}</td>
      <td data-l="Runs on">${md(r.runs_on)}</td>
      <td data-l="Proves">${md(r.proves)}</td>
      <td data-l="Leaves unproven">${md(r.leaves)}</td>
    </tr>`)
    .join("");

  Kit.toc();
  Kit.footer($("footer"), FACTS);
}
