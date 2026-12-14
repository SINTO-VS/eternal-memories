(() => {
  "use strict";
  const $ = (s) => document.querySelector(s), $$ = (s) => [...document.querySelectorAll(s)];
  let lang = "en", gc = 0, items = [], lastTrigger = null;

  /* ---- unified bottom dock sliding pill ---- */
  const dock = $("#dock"), dockInner = $("#dockInner"), dockPill = $("#dockPill");
  const dockLinks = $$("#dock .dock-item");
  let activeSec = "", navLockUntil = 0;

  function syncPill(targetLink) {
    const link = targetLink || $("#dock .dock-item[aria-current='true']") || dockLinks[0];
    if (!link || !dockPill || !dockInner) return;
    const ir = dockInner.getBoundingClientRect();
    const lr = link.getBoundingClientRect();
    const x = lr.left - ir.left;
    dockPill.style.width = lr.width.toFixed(1) + "px";
    dockPill.style.transform = "translate3d(" + x.toFixed(1) + "px, 0, 0)";
    dockPill.style.opacity = "1";
  }

  function setActiveDock(secId, force) {
    if (!force && performance.now() < navLockUntil) return;
    if (!secId || secId === activeSec) return;
    const match = dockLinks.find((a) => a.dataset.sec === secId);
    if (!match) return;
    activeSec = secId;
    dockLinks.forEach((a) => {
      if (a === match) a.setAttribute("aria-current", "true");
      else a.removeAttribute("aria-current");
    });
    syncPill(match);
  }

  dockLinks.forEach((a) => {
    a.addEventListener("click", (e) => {
      const secId = a.dataset.sec;
      const targetEl = document.getElementById(secId);
      if (targetEl) {
        e.preventDefault();
        navLockUntil = performance.now() + 900;
        setActiveDock(secId, true);
        targetEl.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    });
  });

  /* ---- language switch: EN / മലയാളം ---- */
  function setLang(l, save) {
    lang = l === "ml" ? "ml" : "en";
    document.documentElement.lang = lang;
    $$(".lang button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.lang === lang)));
    $$("[data-a]").forEach((e) => e.setAttribute(e.dataset.a, e.dataset[lang] || e.dataset.en));
    if (save) { try { localStorage.setItem("lang", lang); } catch (e) { /* storage blocked */ } }
    if ($("#lb") && !$("#lb").hidden) showLb();
    document.dispatchEvent(new CustomEvent("langchange", { detail: lang }));
    requestAnimationFrame(() => syncPill());
  }
  $$(".lang button").forEach((b) => (b.onclick = () => setLang(b.dataset.lang, true)));
  let saved = null;
  try { saved = localStorage.getItem("lang"); } catch (e) { /* ignore */ }
  setLang(saved || (/^ml/i.test(navigator.language || "") ? "ml" : "en"), false);

  /* ---- scroll lock for fullscreen photo viewer ---- */
  const locks = new Set(), pg = $("#pg"), langw = $(".langw");
  function lock(k, on) {
    on ? locks.add(k) : locks.delete(k);
    const v = locks.size ? "hidden" : "";
    document.documentElement.style.overflow = v;
    document.body.style.overflow = v;
    [pg, dock, langw].forEach((n) => {
      if (!n) return;
      locks.size ? n.setAttribute("inert", "") : n.removeAttribute("inert");
    });
  }

  /* ---- story chapters accordion ---- */
  const storyCards = $$("#story details.card");
  storyCards.forEach((d) => {
    d.addEventListener("toggle", () => {
      if (d.open) {
        storyCards.forEach((other) => { if (other !== d && other.open) other.open = false; });
      }
    });
  });

  /* ---- timeline progress line & continuous scroll spy ---- */
  const tl = $("#tlList"), tlItems = $$("#tlList > li");
  const trackedSecs = dockLinks.map((a) => document.getElementById(a.dataset.sec)).filter(Boolean);

  function updateScrollState() {
    if (tl) {
      const rect = tl.getBoundingClientRect();
      const triggerY = innerHeight * 0.62;
      const raw = (triggerY - rect.top) / Math.max(1, rect.height);
      const pct = Math.max(0, Math.min(1, raw));
      tl.style.setProperty("--tl-prog", (pct * 100).toFixed(1) + "%");
      tlItems.forEach((li) => {
        const r = li.getBoundingClientRect();
        li.classList.toggle("lit-dot", r.top + 14 <= triggerY);
      });
    }

    if (trackedSecs.length && performance.now() >= navLockUntil) {
      const probeY = innerHeight * 0.42;
      let chosen = trackedSecs[0].id;
      if (innerHeight + scrollY >= document.documentElement.scrollHeight - 48) {
        chosen = trackedSecs[trackedSecs.length - 1].id;
      } else {
        for (const s of trackedSecs) {
          const r = s.getBoundingClientRect();
          if (r.top <= probeY) chosen = s.id;
        }
      }
      setActiveDock(chosen, false);
    }
  }

  let scrollTick = false;
  const onS = () => {
    if (!scrollTick) {
      scrollTick = true;
      requestAnimationFrame(() => {
        scrollTick = false;
        updateScrollState();
      });
    }
  };
  addEventListener("scroll", onS, { passive: true });
  addEventListener("resize", () => {
    updateScrollState();
    syncPill();
  }, { passive: true });
  if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(() => syncPill());
  }
  updateScrollState();
  requestAnimationFrame(() => syncPill());

  /* ---- progressive scroll-reveal animations ---- */
  $$("#story .chaps .rv, .fam .rv, #visit .chaps .rv").forEach((el, i) => {
    el.style.setProperty("--d", ((i % 4) * 75) + "ms");
  });
  $$(".gal .rv").forEach((el, i) => {
    el.style.setProperty("--d", ((i % 3) * 55) + "ms");
  });

  if ("IntersectionObserver" in window) {
    document.documentElement.classList.add("js");
    const rev = new IntersectionObserver((es) => es.forEach((x) => {
      if (x.isIntersecting) {
        x.target.classList.add("in-view");
      } else {
        const r = x.boundingClientRect;
        if (r.bottom < -30 || r.top > innerHeight + 30) {
          x.target.classList.remove("in-view");
        }
      }
    }), { threshold: 0.05, rootMargin: "0px 0px -15px 0px" });
    $$(".rv").forEach((el) => rev.observe(el));
  } else {
    $$(".rv").forEach((el) => el.classList.add("in-view"));
  }

  /* ---- stacked certificate deck ---- */
  $$("[data-stack]").forEach((stEl) => {
    const cards = [...stEl.querySelectorAll(".cstack-card")];
    const cnt = stEl.querySelector("[data-cs-cnt]");
    const prev = stEl.querySelector("[data-cs-prev]");
    const next = stEl.querySelector("[data-cs-next]");
    const deck = stEl.querySelector(".cstack-deck");
    if (!cards.length) return;
    let idx = 0;
    function layoutStack() {
      const total = cards.length;
      cards.forEach((c, i) => {
        const diff = (i - idx + total) % total;
        const active = diff === 0;
        c.classList.remove("is-active", "is-next", "is-third", "is-fourth", "is-hidden");
        if (active) c.classList.add("is-active");
        else if (diff === 1) c.classList.add("is-next");
        else if (diff === 2) c.classList.add("is-third");
        else if (diff === 3) c.classList.add("is-fourth");
        else c.classList.add("is-hidden");
        c.inert = !active;
        c.tabIndex = active ? 0 : -1;
        c.setAttribute("aria-hidden", active ? "false" : "true");
      });
      if (cnt) cnt.textContent = (idx + 1) + " / " + total;
    }
    const step = (d) => { idx = (idx + d + cards.length) % cards.length; layoutStack(); };
    if (prev) prev.onclick = () => step(-1);
    if (next) next.onclick = () => step(1);

    let sx = 0, sy = 0, swiped = false, tracking = false;
    deck.addEventListener("pointerdown", (e) => { sx = e.clientX; sy = e.clientY; tracking = true; swiped = false; });
    deck.addEventListener("pointermove", (e) => {
      if (!tracking) return;
      if (Math.abs(e.clientX - sx) > 12 || Math.abs(e.clientY - sy) > 12) swiped = true;
    });
    deck.addEventListener("pointerup", (e) => {
      if (!tracking) return;
      tracking = false;
      const dx = e.clientX - sx, dy = e.clientY - sy;
      if (Math.abs(dx) > 40 && Math.abs(dx) > Math.abs(dy) * 1.2) {
        e.preventDefault();
        step(dx < 0 ? 1 : -1);
      }
    });
    deck.addEventListener("pointercancel", () => { tracking = false; });
    cards.forEach((c) => {
      c.addEventListener("click", (e) => {
        if (swiped) { e.stopImmediatePropagation(); e.preventDefault(); swiped = false; }
      }, true);
    });
    layoutStack();
  });

  /* ---- group photo viewer (lightbox) ---- */
  const lb = $("#lb"), lbs = $("#lbs"), allLb = $$("[data-lb]");
  function getGrp(el) {
    const v = el.getAttribute("data-lb");
    if (v && v.trim() !== "") return v.trim();
    const st = el.closest("[data-stack]");
    if (st) return "stack";
    if (el.closest("#gallery")) return "gallery";
    return "single";
  }
  function showLb() {
    const b = items[gc];
    if (!b) return;
    const thumb = b.querySelector("img");
    const thumbSrc = thumb ? (thumb.currentSrc || thumb.getAttribute("src") || "") : "";
    const fullSrc = b.dataset.full || thumbSrc;
    const i = document.createElement("img");
    i.className = "lbi";
    i.alt = b.dataset["cap" + (lang === "ml" ? "Ml" : "En")] || "";
    i.draggable = false;
    i.src = thumbSrc || fullSrc;
    lbs.replaceChildren(i);
    if (fullSrc && fullSrc !== i.src) {
      const hi = new Image();
      hi.onload = () => { if (items[gc] === b) i.src = fullSrc; };
      hi.src = fullSrc;
    }
    $("#lbcap").textContent = i.alt;
    const multi = items.length > 1;
    $("#lbc").hidden = !multi;
    $("#lbp").hidden = !multi;
    $("#lbf").hidden = !multi;
    if (multi) {
      $("#lbc").textContent = (gc + 1) + " / " + items.length;
      $("#lbp").disabled = $("#lbf").disabled = false;
    }
  }
  function openLb(btn) {
    lastTrigger = btn;
    const grp = getGrp(btn);
    items = grp === "single" ? [btn] : allLb.filter((el) => getGrp(el) === grp);
    if (!items.length) items = [btn];
    gc = Math.max(0, items.indexOf(btn));
    lb.hidden = false;
    lock("lb", true);
    showLb();
    $("#lbx").focus({ preventScroll: true });
  }
  function closeLb() {
    lb.hidden = true;
    lock("lb", false);
    if (lastTrigger) lastTrigger.focus({ preventScroll: true });
  }
  const go = (k) => {
    if (items.length > 1) {
      gc = (gc + k + items.length) % items.length;
      showLb();
    }
  };
  allLb.forEach((b) => (b.onclick = () => openLb(b)));
  $("#lbx").onclick = closeLb;
  $("#lbp").onclick = () => go(-1);
  $("#lbf").onclick = () => go(1);
  let sx = 0, sy = 0, moved = false, track = false;
  lb.addEventListener("pointerdown", (e) => { if (e.target.closest("button")) return; sx = e.clientX; sy = e.clientY; track = true; moved = false; });
  lb.addEventListener("pointermove", (e) => { if (track && (Math.abs(e.clientX - sx) > 10 || Math.abs(e.clientY - sy) > 10)) moved = true; });
  lb.addEventListener("pointerup", (e) => { if (!track) return; track = false; const dx = e.clientX - sx, dy = e.clientY - sy; if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy) * 1.3) go(dx < 0 ? 1 : -1); });
  lb.addEventListener("pointercancel", () => { track = false; });
  lb.addEventListener("click", (e) => { if ((e.target === lb || e.target === lbs) && !moved) closeLb(); });

  /* ---- keyboard navigation ---- */
  function wrap(e, box) {
    const f = [...box.querySelectorAll("button:not(:disabled),a[href]")].filter((n) => n.getClientRects().length);
    if (!f.length) return;
    const a = document.activeElement;
    if (!e.shiftKey && a === f[f.length - 1]) { e.preventDefault(); f[0].focus(); }
    else if (e.shiftKey && a === f[0]) { e.preventDefault(); f[f.length - 1].focus(); }
  }
  addEventListener("keydown", (e) => {
    if (!lb.hidden) {
      if (e.key === "Escape") closeLb();
      else if (e.key === "ArrowLeft") go(-1);
      else if (e.key === "ArrowRight") go(1);
      else if (e.key === "Tab") wrap(e, lb);
    }
  });
})();