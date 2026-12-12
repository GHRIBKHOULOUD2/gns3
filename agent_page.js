/* agent_page.js - adds an "AI Agent" page to the Configo sidebar. Loaded AFTER switching.js. */
(function () {
  const prevShow = window.showPage;

  const css = document.createElement("style");
  css.textContent = `
    #agentpage { padding: 22px 48px 40px; }
    #agentpage h2 { margin: 0 0 8px; font-weight: 600; font-size: 1.5rem; }
    #agentpage .sub { margin: 0 0 18px; }
    #agentpage .row { display: flex; gap: 10px; }
    #agentpage input { flex: 1; border: 2px solid #a9cbee; background: #f1f7fd; padding: 14px 12px; font: inherit; color: #2b6ca3; }
    #agentpage input:focus { outline: 2px solid #2b6ca3; }
    #agentpage .chips { margin: 12px 0; display: flex; gap: 8px; flex-wrap: wrap; }
    #agentpage .chip { background: #deecfb; color: #2b6ca3; border: 1px solid #9db6d1; padding: 8px 14px; font: inherit; cursor: pointer; }
    #agentpage .chip:hover { border-color: #2b6ca3; }
    #agentpage .btn:disabled { opacity: .5; cursor: not-allowed; }
    #ag-log { display: none; background: #0f1b2d; color: #7ee0a8; font: 13px Consolas, monospace; white-space: pre-wrap;
              padding: 14px; margin-top: 14px; max-height: 260px; overflow: auto; }
    #ag-ask { display: none; border: 3px solid #f0a020; background: #fff8e8; color: #333; padding: 16px; margin-top: 14px; }
    #ag-ask pre { white-space: pre-wrap; font: 13px Consolas, monospace; margin: 8px 0 12px; }
    #ag-yes { background: #1a7f37 !important; }
    #ag-no  { background: #b42318 !important; margin-left: 8px; }
    #ag-report { display: none; border: 3px solid #1a7f37; background: #f0fbf3; color: #222; padding: 16px; margin-top: 14px; white-space: pre-wrap; }
    #ag-refresh { display: none; margin-top: 14px; }
    #agentpage .note { font-size: .85rem; color: #6b7f94; margin-top: 18px; }
  `;
  document.head.appendChild(css);

  const sec = document.createElement("section");
  sec.id = "agentpage";
  sec.hidden = true;
  sec.innerHTML = `
    <h2>AI Agent</h2>
    <p class="sub">Describe a goal. The agent reads your real devices, builds or fixes the configuration, and proves the result. Nothing is applied until you click Approve.</p>
    <div class="row">
      <input id="ag-goal" placeholder="e.g. Put PC1 and PC2 in separate VLANs">
      <button class="btn" id="ag-run">RUN AGENT</button>
    </div>
    <div class="chips">
      <button class="chip" data-g="Put PC1 and PC2 in separate VLANs">Separate VLANs</button>
      <button class="chip" data-g="Make all devices reach each other">Fix connectivity</button>
      <button class="chip" data-g="Check whether PC1 and PC2 can reach each other. Do not change anything.">Check only</button>
    </div>
    <div id="ag-log"></div>
    <div id="ag-ask">
      <b>The agent wants to apply this plan:</b>
      <pre id="ag-plan"></pre>
      <button class="btn" id="ag-yes">APPROVE</button><button class="btn" id="ag-no">REJECT</button>
    </div>
    <div id="ag-report"></div>
    <button class="btn" id="ag-refresh">REFRESH PAGE VALUES</button>
    <p class="note">The agent works on the live GNS3 project, not on the uploaded file. Do not click VALIDATE on other pages while it runs.</p>`;
  document.querySelector("#app main").after(sec);

  /* turn the first empty "..." menu button into "AI Agent" */
  const slot = [...document.querySelectorAll("#menu button")].find(b => !b.dataset.p && b.textContent.trim() === "...");
  if (slot) { slot.textContent = "AI Agent"; slot.dataset.p = "agent"; slot.onclick = () => showPage("agent"); }

  /* page switching: wraps the previous showPage, like routing.js does */
  window.showPage = function (p) {
    const main = document.querySelector("#app main");
    if (p === "agent") {
      main.hidden = true; sec.hidden = false;
      document.getElementById("menu").classList.remove("open");
      document.querySelectorAll("#menu button").forEach(b => b.classList.toggle("active", b.dataset.p === "agent"));
      document.querySelectorAll(".onlyips").forEach(e => e.hidden = true);
      return;
    }
    main.hidden = false; sec.hidden = true;
    return prevShow(p);
  };

  /* ---------- the agent ---------- */
  const $ = id => document.getElementById(id);
  let jobId = null, timer = null;

  document.querySelectorAll("#agentpage .chip").forEach(b => b.onclick = () => { $("ag-goal").value = b.dataset.g; });

  async function start() {
    const goal = $("ag-goal").value.trim();
    if (!goal) return;
    $("ag-report").style.display = "none";
    $("ag-refresh").style.display = "none";
    $("ag-log").style.display = "block";
    $("ag-log").textContent = "Starting...";
    $("ag-run").disabled = true;
    try {
      const r = await fetch("/agent/start", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({goal})});
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.detail || r.status);
      jobId = j.job_id;
      clearInterval(timer);
      timer = setInterval(poll, 1000);
    } catch (e) {
      $("ag-log").textContent = "Could not start: " + e.message;
      $("ag-run").disabled = false;
    }
  }
  $("ag-run").onclick = start;
  $("ag-goal").addEventListener("keydown", e => { if (e.key === "Enter") start(); });

  async function poll() {

    let resp;
    try { resp = await fetch("/agent/status/" + jobId); } catch (e) { return; }
    if (resp.status === 404) {
      clearInterval(timer);
      $("ag-run").disabled = false;
      $("ag-log").textContent += "\n\nThe server restarted and this run was lost. Click RUN AGENT again.";
      return;
    }
    const s = await resp.json();
    $("ag-log").textContent = s.steps.join("\n") || "Thinking...";      // textContent: device output never runs as HTML
    $("ag-log").scrollTop = $("ag-log").scrollHeight;

    if (s.pending) {
      $("ag-ask").style.display = "block";
      $("ag-plan").textContent = s.pending.summary + "\n\n" + s.pending.changes.map((c, i) =>
        (i + 1) + ". " + JSON.stringify(Object.fromEntries(Object.entries(c).filter(([k, v]) => v !== null)))).join("\n");
    } else {
      $("ag-ask").style.display = "none";
    }

    if (s.status !== "running") {
      clearInterval(timer);
      $("ag-run").disabled = false;
      $("ag-report").style.display = "block";
      $("ag-report").textContent = "FINAL REPORT\n\n" + s.report;
      $("ag-refresh").style.display = "inline-block";
    }
  }

  async function decide(ok) {
    $("ag-ask").style.display = "none";
    await fetch("/agent/approve/" + jobId, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({approve: ok})});
  }
  $("ag-yes").onclick = () => decide(true);
  $("ag-no").onclick = () => decide(false);

  /* after the agent changed devices: make the other pages show the new real values (no reload, so the upload is kept) */
  $("ag-refresh").onclick = async () => {
    Object.keys(vals).forEach(k => delete vals[k]);
    await loadCurrent();
    $("ag-refresh").textContent = "VALUES REFRESHED";
  };
})();