/* ==========================================================================
   Principal Engineer Control Panel - Custom Controls & Motion Engine
   ========================================================================== */

(() => {
  "use strict";

  const TOKEN =
    document.querySelector('meta[name="panel-token"]')?.getAttribute("content") || "";

  const FEATURE_META = {
    memory: {
      label: "Persistent Memory",
      desc: "Cross-session SQLite FTS5 memory & core rules",
    },
    "plan-persistence": {
      label: "Plan Continuity",
      desc: "Task cards, short index & overwrite-only handoff",
    },
    discipline: {
      label: "Engineering Discipline",
      desc: "No stubs, no silent cuts, evidence-backed verification",
    },
    "feasibility-gate": {
      label: "Feasibility Gate",
      desc: "Preflight assumptions, risk checks & stop conditions",
    },
    research: {
      label: "Web Research (MCP)",
      desc: "Cached web search & clean page reader tool",
    },
  };

  const AGENT_META = {
    antigravity: { label: "Antigravity" },
    "claude-code": { label: "Claude Code" },
    codex: { label: "Codex CLI" },
  };

  const STRICTNESS_META = [
    {
      key: "occasionally",
      label: "Occasionally",
      desc: "Ask only on clear impossibility or critical blockers.",
      recommended: false,
    },
    {
      key: "usually",
      label: "Usually",
      desc: "Ask on high-risk or costly uncertainties before coding.",
      recommended: true,
    },
    {
      key: "always",
      label: "Always",
      desc: "Ask on any uncertainty in assumptions before acting.",
      recommended: false,
    },
  ];

  const PROVIDER_LABELS = {
    duckduckgo: "DuckDuckGo",
    exa: "Exa",
    brave: "Brave",
    tavily: "Tavily",
  };

  const MEMORY_CATEGORIES = [
    { key: "all", label: "All categories" },
    { key: "setup_fact", label: "setup_fact" },
    { key: "decision", label: "decision" },
    { key: "lesson", label: "lesson" },
    { key: "fact", label: "fact" },
    { key: "research", label: "research" },
    { key: "auto_capture", label: "auto_capture" },
  ];

  const BULK_PRESETS = [
    {
      key: "allow-all",
      label: "Allow All",
      desc: "Enable all 5 capabilities across every agent",
    },
    {
      key: "core-only",
      label: "Core Only",
      desc: "Enable 4 core capabilities (research off)",
    },
    {
      key: "disable-all",
      label: "Disable All",
      desc: "Turn off all capabilities on every agent",
    },
  ];

  // Every server value placed in innerHTML goes through esc(): memory items and file names can
  // carry text an agent wrote, so they must never be parsed as markup.
  const esc = (value) =>
    String(value).replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);

  const CHECK_SVG =
    '<svg viewBox="0 0 12 12" aria-hidden="true"><path d="M2.2 6.3L4.9 9L9.8 3.2" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"/></svg>';

  const CHEVRON_SVG =
    '<svg class="chevron" viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 5.75L8 10.25L12.5 5.75" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';

  const appState = {
    raw: null,
    features: [],
    agents: Object.keys(AGENT_META),
    matrix: {}, // agent -> Set(features)
    strictness: "usually",
    provider: "duckduckgo",
    maxRequests: 10,
    verifyBlock: false,
    memoryCategory: "all",
    memoryItems: [],
    activeTab: "control",
  };

  /* --------------------------------------------------------------------------
     Directional Blur + Fade Text Transition
     Outgoing: Right -> Left + Blur + Fade Out
     Incoming: Left  -> Right + Unblur + Fade In
     -------------------------------------------------------------------------- */
  const swapTimers = new WeakMap();

  function blurSwapText(container, nextText, { animate = true } = {}) {
    if (!container) return;
    let span = container.querySelector(".blur-swap-text");
    if (!span) {
      span = document.createElement("span");
      span.className = "blur-swap-text";
      container.innerHTML = "";
      container.appendChild(span);
    }

    const strNext = String(nextText);
    if (!animate) {
      const prevTimer = swapTimers.get(container);
      if (prevTimer) clearTimeout(prevTimer);
      span.classList.remove("is-exit", "is-enter-prep", "is-enter-active");
      span.textContent = strNext;
      container.dataset.currentText = strNext;
      return;
    }

    if (container.dataset.currentText === strNext && span.textContent === strNext) {
      return;
    }
    container.dataset.currentText = strNext;

    const prevTimer = swapTimers.get(container);
    if (prevTimer) {
      clearTimeout(prevTimer);
    }

    // Phase 1: Ease-in upward short fade-out
    span.classList.remove("is-enter-prep", "is-enter-active");
    span.classList.add("is-exit");

    const timer = window.setTimeout(() => {
      // Phase 2a: Replace text & position slightly below, transparent
      span.textContent = strNext;
      span.classList.remove("is-exit");
      span.classList.add("is-enter-prep");
      // Force layout reflow so browser commits starting frame before animating in
      void span.offsetWidth;
      // Phase 2b: Ease-out from below into place with fade-in
      span.classList.remove("is-enter-prep");
      span.classList.add("is-enter-active");
      swapTimers.delete(container);
    }, 150);

    swapTimers.set(container, timer);
  }

  /* --------------------------------------------------------------------------
     API Client
     -------------------------------------------------------------------------- */
  async function apiRequest(path, { method = "GET", body = null } = {}) {
    const headers = { Accept: "application/json", "X-Panel-Token": TOKEN };
    if (body !== null) {
      headers["Content-Type"] = "application/json";
    }
    const resp = await fetch(path, {
      method,
      headers,
      body: body !== null ? JSON.stringify(body) : undefined,
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.error || `Request failed (${resp.status})`);
    }
    return data;
  }

  /* --------------------------------------------------------------------------
     Custom Toast Notifications (Slide-In / Slide-Out)
     -------------------------------------------------------------------------- */
  function showToast(message, tone = "mint") {
    const stack = document.getElementById("toastStack");
    const toast = document.createElement("div");
    toast.className = "toast";

    const dot = document.createElement("span");
    dot.className = "status-dot" + (tone === "mint" ? " is-on" : "");
    dot.style.width = "10px";
    dot.style.height = "10px";

    const text = document.createElement("span");
    text.textContent = message;

    toast.appendChild(dot);
    toast.appendChild(text);
    stack.appendChild(toast);

    requestAnimationFrame(() => toast.classList.add("is-visible"));

    window.setTimeout(() => {
      toast.classList.remove("is-visible");
      toast.classList.add("is-leaving");
      window.setTimeout(() => toast.remove(), 300);
    }, 3000);
  }

  /* --------------------------------------------------------------------------
     Custom Slide-Open Modal / Drawer
     -------------------------------------------------------------------------- */
  const modalBackdrop = document.getElementById("modalBackdrop");
  const modalTitle = document.getElementById("modalTitle");
  const modalBody = document.getElementById("modalBody");
  const modalFooter = document.getElementById("modalFooter");
  const modalCloseBtn = document.getElementById("modalCloseBtn");

  function closeModal() {
    modalBackdrop.classList.remove("is-open");
    modalBackdrop.setAttribute("aria-hidden", "true");
  }

  function openModal({ title, bodyNode, actions }) {
    modalTitle.textContent = title;
    modalBody.innerHTML = "";
    if (typeof bodyNode === "string") {
      const p = document.createElement("p");
      p.style.margin = "0";
      p.textContent = bodyNode;
      modalBody.appendChild(p);
    } else if (bodyNode) {
      modalBody.appendChild(bodyNode);
    }

    modalFooter.innerHTML = "";
    actions.forEach((act) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `pill-btn ${act.variant || "pill-btn--ghost"}`;
      btn.textContent = act.label;
      btn.addEventListener("click", async () => {
        if (act.onClick) {
          await act.onClick(btn);
        }
        if (act.closeOnClick !== false) {
          closeModal();
        }
      });
      modalFooter.appendChild(btn);
    });

    modalBackdrop.setAttribute("aria-hidden", "false");
    requestAnimationFrame(() => modalBackdrop.classList.add("is-open"));
  }

  modalCloseBtn.addEventListener("click", closeModal);
  modalBackdrop.addEventListener("click", (evt) => {
    if (evt.target === modalBackdrop) closeModal();
  });

  /* --------------------------------------------------------------------------
     Global Custom Dropdown Manager (All Slide Open Smoothly)
     -------------------------------------------------------------------------- */
  function closeAllDropdowns(exceptEl = null) {
    document.querySelectorAll(".custom-dropdown.is-open").forEach((dd) => {
      if (dd === exceptEl) return;
      dd.classList.remove("is-open");
      const trig = dd.querySelector(".dropdown-trigger");
      const menu = dd.querySelector(".dropdown-menu");
      if (trig) trig.setAttribute("aria-expanded", "false");
      if (menu) menu.classList.remove("is-open");
      const ownerCard = dd.closest(".feature-card, .bulk-card, .soft-card");
      if (ownerCard) ownerCard.classList.remove("has-open-menu");
    });
  }

  function toggleDropdown(dd) {
    const isOpen = dd.classList.contains("is-open");
    closeAllDropdowns(isOpen ? null : dd);
    if (isOpen) {
      dd.classList.remove("is-open");
      dd.querySelector(".dropdown-trigger")?.setAttribute("aria-expanded", "false");
      dd.querySelector(".dropdown-menu")?.classList.remove("is-open");
      dd.closest(".feature-card, .bulk-card, .soft-card")?.classList.remove("has-open-menu");
    } else {
      dd.classList.add("is-open");
      dd.querySelector(".dropdown-trigger")?.setAttribute("aria-expanded", "true");
      dd.querySelector(".dropdown-menu")?.classList.add("is-open");
      dd.closest(".feature-card, .bulk-card, .soft-card")?.classList.add("has-open-menu");
    }
  }

  document.addEventListener("click", (evt) => {
    if (!evt.target.closest(".custom-dropdown")) {
      closeAllDropdowns();
    }
  });

  document.addEventListener("keydown", (evt) => {
    if (evt.key === "Escape") {
      closeAllDropdowns();
      closeModal();
    }
  });

  /* --------------------------------------------------------------------------
     Tab Switching with Gliding Indicator
     -------------------------------------------------------------------------- */
  const tabBtns = Array.from(document.querySelectorAll(".tab-btn"));
  const tabIndicator = document.getElementById("tabIndicator");

  function switchTab(tabKey) {
    closeAllDropdowns();
    const idx = tabBtns.findIndex((b) => b.dataset.tab === tabKey);
    if (idx < 0) return;

    appState.activeTab = tabKey;
    tabIndicator.style.transform = `translateX(${idx * 100}%)`;

    tabBtns.forEach((btn, i) => {
      const active = i === idx;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", String(active));
    });

    document.querySelectorAll(".tab-panel").forEach((panel) => {
      const match = panel.id === `tab-${tabKey}`;
      if (match) {
        panel.hidden = false;
        panel.classList.remove("is-entering");
        void panel.offsetWidth;
        panel.classList.add("is-active", "is-entering");
      } else {
        panel.hidden = true;
        panel.classList.remove("is-active", "is-entering");
      }
    });

    if (tabKey === "memory") {
      loadMemory();
    }
  }

  tabBtns.forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  /* --------------------------------------------------------------------------
     Feature Matrix Helpers & Rendering
     -------------------------------------------------------------------------- */
  function getFeatureAgents(feat) {
    return appState.agents.filter((ag) => appState.matrix[ag]?.has(feat));
  }

  function formatAgentSummary(agentKeys) {
    if (agentKeys.length === 0) return "None";
    if (agentKeys.length === appState.agents.length) return `All (${agentKeys.length})`;
    if (agentKeys.length === 1) return AGENT_META[agentKeys[0]]?.label || agentKeys[0];
    return `${agentKeys.length} agents`;
  }

  function computeBulkPreset() {
    const allFeats = appState.features;
    const coreFeats = allFeats.filter((f) => f !== "research");
    let totalEnabled = 0;
    let allOn = true;
    let coreOnly = true;

    for (const ag of appState.agents) {
      const set = appState.matrix[ag] || new Set();
      totalEnabled += set.size;
      for (const f of allFeats) {
        if (!set.has(f)) allOn = false;
      }
      if (set.size !== coreFeats.length || !coreFeats.every((f) => set.has(f))) {
        coreOnly = false;
      }
    }

    if (totalEnabled === 0) return { label: "Disable All", on: false };
    if (allOn) return { label: "Allow All", on: true };
    if (coreOnly) return { label: "Core Only", on: true };
    return { label: "Custom Mix", on: true };
  }

  function updateBulkSummary({ animate = true } = {}) {
    const info = computeBulkPreset();
    const dot = document.getElementById("bulkStatusDot");
    const textWrap = document.getElementById("bulkPresetText");
    dot.classList.toggle("is-on", info.on);
    blurSwapText(textWrap, info.label, { animate });
  }

  function updateFeatureCardUI(feat, { animate = true } = {}) {
    const card = document.querySelector(`.feature-card[data-feature="${feat}"]`);
    if (!card) return;
    const selected = getFeatureAgents(feat);
    const dot = card.querySelector(".feature-dot");
    dot.classList.toggle("is-on", selected.length > 0);

    const trigLabel = card.querySelector(".trigger-label");
    blurSwapText(trigLabel, formatAgentSummary(selected), { animate });

    card.querySelectorAll(".dropdown-option").forEach((opt) => {
      const ag = opt.dataset.agent;
      opt.classList.toggle("is-selected", selected.includes(ag));
    });

    card.querySelectorAll(".agent-chip").forEach((chip) => {
      const ag = chip.dataset.agent;
      chip.classList.toggle("is-on", selected.includes(ag));
    });
  }

  function renderFeatureStack() {
    const stack = document.getElementById("featureStack");
    stack.innerHTML = "";
    const statusAgents = appState.raw?.status?.agents || {};

    const detectedCount = appState.agents.filter((ag) => statusAgents[ag]?.detected).length;
    document.getElementById("agentsSummaryMeta").textContent =
      `${detectedCount}/${appState.agents.length} agents detected`;

    appState.features.forEach((feat) => {
      const meta = FEATURE_META[feat] || { label: feat, desc: "" };
      const selected = getFeatureAgents(feat);

      const card = document.createElement("article");
      card.className = "feature-card";
      card.dataset.feature = feat;

      // Main Row
      const main = document.createElement("div");
      main.className = "feature-main";

      // Left (title + dot + click to slide open agent status chips)
      const left = document.createElement("div");
      left.className = "feature-left";
      left.title = "Click to expand agent details";

      const titleBlock = document.createElement("div");
      titleBlock.className = "feature-title-block";

      const titleRow = document.createElement("div");
      titleRow.className = "feature-title-row";

      const nameSpan = document.createElement("span");
      nameSpan.className = "feature-name";
      nameSpan.textContent = meta.label;

      const dot = document.createElement("span");
      dot.className = "status-dot feature-dot" + (selected.length > 0 ? " is-on" : "");

      titleRow.appendChild(nameSpan);
      titleRow.appendChild(dot);

      const descSpan = document.createElement("span");
      descSpan.className = "feature-desc";
      descSpan.textContent = meta.desc;

      titleBlock.appendChild(titleRow);
      titleBlock.appendChild(descSpan);
      left.appendChild(titleBlock);

      // Right (select agents custom multi-select dropdown)
      const right = document.createElement("div");
      right.className = "feature-right";

      const caption = document.createElement("span");
      caption.className = "control-caption";
      caption.textContent = "select agents";

      const dd = document.createElement("div");
      dd.className = "custom-dropdown";

      const trigger = document.createElement("button");
      trigger.type = "button";
      trigger.className = "dropdown-trigger";
      trigger.setAttribute("aria-expanded", "false");
      trigger.innerHTML = `<span class="trigger-label blur-swap"><span class="blur-swap-text">${esc(formatAgentSummary(selected))}</span></span>${CHEVRON_SVG}`;
      trigger.querySelector(".trigger-label").dataset.currentText = formatAgentSummary(selected);

      trigger.addEventListener("click", (evt) => {
        evt.stopPropagation();
        toggleDropdown(dd);
      });

      const menu = document.createElement("div");
      menu.className = "slide-panel dropdown-menu dropdown-menu--right";
      const menuInner = document.createElement("div");
      menuInner.className = "slide-panel-inner";
      const optsWrap = document.createElement("div");
      optsWrap.className = "dropdown-options";

      appState.agents.forEach((ag) => {
        const info = statusAgents[ag] || {};
        const badge = info.enforcement_mode || "Advisory";
        const det = info.detected ? "Detected" : "Absent";

        const optBtn = document.createElement("button");
        optBtn.type = "button";
        optBtn.className = "dropdown-option" + (selected.includes(ag) ? " is-selected" : "");
        optBtn.dataset.agent = ag;
        optBtn.innerHTML = `
          <span class="option-left">
            <span class="custom-check">${CHECK_SVG}</span>
            <span>${esc(AGENT_META[ag]?.label || ag)}</span>
          </span>
          <span class="option-meta">${esc(badge)} · ${esc(det)}</span>
        `;

        optBtn.addEventListener("click", (evt) => {
          evt.stopPropagation();
          const set = appState.matrix[ag];
          if (set.has(feat)) {
            set.delete(feat);
          } else {
            set.add(feat);
          }
          updateFeatureCardUI(feat, { animate: true });
          updateBulkSummary({ animate: true });
          setActionStatus("Unsaved changes");
        });

        optsWrap.appendChild(optBtn);
      });

      menuInner.appendChild(optsWrap);
      menu.appendChild(menuInner);
      dd.appendChild(trigger);
      dd.appendChild(menu);

      right.appendChild(caption);
      right.appendChild(dd);

      main.appendChild(left);
      main.appendChild(right);
      card.appendChild(main);

      // Expandable slide detail panel showing per-agent live chips
      const detailPanel = document.createElement("div");
      detailPanel.className = "slide-panel";
      const detailInner = document.createElement("div");
      detailInner.className = "slide-panel-inner";
      const chipWrap = document.createElement("div");
      chipWrap.className = "feature-detail-inner";

      appState.agents.forEach((ag) => {
        const info = statusAgents[ag] || {};
        const chip = document.createElement("span");
        chip.className = "agent-chip" + (selected.includes(ag) ? " is-on" : "");
        chip.dataset.agent = ag;
        chip.innerHTML = `<span class="agent-chip-dot"></span><span>${esc(AGENT_META[ag]?.label || ag)} · ${esc(info.enforcement_mode || "Advisory")}</span>`;
        chipWrap.appendChild(chip);
      });

      detailInner.appendChild(chipWrap);
      detailPanel.appendChild(detailInner);
      card.appendChild(detailPanel);

      left.addEventListener("click", () => {
        detailPanel.classList.toggle("is-open");
      });

      stack.appendChild(card);
    });
  }

  /* --------------------------------------------------------------------------
     Bulk Preset Dropdown
     -------------------------------------------------------------------------- */
  function setupBulkDropdown() {
    const dd = document.getElementById("bulkDropdown");
    const trigger = dd.querySelector(".dropdown-trigger");
    const optsWrap = document.getElementById("bulkOptions");

    trigger.addEventListener("click", (evt) => {
      evt.stopPropagation();
      toggleDropdown(dd);
    });

    optsWrap.innerHTML = "";
    BULK_PRESETS.forEach((preset) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "dropdown-option";
      btn.innerHTML = `
        <span class="option-left"><span>${preset.label}</span></span>
        <span class="option-meta">${preset.key === "disable-all" ? "0" : preset.key === "core-only" ? "4" : "5"}</span>
      `;
      btn.title = preset.desc;

      btn.addEventListener("click", (evt) => {
        evt.stopPropagation();
        appState.agents.forEach((ag) => {
          if (preset.key === "allow-all") {
            appState.matrix[ag] = new Set(appState.features);
          } else if (preset.key === "core-only") {
            appState.matrix[ag] = new Set(appState.features.filter((f) => f !== "research"));
          } else {
            appState.matrix[ag] = new Set();
          }
        });
        appState.features.forEach((f) => updateFeatureCardUI(f, { animate: true }));
        updateBulkSummary({ animate: true });
        setActionStatus(`Preset applied: ${preset.label}`);
        closeAllDropdowns();
      });

      optsWrap.appendChild(btn);
    });
  }

  /* --------------------------------------------------------------------------
     Feasibility Gate Strictness (Expandable + BlurSwapText)
     -------------------------------------------------------------------------- */
  function renderStrictnessList() {
    const list = document.getElementById("strictnessList");
    list.innerHTML = "";

    STRICTNESS_META.forEach((opt) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "strictness-item" + (appState.strictness === opt.key ? " is-selected" : "");
      btn.dataset.strictness = opt.key;
      btn.innerHTML = `
        <div class="strictness-main">
          <div class="strictness-top">
            <span class="strictness-title">${opt.label}</span>
            ${opt.recommended ? '<span class="rec-badge">Recommended</span>' : ""}
          </div>
          <span class="strictness-desc">${opt.desc}</span>
        </div>
        <span class="radio-ring" aria-hidden="true"></span>
      `;

      btn.addEventListener("click", () => {
        if (appState.strictness === opt.key) return;
        appState.strictness = opt.key;
        list.querySelectorAll(".strictness-item").forEach((el) => {
          el.classList.toggle("is-selected", el.dataset.strictness === opt.key);
        });
        blurSwapText(document.getElementById("gateSelectedText"), opt.label, { animate: true });
        setActionStatus("Unsaved changes");
      });

      list.appendChild(btn);
    });

    const cur = STRICTNESS_META.find((o) => o.key === appState.strictness) || STRICTNESS_META[1];
    blurSwapText(document.getElementById("gateSelectedText"), cur.label, { animate: false });
  }

  function setupExpandableSection(btnId, panelId, labelId) {
    const btn = document.getElementById(btnId);
    const panel = document.getElementById(panelId);
    const labelWrap = document.getElementById(labelId);

    btn.addEventListener("click", () => {
      const willOpen = !panel.classList.contains("is-open");
      panel.classList.toggle("is-open", willOpen);
      btn.setAttribute("aria-expanded", String(willOpen));
      blurSwapText(labelWrap, willOpen ? "Hide" : "Show", { animate: false });
    });
  }

  /* --------------------------------------------------------------------------
     Action Bar: Save Config & Preview / Apply (Custom Slide Drawer)
     -------------------------------------------------------------------------- */
  function setActionStatus(text, animate = true) {
    blurSwapText(document.getElementById("actionStatusText"), text, { animate });
  }

  function buildConfigPayload() {
    const agents_matrix = {};
    appState.agents.forEach((ag) => {
      agents_matrix[ag] = appState.features.filter((f) => appState.matrix[ag]?.has(f));
    });
    return {
      agents_matrix,
      feasibility_strictness: appState.strictness,
      research_cfg: {
        provider: appState.provider,
        max_requests_per_task: appState.maxRequests,
      },
      verify_patterns_block: appState.verifyBlock,
    };
  }

  document.getElementById("btnSaveOnly").addEventListener("click", async () => {
    try {
      await apiRequest("/api/config", { method: "POST", body: buildConfigPayload() });
      setActionStatus("Saved config.json");
      showToast("Saved config.json", "mint");
    } catch (err) {
      showToast(err.message, "coral");
    }
  });

  document.getElementById("btnPreviewApply").addEventListener("click", async () => {
    try {
      const res = await apiRequest("/api/preview", { method: "POST", body: buildConfigPayload() });
      const changes = res.preview?.changes || [];
      if (changes.length === 0) {
        setActionStatus("Already up to date");
        showToast("All enabled agents are already up to date (0 changes).", "mint");
        return;
      }

      const wrap = document.createElement("div");
      const intro = document.createElement("p");
      intro.style.margin = "0";
      intro.textContent = `Apply ${changes.length} file change(s) across configured agents?`;
      wrap.appendChild(intro);

      const list = document.createElement("div");
      list.className = "diff-list";
      changes.slice(0, 14).forEach((c) => {
        const item = document.createElement("div");
        item.className = "diff-item";
        const fileName = String(c.target || "").split(/[\\/]/).pop();
        item.innerHTML = `<span>[${esc(c.agent)}] ${esc(c.action)}</span><span>${esc(fileName)}</span>`;
        list.appendChild(item);
      });
      if (changes.length > 14) {
        const more = document.createElement("div");
        more.className = "diff-item";
        more.textContent = `... and ${changes.length - 14} more changes`;
        list.appendChild(more);
      }
      wrap.appendChild(list);

      openModal({
        title: "Preview & Apply",
        bodyNode: wrap,
        actions: [
          { label: "Cancel", variant: "pill-btn--ghost" },
          {
            label: `Apply ${changes.length} Change(s)`,
            variant: "pill-btn--primary",
            onClick: async () => {
              const appliedRes = await apiRequest("/api/apply", {
                method: "POST",
                body: buildConfigPayload(),
              });
              const count = appliedRes.applied?.changes?.length || 0;
              const agents = (appliedRes.applied?.installed_agents || []).join(", ");
              if (appliedRes.state) {
                appState.raw = appliedRes.state;
                renderStatusDiagnostics();
              }
              setActionStatus(`Applied ${count} change(s)`);
              showToast(`Applied ${count} change(s) to ${agents || "agents"}`, "mint");
            },
          },
        ],
      });
    } catch (err) {
      showToast(err.message, "coral");
    }
  });

  /* --------------------------------------------------------------------------
     Memory Tab (Custom Category Dropdown + Slide-Open Cards + Custom Delete Modal)
     -------------------------------------------------------------------------- */
  function setupMemoryCategoryDropdown() {
    const dd = document.getElementById("memoryCategoryDropdown");
    const trigger = dd.querySelector(".dropdown-trigger");
    const optsWrap = document.getElementById("memoryCategoryOptions");
    const labelWrap = document.getElementById("memoryCatLabel");

    trigger.addEventListener("click", (evt) => {
      evt.stopPropagation();
      toggleDropdown(dd);
    });

    optsWrap.innerHTML = "";
    MEMORY_CATEGORIES.forEach((cat) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "dropdown-option" + (cat.key === appState.memoryCategory ? " is-selected" : "");
      btn.dataset.cat = cat.key;
      btn.innerHTML = `<span class="option-left"><span>${cat.label}</span></span>`;

      btn.addEventListener("click", (evt) => {
        evt.stopPropagation();
        appState.memoryCategory = cat.key;
        optsWrap.querySelectorAll(".dropdown-option").forEach((el) => {
          el.classList.toggle("is-selected", el.dataset.cat === cat.key);
        });
        blurSwapText(labelWrap, cat.label, { animate: true });
        closeAllDropdowns();
        loadMemory();
      });

      optsWrap.appendChild(btn);
    });
  }

  async function loadMemory() {
    const q = document.getElementById("memorySearchInput").value.trim();
    const params = new URLSearchParams();
    if (q) params.set("query", q);
    if (appState.memoryCategory && appState.memoryCategory !== "all") {
      params.set("category", appState.memoryCategory);
    }
    params.set("limit", "25");

    try {
      const data = await apiRequest(`/api/memory?${params.toString()}`);
      appState.memoryItems = data.items || [];
      renderMemoryList();
    } catch (err) {
      showToast(err.message, "coral");
    }
  }

  function renderMemoryList() {
    const list = document.getElementById("memoryList");
    list.innerHTML = "";
    if (!appState.memoryItems.length) {
      const empty = document.createElement("div");
      empty.className = "memory-empty";
      empty.textContent = "No matching memory entries found.";
      list.appendChild(empty);
      return;
    }

    appState.memoryItems.forEach((item) => {
      const card = document.createElement("article");
      card.className = "memory-card";

      const head = document.createElement("div");
      head.className = "memory-card-head";

      const left = document.createElement("div");
      left.className = "memory-head-left";

      const title = document.createElement("span");
      title.className = "memory-title";
      title.textContent = item.title || "(untitled)";

      const badges = document.createElement("div");
      badges.className = "memory-badges";
      badges.innerHTML = `
        <span class="mini-pill">${esc(item.category || "fact")}</span>
        <span class="mini-pill">${esc(item.project || "_global")}</span>
        <span class="mini-pill">#${esc(item.id || "")}</span>
      `;

      left.appendChild(title);
      left.appendChild(badges);

      const chevWrap = document.createElement("span");
      chevWrap.innerHTML = CHEVRON_SVG;

      head.appendChild(left);
      head.appendChild(chevWrap);

      const panel = document.createElement("div");
      panel.className = "slide-panel";
      const inner = document.createElement("div");
      inner.className = "slide-panel-inner";
      const body = document.createElement("div");
      body.className = "memory-card-body";

      const snippet = document.createElement("p");
      snippet.className = "memory-snippet";
      snippet.textContent = item.snippet || "";

      const actions = document.createElement("div");
      actions.className = "memory-actions";

      const promoteBtn = document.createElement("button");
      promoteBtn.type = "button";
      promoteBtn.className = "pill-btn pill-btn--ghost";
      promoteBtn.textContent = "Promote to Core";
      promoteBtn.addEventListener("click", async () => {
        try {
          await apiRequest("/api/memory/promote", {
            method: "POST",
            body: {
              title: item.title || "",
              snippet: item.snippet || "",
              project: item.project || "_global",
            },
          });
          showToast(`Promoted "${item.title}" to core memory`, "mint");
        } catch (err) {
          showToast(err.message, "coral");
        }
      });

      const deleteBtn = document.createElement("button");
      deleteBtn.type = "button";
      deleteBtn.className = "pill-btn pill-btn--danger";
      deleteBtn.textContent = "Delete";
      deleteBtn.addEventListener("click", () => {
        openModal({
          title: "Delete Memory Entry",
          bodyNode: `Permanently delete "${item.title || item.id}" from local memory?`,
          actions: [
            { label: "Cancel", variant: "pill-btn--ghost" },
            {
              label: "Delete",
              variant: "pill-btn--danger",
              onClick: async () => {
                await apiRequest(`/api/memory/${encodeURIComponent(item.id)}`, {
                  method: "DELETE",
                });
                showToast("Memory entry deleted", "mint");
                loadMemory();
              },
            },
          ],
        });
      });

      actions.appendChild(promoteBtn);
      actions.appendChild(deleteBtn);
      body.appendChild(snippet);
      body.appendChild(actions);
      inner.appendChild(body);
      panel.appendChild(inner);

      head.addEventListener("click", () => {
        const opened = panel.classList.toggle("is-open");
        chevWrap.querySelector(".chevron").style.transform = opened ? "rotate(180deg)" : "";
      });

      card.appendChild(head);
      card.appendChild(panel);
      list.appendChild(card);
    });
  }

  document.getElementById("btnMemoryRefresh").addEventListener("click", loadMemory);
  document.getElementById("memorySearchInput").addEventListener("keydown", (evt) => {
    if (evt.key === "Enter") loadMemory();
  });

  /* --------------------------------------------------------------------------
     Settings Tab: Provider Dropdown, Custom Slider, Custom Switch, API Key
     -------------------------------------------------------------------------- */
  function setupProviderDropdown(providers) {
    const dd = document.getElementById("providerDropdown");
    const trigger = dd.querySelector(".dropdown-trigger");
    const optsWrap = document.getElementById("providerOptions");
    const labelWrap = document.getElementById("providerLabel");

    trigger.addEventListener("click", (evt) => {
      evt.stopPropagation();
      toggleDropdown(dd);
    });

    optsWrap.innerHTML = "";
    providers.forEach((prov) => {
      const label = PROVIDER_LABELS[prov] || prov;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "dropdown-option" + (prov === appState.provider ? " is-selected" : "");
      btn.dataset.provider = prov;
      btn.innerHTML = `
        <span class="option-left"><span>${esc(label)}</span></span>
        <span class="option-meta">${prov === "duckduckgo" ? "Keyless" : "API key"}</span>
      `;

      btn.addEventListener("click", (evt) => {
        evt.stopPropagation();
        appState.provider = prov;
        optsWrap.querySelectorAll(".dropdown-option").forEach((el) => {
          el.classList.toggle("is-selected", el.dataset.provider === prov);
        });
        blurSwapText(labelWrap, label, { animate: true });
        setActionStatus("Unsaved changes");
        closeAllDropdowns();
      });

      optsWrap.appendChild(btn);
    });

    blurSwapText(labelWrap, PROVIDER_LABELS[appState.provider] || appState.provider, {
      animate: false,
    });
  }

  /* Custom Slider */
  function setupCustomSlider() {
    const slider = document.getElementById("maxReqSlider");
    const fill = document.getElementById("sliderFill");
    const thumb = document.getElementById("sliderThumb");
    const valueWrap = document.getElementById("sliderValueText");
    const MIN = 1;
    const MAX = 50;
    let dragging = false;

    function renderSliderPosition(val, { animateText = true } = {}) {
      const clamped = Math.max(MIN, Math.min(MAX, Math.round(val)));
      const pct = ((clamped - MIN) / (MAX - MIN)) * 100;
      fill.style.width = `${pct}%`;
      thumb.style.left = `${pct}%`;
      slider.setAttribute("aria-valuenow", String(clamped));
      if (appState.maxRequests !== clamped) {
        appState.maxRequests = clamped;
        blurSwapText(valueWrap, String(clamped), { animate: animateText });
        setActionStatus("Unsaved changes");
      } else if (!animateText) {
        blurSwapText(valueWrap, String(clamped), { animate: false });
      }
    }

    function valueFromClientX(clientX) {
      const rect = slider.getBoundingClientRect();
      const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
      return MIN + ratio * (MAX - MIN);
    }

    slider.addEventListener("pointerdown", (evt) => {
      dragging = true;
      slider.classList.add("is-dragging");
      slider.setPointerCapture(evt.pointerId);
      renderSliderPosition(valueFromClientX(evt.clientX), { animateText: false });
    });

    slider.addEventListener("pointermove", (evt) => {
      if (!dragging) return;
      renderSliderPosition(valueFromClientX(evt.clientX), { animateText: false });
    });

    const finishDrag = (evt) => {
      if (!dragging) return;
      dragging = false;
      slider.classList.remove("is-dragging");
      const finalVal = Math.max(MIN, Math.min(MAX, Math.round(valueFromClientX(evt.clientX))));
      appState.maxRequests = finalVal;
      const pct = ((finalVal - MIN) / (MAX - MIN)) * 100;
      fill.style.width = `${pct}%`;
      thumb.style.left = `${pct}%`;
      slider.setAttribute("aria-valuenow", String(finalVal));
      // Trigger blur-fade confirmation on pointer release
      valueWrap.dataset.currentText = "";
      blurSwapText(valueWrap, String(finalVal), { animate: true });
    };

    slider.addEventListener("pointerup", finishDrag);
    slider.addEventListener("pointercancel", finishDrag);

    slider.addEventListener("keydown", (evt) => {
      let delta = 0;
      if (evt.key === "ArrowRight" || evt.key === "ArrowUp") delta = 1;
      if (evt.key === "ArrowLeft" || evt.key === "ArrowDown") delta = -1;
      if (evt.key === "Home") {
        evt.preventDefault();
        renderSliderPosition(MIN, { animateText: true });
        return;
      }
      if (evt.key === "End") {
        evt.preventDefault();
        renderSliderPosition(MAX, { animateText: true });
        return;
      }
      if (delta !== 0) {
        evt.preventDefault();
        renderSliderPosition(appState.maxRequests + delta, { animateText: true });
      }
    });

    renderSliderPosition(appState.maxRequests, { animateText: false });
  }

  /* Custom Switch */
  function setupVerifySwitch() {
    const sw = document.getElementById("verifySwitch");
    const lbl = document.getElementById("verifySwitchLabel");

    function applyVisual(checked, animate) {
      sw.setAttribute("aria-checked", String(checked));
      blurSwapText(lbl, checked ? "Blocking" : "Warn only", { animate });
    }

    sw.addEventListener("click", () => {
      appState.verifyBlock = !appState.verifyBlock;
      applyVisual(appState.verifyBlock, true);
      setActionStatus("Unsaved changes");
    });

    applyVisual(appState.verifyBlock, false);
  }

  function renderKeyPresence(keyPresence) {
    const strip = document.getElementById("keyStatusStrip");
    strip.innerHTML = "";
    Object.entries(keyPresence || {}).forEach(([prov, isSet]) => {
      const chip = document.createElement("span");
      chip.className = "agent-chip" + (isSet ? " is-on" : "");
      chip.innerHTML = `<span class="agent-chip-dot"></span><span>${esc(PROVIDER_LABELS[prov] || prov)}: ${isSet ? "Set" : "Unset"}</span>`;
      strip.appendChild(chip);
    });
  }

  document.getElementById("btnSaveKey").addEventListener("click", async () => {
    const input = document.getElementById("apiKeyInput");
    if (appState.provider === "duckduckgo") {
      showToast("DuckDuckGo does not require an API key.", "mint");
      return;
    }
    try {
      const res = await apiRequest("/api/search-key", {
        method: "POST",
        body: { provider: appState.provider, api_key: input.value },
      });
      input.value = "";
      renderKeyPresence(res.key_presence);
      showToast(`Updated key for ${PROVIDER_LABELS[appState.provider] || appState.provider}`, "mint");
    } catch (err) {
      showToast(err.message, "coral");
    }
  });

  function renderStatusDiagnostics() {
    const grid = document.getElementById("statusGrid");
    const status = appState.raw?.status || {};
    const res = appState.raw?.research_stats || {};
    const rows = [
      ["Data directory", status.data_dir || "-"],
      ["Python runtime", `${status.python_executable || "-"} (${status.python_detail || ""})`],
      ["SQLite FTS5", status.fts5_enabled ? "Enabled" : "Disabled"],
      ["Drift files", String((status.drift_files || []).length)],
      [
        "Research cache",
        `${res.cached_entries || 0} entries · ${res.total_requests || 0} requests`,
      ],
    ];

    grid.innerHTML = "";
    rows.forEach(([k, v]) => {
      const row = document.createElement("div");
      row.className = "status-row";
      row.innerHTML = `<span class="status-key">${esc(k)}</span><span class="status-val"></span>`;
      row.querySelector(".status-val").textContent = v;
      grid.appendChild(row);
    });
  }

  /* --------------------------------------------------------------------------
     Heartbeat & Clean Lifecycle Shutdown
     -------------------------------------------------------------------------- */
  function startLifecycleHooks() {
    const hbTimer = window.setInterval(() => {
      apiRequest("/api/heartbeat", { method: "POST", body: {} }).catch(() => {
        window.clearInterval(hbTimer);
      });
    }, 3000);

    const closeBtn = document.getElementById("btnClosePanel");
    if (closeBtn) {
      closeBtn.addEventListener("click", async () => {
        window.clearInterval(hbTimer);
        try {
          await apiRequest("/api/shutdown", { method: "POST", body: {} });
        } catch (_err) {
          if (navigator.sendBeacon) {
            navigator.sendBeacon(`/api/shutdown?token=${encodeURIComponent(TOKEN)}`, "");
          }
        }
        window.close();
      });
    }

    window.addEventListener("pagehide", () => {
      if (navigator.sendBeacon) {
        navigator.sendBeacon(`/api/shutdown?token=${encodeURIComponent(TOKEN)}`, "");
      }
    });
  }

  /* --------------------------------------------------------------------------
     Bootstrap
     -------------------------------------------------------------------------- */
  async function init() {
    try {
      const state = await apiRequest("/api/state");
      appState.raw = state;
      appState.features = state.meta?.features || Object.keys(FEATURE_META);

      const cfg = state.config || {};
      appState.strictness = cfg.feasibility_strictness || "usually";
      appState.provider = (cfg.research && cfg.research.provider) || "duckduckgo";
      appState.maxRequests = Number((cfg.research && cfg.research.max_requests_per_task) || 10);
      appState.verifyBlock = Boolean(cfg.verify && cfg.verify.patterns_block_stop);

      appState.agents.forEach((ag) => {
        const agCfg = (cfg.agents || {})[ag] || {};
        const enabled = Boolean(agCfg.enabled);
        const feats = enabled ? agCfg.features || [] : [];
        appState.matrix[ag] = new Set(feats);
      });

      renderFeatureStack();
      setupBulkDropdown();
      updateBulkSummary({ animate: false });
      renderStrictnessList();
      setupExpandableSection("gateExpandBtn", "gateOptionsPanel", "gateExpandLabel");
      setupExpandableSection("statusExpandBtn", "statusDetailsPanel", "statusExpandLabel");
      setupMemoryCategoryDropdown();
      setupProviderDropdown(state.meta?.known_providers || Object.keys(PROVIDER_LABELS));
      setupCustomSlider();
      setupVerifySwitch();
      renderKeyPresence(state.key_presence);
      renderStatusDiagnostics();
      startLifecycleHooks();
    } catch (err) {
      showToast(`Failed to load panel state: ${err.message}`, "coral");
    }
  }

  init();
})();
