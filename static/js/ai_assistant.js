(function () {
  let activeThreadId = null;
  let lastExecutionId = null;
  let lastQuestion = "";
  let lastLanguage = "en";

  document.querySelectorAll(".ai-chip").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const input = document.getElementById("ai-query-input");
      if (input) input.value = btn.getAttribute("data-q") || "";
    });
  });

  // Safe DOM semantic highlighter (never uses innerHTML on untrusted text)
  const _ENTITY_REGEX = new RegExp(
    "(" +
      "Indra Sawhney(?: v\\. Union of India)?|Saurav Yadav(?: v\\. State of Uttar Pradesh)?|Jitendra Kumar Singh(?: v\\. State of Uttar Pradesh)?|" +
      "Writ(?:-[A-C])?\\s*(?:Proceedings|No\\.?\\s*\\d+(?:\\s*of\\s*\\d{4})?)|Special Appeal(?:\\s*No\\.?\\s*\\d+(?:\\s*of\\s*\\d{4})?)?|\\(\\d{4}\\)\\s*\\d+\\s*SCC\\s*\\d+|" +
      "\\b(?:Supreme Court|Allahabad High Court|Single Judge(?: ruling(?: under appeal)?)?|Division Bench)\\b|सर्वोच्च न्यायालय|इलाहाबाद उच्च न्यायालय|एकल पीठ|खंडपीठ" +
    ")|(" +
      "U\\.?P\\.? Public Services[^.\\n]*?1994|Reservation Act,?\\s*1994|\\bSection\\s+3\\(\\d+\\)|\\bArticle\\s+(?:14|15|16|335)(?:\\(\\d+[A-Z]?\\))?\\b|" +
      "\\b9\\s+January\\s+2020\\b|09\\.01\\.2020|\\bOffice Memorandum(?:\\s+dated\\s+\\d{1,2}\\s+[A-Za-z]+\\s+\\d{4})?\\b|" +
      "धारा\\s*3\\(\\d+\\)|9\\s*जनवरी\\s*2020|कार्यालय\\s*ज्ञापन|अधिनियम\\s*1994|अनुच्छेद\\s*(?:14|15|16)" +
    ")|(" +
      "\\b(?:Meritorious Reserved Category|Open Category|Unreserved)\\b|" +
      "आरक्षण|माइग्रेशन|ओपन कैटेगरी|अनारक्षित|मेधावी आरक्षित वर्ग|कटऑफ|अंतिम चयन|प्रारंभिक परीक्षा|मुख्य परीक्षा" +
    ")|(" +
      "\\b(?:UPPSC|UPSSSC|UPESSC|UPPRPB|MRC|EWS|OBC|SC|ST)\\b" +
    ")",
    "gi"
  );

  function appendEntityHighlights(parent, plainText) {
    let lastIdx = 0;
    _ENTITY_REGEX.lastIndex = 0;
    let m;
    while ((m = _ENTITY_REGEX.exec(plainText)) !== null) {
      const token = m[0];
      // Acronym branch (m[4]): require uppercase so lowercase words/fragments are never highlighted
      if (m[4] && token !== token.toUpperCase()) {
        continue;
      }
      if (m.index > lastIdx) {
        parent.appendChild(document.createTextNode(plainText.slice(lastIdx, m.index)));
      }
      const span = document.createElement("span");
      if (m[1]) {
        span.className = "ai-hl-case";
      } else if (m[2]) {
        span.className = "ai-hl-statute";
      } else {
        span.className = "ai-hl-keyword";
      }
      span.textContent = token;
      parent.appendChild(span);
      lastIdx = _ENTITY_REGEX.lastIndex;
    }
    if (lastIdx < plainText.length) {
      parent.appendChild(document.createTextNode(plainText.slice(lastIdx)));
    }
  }

  function appendHighlightedSegment(parent, lineText) {
    const mdRegex = /(\*{2}[^*\n]+?\*{2})|(\*[^*\n]+?\*)/g;
    let lastIdx = 0;
    let m;
    while ((m = mdRegex.exec(lineText)) !== null) {
      if (m.index > lastIdx) {
        appendEntityHighlights(parent, lineText.slice(lastIdx, m.index));
      }
      if (m[1]) {
        const strong = document.createElement("strong");
        strong.className = "ai-hl-bold";
        appendEntityHighlights(strong, m[1].slice(2, -2));
        parent.appendChild(strong);
      } else if (m[2]) {
        const em = document.createElement("em");
        appendEntityHighlights(em, m[2].slice(1, -1));
        parent.appendChild(em);
      }
      lastIdx = mdRegex.lastIndex;
    }
    if (lastIdx < lineText.length) {
      appendEntityHighlights(parent, lineText.slice(lastIdx));
    }
  }

  function renderHighlightedText(container, rawText) {
    container.textContent = "";
    const lines = String(rawText || "").split(/\r?\n/);
    let currentList = null;

    lines.forEach(function (rawLine) {
      const line = rawLine.trim();
      if (!line) {
        currentList = null;
        return;
      }
      if (/^#{1,4}\s+/.test(line)) {
        currentList = null;
        const h = document.createElement("div");
        h.className = "ai-rich-heading";
        appendHighlightedSegment(h, line.replace(/^#{1,4}\s+/, ""));
        container.appendChild(h);
        return;
      }
      if (/^(?:[-*•]|\d+\.)\s+/.test(line)) {
        if (!currentList) {
          currentList = document.createElement("ul");
          container.appendChild(currentList);
        }
        const li = document.createElement("li");
        appendHighlightedSegment(li, line.replace(/^(?:[-*•]|\d+\.)\s+/, ""));
        currentList.appendChild(li);
        return;
      }
      currentList = null;
      const p = document.createElement("p");
      appendHighlightedSegment(p, line);
      container.appendChild(p);
    });
  }

  function renderCitations(citList, citations) {
    citList.textContent = "";
    const seenTitles = new Set();
    let idx = 1;
    (citations || []).forEach(function (c) {
      const rawTitle = (c.title || "Verified Source").trim();
      if (seenTitles.has(rawTitle)) return;
      seenTitles.add(rawTitle);

      const li = document.createElement("li");
      li.className = "ai-source-point";

      const num = document.createElement("span");
      num.className = "ai-source-num";
      num.textContent = String(idx++);
      li.appendChild(num);

      if (c.official_url && (c.official_url.startsWith("/") || c.official_url.startsWith("http"))) {
        const a = document.createElement("a");
        a.href = c.official_url;
        a.className = "ai-source-name-link";
        appendHighlightedSegment(a, rawTitle);
        li.appendChild(a);
      } else {
        const span = document.createElement("span");
        span.className = "ai-source-name-link";
        appendHighlightedSegment(span, rawTitle);
        li.appendChild(span);
      }

      citList.appendChild(li);
    });
  }

  function renderChatResult(data, questionText) {
    activeThreadId = data.thread_id || activeThreadId;
    lastExecutionId = data.execution_id || lastExecutionId;
    if (questionText) lastQuestion = questionText;
    lastLanguage = data.language || lastLanguage;

    const box = document.getElementById("ai-chat-response");
    const badge = document.getElementById("ai-meta-badge");
    const body = document.getElementById("ai-answer-body");
    const citList = document.getElementById("ai-citations-list");
    const fbBar = document.getElementById("ai-feedback-bar");
    const promptBox = document.getElementById("ai-simple-prompt");
    const promptText = document.getElementById("ai-simple-prompt-text");
    const declinedEl = document.getElementById("ai-simple-declined");
    const simpleBox = document.getElementById("ai-simple-box");
    const simpleBody = document.getElementById("ai-simple-body");
    if (!box || !badge || !body || !citList) return;

    box.style.display = "block";
    badge.textContent = (data.workflow || "legal_assistant") + " | " + (data.status || "") + " | lang=" + (data.language || "en");

    if (data.response_mode === "simple_explanation") {
      if (simpleBox && simpleBody) {
        simpleBox.style.display = "block";
        renderHighlightedText(simpleBody, data.response || data.detail || "");
      }
      if (promptBox) promptBox.style.display = "none";
      return;
    }

    renderHighlightedText(body, data.response || data.detail || "No response.");
    if (simpleBox) simpleBox.style.display = "none";
    if (declinedEl) declinedEl.style.display = "none";

    if (promptBox) {
      const showFollowup = Boolean(data.offer_simple_explanation) || data.status === "completed";
      promptBox.style.display = showFollowup ? "flex" : "none";
      if (promptText) {
        promptText.textContent = (lastLanguage === "hi")
          ? "क्या आप इसका सरल स्पष्टीकरण (आसान उदाहरण सहित) चाहते हैं? (हाँ / नहीं)"
          : "Do you want a Simple Explanation (with easy examples)? (Yes / No)";
      }
    }

    if (fbBar) fbBar.style.display = lastExecutionId ? "flex" : "none";
    const fbStatus = document.getElementById("ai-fb-status");
    if (fbStatus) fbStatus.textContent = "";
    renderCitations(citList, data.citations || []);
  }

  const chatForm = document.getElementById("ai-chat-form");
  if (chatForm) {
    chatForm.addEventListener("submit", async function (e) {
      e.preventDefault();
      const input = document.getElementById("ai-query-input");
      const statusEl = document.getElementById("ai-chat-status");
      const q = input ? input.value.trim() : "";
      if (!q) return;
      if (statusEl) statusEl.textContent = "Generating Direct Answer from verified sources...";
      try {
        const resp = await fetch("/api/v1/ai/orchestrate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            query: q,
            thread_id: activeThreadId,
            requested_module: "legal_assistant",
            response_mode: "direct"
          })
        });
        const data = await resp.json();
        if (statusEl) statusEl.textContent = "";
        renderChatResult(data, q);
      } catch (_err) {
        if (statusEl) statusEl.textContent = "Request error while contacting AI service.";
      }
    });
  }

  const yesBtn = document.getElementById("ai-yes-simple-btn");
  if (yesBtn) {
    yesBtn.addEventListener("click", async function () {
      if (!lastQuestion) return;
      const statusEl = document.getElementById("ai-chat-status");
      const promptBox = document.getElementById("ai-simple-prompt");
      if (promptBox) promptBox.style.display = "none";
      if (statusEl) {
        statusEl.textContent = (lastLanguage === "hi")
          ? "सरल स्पष्टीकरण एवं आसान उदाहरण तैयार किया जा रहा है..."
          : "Generating simplest possible explanation with easy examples...";
      }
      try {
        const resp = await fetch("/api/v1/ai/orchestrate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            query: lastQuestion,
            thread_id: activeThreadId,
            requested_module: "legal_assistant",
            response_mode: "simple_explanation"
          })
        });
        const data = await resp.json();
        if (statusEl) statusEl.textContent = "";
        renderChatResult(data, lastQuestion);
      } catch (_err) {
        if (statusEl) statusEl.textContent = "Could not load simple explanation.";
      }
    });
  }

  const noBtn = document.getElementById("ai-no-simple-btn");
  if (noBtn) {
    noBtn.addEventListener("click", function () {
      const promptBox = document.getElementById("ai-simple-prompt");
      const declinedEl = document.getElementById("ai-simple-declined");
      if (promptBox) promptBox.style.display = "none";
      if (declinedEl) {
        declinedEl.style.display = "block";
        declinedEl.textContent = (lastLanguage === "hi")
          ? "ठीक है! यदि आप कोई और प्रश्न पूछना चाहते हैं तो ऊपर लिखें।"
          : "Got it! Feel free to ask another question above.";
      }
    });
  }

  const streamBtn = document.getElementById("ai-stream-btn");
  if (streamBtn) {
    streamBtn.addEventListener("click", async function () {
      const input = document.getElementById("ai-query-input");
      const statusEl = document.getElementById("ai-chat-status");
      const q = input ? input.value.trim() : "";
      if (!q) return;
      if (statusEl) statusEl.textContent = "Connecting SSE stream...";
      try {
        const resp = await fetch("/api/v1/ai/stream", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            query: q,
            thread_id: activeThreadId,
            requested_module: "legal_assistant",
            response_mode: "direct"
          })
        });
        if (!resp.ok || !resp.body) {
          const errData = await resp.json().catch(function () { return {}; });
          if (statusEl) statusEl.textContent = errData.detail || "Streaming failed.";
          return;
        }
        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        while (true) {
          const chunk = await reader.read();
          if (chunk.done) break;
          buffer += decoder.decode(chunk.value, { stream: true });
          const frames = buffer.split("\n\n");
          buffer = frames.pop() || "";
          frames.forEach(function (f) {
            const dataLine = f.split("\n").find(function (l) { return l.startsWith("data: "); });
            if (!dataLine) return;
            const parsed = JSON.parse(dataLine.slice(6));
            if (parsed.event === "status" && statusEl) statusEl.textContent = "Stage: " + parsed.stage + "...";
            if (parsed.event === "routing" && statusEl) statusEl.textContent = "Routed to " + parsed.workflow + " (" + parsed.language + ")...";
            if (parsed.event === "final" && parsed.data) {
              if (statusEl) statusEl.textContent = "";
              renderChatResult(parsed.data, q);
            }
          });
        }
      } catch (_err) {
        if (statusEl) statusEl.textContent = "Streaming error.";
      }
    });
  }

  document.querySelectorAll(".ai-fb-btn").forEach(function (b) {
    b.addEventListener("click", async function () {
      if (!lastExecutionId) return;
      const r = await fetch("/api/v1/ai/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ execution_id: lastExecutionId, rating: Number(b.dataset.rating), comment: "" })
      });
      const fbStatus = document.getElementById("ai-fb-status");
      if (fbStatus) fbStatus.textContent = r.ok ? "Feedback saved." : "Could not save feedback.";
    });
  });

  document.querySelectorAll(".load-thread-btn").forEach(function (b) {
    b.addEventListener("click", async function () {
      const r = await fetch("/api/v1/ai/conversations/" + encodeURIComponent(b.dataset.thread));
      if (!r.ok) return;
      const d = await r.json();
      activeThreadId = d.thread_id;
      const out = document.getElementById("loaded-thread-view");
      if (out) {
        out.textContent = (d.messages || []).map(function (m) {
          return "[" + m.role.toUpperCase() + "] " + m.content;
        }).join("\n\n");
      }
    });
  });

  const searchForm = document.getElementById("ai-search-form");
  if (searchForm) {
    searchForm.addEventListener("submit", async function (e) {
      e.preventDefault();
      const input = document.getElementById("ai-search-input");
      const out = document.getElementById("ai-search-results");
      if (!input || !out) return;
      const q = input.value.trim();
      out.textContent = "Searching verified index...";
      try {
        const resp = await fetch("/api/v1/ai/search?q=" + encodeURIComponent(q));
        const data = await resp.json();
        out.textContent = "";
        if (!data.results || data.results.length === 0) {
          out.textContent = "No verified chunks matched that query.";
          return;
        }
        data.results.forEach(function (r) {
          const div = document.createElement("div");
          div.className = "ai-citation-card mb-1";
          const title = document.createElement("div");
          title.className = "ai-citation-title";
          title.textContent = r.title + " (" + r.paragraph_ref + ", score=" + r.score + ")";
          const p = document.createElement("p");
          p.className = "ai-citation-excerpt";
          appendHighlightedSegment(p, (r.content || "").slice(0, 240) + "...");
          div.appendChild(title);
          div.appendChild(p);
          out.appendChild(div);
        });
      } catch (_err) {
        out.textContent = "Search request failed.";
      }
    });
  }

  const recruitForm = document.getElementById("ai-recruit-form");
  if (recruitForm) {
    recruitForm.addEventListener("submit", async function (e) {
      e.preventDefault();
      const raw = document.getElementById("ai-recruit-input").value.trim();
      const out = document.getElementById("ai-recruit-output");
      const chart = document.getElementById("ai-recruit-chart");
      const resp = await fetch("/api/v1/ai/recruitment/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ exam_name: "UPPSC Quick Analysis", raw_text: raw })
      });
      const data = await resp.json();
      out.style.display = "block";
      out.textContent = JSON.stringify({
        statistics: data.statistics,
        anomalies: data.anomalies,
        clarification_questions: data.clarification_questions
      }, null, 2);

      const bars = (data.visualizations && data.visualizations.cutoff_bar_chart) || null;
      chart.textContent = "";
      if (bars && bars.labels && bars.labels.length > 0) {
        chart.style.display = "block";
        const validVals = bars.values.filter(function (v) { return v !== null; });
        const maxVal = Math.max.apply(null, validVals.length ? validVals : [1]);
        bars.labels.forEach(function (lbl, idx) {
          const val = bars.values[idx] || 0;
          const row = document.createElement("div");
          row.style.marginBottom = "6px";
          const labelSpan = document.createElement("div");
          labelSpan.className = "text-sm";
          labelSpan.textContent = lbl + ": " + val;
          const barWrap = document.createElement("div");
          barWrap.style.background = "#E2E8F0";
          barWrap.style.borderRadius = "4px";
          barWrap.style.height = "12px";
          const barFill = document.createElement("div");
          barFill.style.width = Math.round((val / maxVal) * 100) + "%";
          barFill.style.height = "12px";
          barFill.style.borderRadius = "4px";
          barFill.style.background = lbl === "OPEN" ? "#142B4A" : "#159C91";
          barWrap.appendChild(barFill);
          row.appendChild(labelSpan);
          row.appendChild(barWrap);
          chart.appendChild(row);
        });
      }
    });
  }

  const grvForm = document.getElementById("ai-grievance-form");
  if (grvForm) {
    grvForm.addEventListener("submit", async function (e) {
      e.preventDefault();
      const desc = document.getElementById("ai-grievance-input").value.trim();
      const out = document.getElementById("ai-grievance-output");
      const resp = await fetch("/api/v1/ai/grievances/draft", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ description: desc })
      });
      const data = await resp.json();
      out.textContent = (data.structured_draft && data.structured_draft.suggested_grievance_draft) || data.detail || "Draft saved.";
    });
  }
})();
