(function () {
  const fb = document.getElementById("admin-ai-feedback");
  function notify(msg) {
    if (!fb) return;
    fb.style.display = "block";
    fb.textContent = msg;
  }

  const kcForm = document.getElementById("kc-upload-form");
  if (kcForm) {
    kcForm.addEventListener("submit", async function (e) {
      e.preventDefault();
      const fd = new FormData(kcForm);
      const r = await fetch("/api/v1/ai/knowledge/documents", { method: "POST", body: fd });
      const d = await r.json();
      notify(r.ok ? ("Uploaded doc #" + d.document_id + " (" + d.status + "). Reload to verify & index.") : ("Error: " + d.detail));
    });
  }

  const daForm = document.getElementById("doc-analyze-form");
  if (daForm) {
    daForm.addEventListener("submit", async function (e) {
      e.preventDefault();
      const r = await fetch("/api/v1/ai/documents/analyze-text", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: document.getElementById("da-title").value,
          raw_text: document.getElementById("da-text").value
        })
      });
      const d = await r.json();
      notify("Document analysis queued (Report #" + d.report_id + ", status=" + d.status + ").");
    });
  }

  const dcForm = document.getElementById("doc-compare-form");
  if (dcForm) {
    dcForm.addEventListener("submit", async function (e) {
      e.preventDefault();
      const ids = Array.from(document.getElementById("dc-ids").selectedOptions).map(function (o) { return Number(o.value); });
      const r = await fetch("/api/v1/ai/documents/compare", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ document_ids: ids, question: document.getElementById("dc-q").value })
      });
      const d = await r.json();
      const out = document.getElementById("doc-compare-out");
      if (out) {
        out.style.display = "block";
        out.textContent = d.comparison_summary || d.detail || "Error comparing documents.";
      }
    });
  }

  const cgForm = document.getElementById("content-gen-form");
  if (cgForm) {
    cgForm.addEventListener("submit", async function (e) {
      e.preventDefault();
      const r = await fetch("/api/v1/ai/content/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          task: document.getElementById("cg-task").value,
          tone: document.getElementById("cg-tone").value,
          source_text: document.getElementById("cg-src").value
        })
      });
      const d = await r.json();
      notify(r.ok ? ("Content draft #" + d.report_id + " queued (" + d.status + ").") : ("Error: " + d.detail));
    });
  }

  const pmForm = document.getElementById("petition-memo-form");
  if (pmForm) {
    pmForm.addEventListener("submit", async function (e) {
      e.preventDefault();
      const r = await fetch("/api/v1/ai/petitions/memorandum", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          topic: document.getElementById("pm-topic").value,
          addressed_to: document.getElementById("pm-to").value
        })
      });
      const d = await r.json();
      const resEl = document.getElementById("pm-result");
      if (!resEl) return;
      resEl.textContent = "";
      if (r.ok) {
        const a = document.createElement("a");
        a.href = "/api/v1/ai/petitions/memorandum/" + d.report_id + "/pdf";
        a.className = "btn btn-teal btn-sm";
        a.textContent = "Download Draft v" + d.version + " PDF";
        resEl.appendChild(a);
      } else {
        resEl.textContent = d.detail || "Error";
      }
    });
  }

  const nmForm = document.getElementById("news-mon-form");
  if (nmForm) {
    nmForm.addEventListener("submit", async function (e) {
      e.preventDefault();
      const r = await fetch("/api/v1/ai/news/monitor", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          updates: [{
            title: document.getElementById("nm-title").value,
            url: document.getElementById("nm-url").value,
            content: document.getElementById("nm-body").value,
            authority: "Official Source"
          }]
        })
      });
      const d = await r.json();
      notify(r.ok ? ("News item queued (Report #" + d.report_id + ", " + d.status + ").") : ("Error: " + d.detail));
    });
  }

  const syncBtn = document.getElementById("sync-corpus-btn");
  if (syncBtn) {
    syncBtn.addEventListener("click", async function () {
      const r = await fetch("/api/v1/ai/knowledge/sync-platform", { method: "POST" });
      const d = await r.json();
      notify("Synced " + (d.synced || 0) + " platform documents (skipped " + (d.skipped || 0) + "). Reload page to refresh.");
    });
  }

  document.querySelectorAll(".doc-verify-btn").forEach(function (b) {
    b.addEventListener("click", async function () {
      const r = await fetch("/api/v1/ai/knowledge/documents/" + b.dataset.id + "/verify", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ approve: true, notes: "Verified in Admin UI" })
      });
      notify("Document verification status: " + (await r.json()).status);
    });
  });

  document.querySelectorAll(".doc-index-btn").forEach(function (b) {
    b.addEventListener("click", async function () {
      const r = await fetch("/api/v1/ai/knowledge/documents/" + b.dataset.id + "/index", { method: "POST" });
      const d = await r.json();
      notify("Indexed " + (d.chunks_indexed || 0) + " chunks.");
    });
  });

  document.querySelectorAll(".doc-archive-btn").forEach(function (b) {
    b.addEventListener("click", async function () {
      const r = await fetch("/api/v1/ai/knowledge/documents/" + b.dataset.id + "/archive", { method: "POST" });
      notify("Document status: " + (await r.json()).status);
    });
  });

  document.querySelectorAll(".mod-toggle-btn").forEach(function (b) {
    b.addEventListener("click", async function () {
      const next = b.dataset.enabled !== "true";
      const r = await fetch("/api/v1/ai/admin/modules/" + b.dataset.mod, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ is_enabled: next })
      });
      const d = await r.json();
      b.dataset.enabled = d.is_enabled ? "true" : "false";
      b.textContent = d.is_enabled ? "Enabled" : "Disabled";
      notify("Module " + d.module_name + " is now " + b.textContent + ".");
    });
  });

  document.querySelectorAll(".rep-review-btn").forEach(function (b) {
    b.addEventListener("click", async function () {
      const r = await fetch("/api/v1/ai/reports/" + b.dataset.id + "/review", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ approve: b.dataset.approve === "true", notes: "Reviewed via AI Console" })
      });
      const d = await r.json();
      notify("Report #" + b.dataset.id + " review completed: " + (d.status || d.approval_status));
    });
  });

  document.querySelectorAll(".grv-review-btn").forEach(function (b) {
    b.addEventListener("click", async function () {
      const r = await fetch("/api/v1/ai/grievances/drafts/" + b.dataset.id + "/review", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ approve: b.dataset.approve === "true", notes: "Reviewed via AI Console" })
      });
      const d = await r.json();
      notify("Grievance Draft #" + b.dataset.id + " status: " + d.status);
    });
  });
})();
