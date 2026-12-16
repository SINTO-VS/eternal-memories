(() => {
  "use strict";
  const boot = JSON.parse(document.getElementById("boot").textContent);
  const S = boot.site, M = boot.media, STR = boot.strings, csrf = boot.csrf, lim = boot.limits;
  const app = document.getElementById("app");
  const OPEN = { identity: true }, DIRTY = new Set();
  let candles = boot.candles;

  const h = (tag, props, ...kids) => {
    const e = document.createElement(tag);
    for (const k in props || {}) {
      const v = props[k];
      if (k === "class") e.className = v; else if (k === "text") e.textContent = v; else if (k.startsWith("on")) e[k] = v;
      else if (v !== false && v != null) e.setAttribute(k, v === true ? "" : v);
    }
    kids.flat().forEach((c) => c != null && e.append(c));
    return e;
  };
  const uid = () => [...crypto.getRandomValues(new Uint8Array(4))].map((b) => b.toString(16).padStart(2, "0")).join("");
  let tt;
  function toast(msg, err) {
    const t = document.getElementById("toast");
    t.textContent = msg; t.className = "on" + (err ? " err" : "");
    clearTimeout(tt); tt = setTimeout(() => (t.className = ""), err ? 6000 : 3000);
  }
  async function api(url, body) {
    const isForm = body instanceof FormData;
    const r = await fetch(url, { method: "POST", headers: { "X-CSRF-Token": csrf, ...(isForm ? {} : { "Content-Type": "application/json" }) }, body: isForm ? body : JSON.stringify(body || {}) });
    let j = {}; try { j = await r.json(); } catch (e) { /* not json */ }
    if (r.status === 401) { location.href = "/admin/login"; throw new Error("signed out"); }
    if (!r.ok) throw new Error(j.error || "Something went wrong (" + r.status + ")");
    return j;
  }
  const dirty = (name) => { DIRTY.add(name); const b = document.querySelector('[data-badge="' + name + '"]'); if (b) b.hidden = false; };
  addEventListener("beforeunload", (e) => { if (DIRTY.size) { e.preventDefault(); e.returnValue = ""; } });

  /* ---- field builders ---- */
  let fid = 0;
  function txt(label, obj, key, o = {}, sec) {
    const id = "f" + ++fid, el = o.area ? h("textarea", { id, rows: o.rows || 3 }) : h("input", { id, type: "text", autocomplete: "off" });
    if (o.max) el.maxLength = o.max; if (o.ph) el.placeholder = o.ph;
    el.value = obj[key] || ""; el.oninput = () => { obj[key] = el.value; dirty(sec); };
    return h("div", null, h("label", { for: id, text: label }), el, o.hint ? h("p", { class: "hint", text: o.hint }) : null);
  }
  function bil(label, obj, key, o = {}, sec) {
    obj[key] = obj[key] || { en: "", ml: "" };
    const warn = h("p", { class: "warn", hidden: true, text: "Malayalam is empty. Visitors reading Malayalam will see the English text." });
    const mk = (lg, name) => {
      const id = "f" + ++fid, el = o.area ? h("textarea", { id, rows: o.rows || 3 }) : h("input", { id, type: "text", autocomplete: "off" });
      if (o.max) el.maxLength = o.max; el.value = obj[key][lg] || "";
      if (lg === "ml") el.setAttribute("lang", "ml");
      el.oninput = () => { obj[key][lg] = el.value; warn.hidden = !(obj[key].en && !obj[key].ml); dirty(sec); };
      return h("div", null, h("label", { for: id, text: label + " — " + name }), el);
    };
    warn.hidden = !(obj[key].en && !obj[key].ml);
    return h("div", { class: "bi two" }, mk("en", "English"), mk("ml", "Malayalam"), warn);
  }
  function pick(label, obj, key, kind, sec) {
    const wrap = h("div"), draw = () => {
      wrap.replaceChildren(h("label", { text: label }));
      const m = M[obj[key]], row = h("div", { class: "pickrow" });
      if (m && kind === "image") row.append(h("img", { class: "th", src: m.thumb || m.url, alt: "" }));
      if (m && kind === "video") row.append(h("video", { class: "vidthumb", src: m.url, controls: true, preload: "metadata" }));
      const fi = h("input", { type: "file", hidden: true, accept: kind === "image" ? "image/jpeg,image/png,image/webp" : "video/mp4,video/webm" });
      fi.onchange = async () => {
        if (!fi.files[0]) return;
        try { const m2 = await upload(fi.files[0], kind); obj[key] = m2.id; dirty(sec); draw(); } catch (e) { toast(e.message, true); }
      };
      row.append(h("button", { type: "button", onclick: () => fi.click(), text: m ? "Replace" : "Choose " + kind }), fi);
      if (m) row.append(h("button", { type: "button", onclick: () => { obj[key] = ""; dirty(sec); draw(); }, text: "Remove" }));
      wrap.append(row, h("p", { class: "hint", text: kind === "image" ? "JPEG, PNG or WebP, up to " + lim.image_mb + " MB. Location data in photos is removed automatically." : "MP4 or WebM, up to " + lim.video_mb + " MB." }));
    };
    draw(); return wrap;
  }
  function pickMulti(label, obj, sec) {
    const maxPhotos = lim.event_photos || 30;
    if (!Array.isArray(obj.photos)) {
      obj.photos = obj.photo ? [obj.photo] : [];
    } else if (obj.photo && !obj.photos.includes(obj.photo)) {
      obj.photos.unshift(obj.photo);
    }
    const syncSingle = () => { obj.photo = obj.photos[0] || ""; };
    const wrap = h("div"), draw = () => {
      syncSingle();
      wrap.replaceChildren(h("label", { text: label }));
      const listRow = h("div", { class: "pickrow" });
      obj.photos.forEach((pid, idx) => {
        const m = M[pid];
        if (!m) return;
        const item = h("div", { class: "multi-item" },
          h("img", { class: "th", src: m.thumb || m.url, alt: "" }),
          h("div", { class: "ab" },
            idx > 0 ? h("button", { type: "button", text: "←", "aria-label": "Move photograph earlier", title: "Move photograph earlier", onclick: () => { [obj.photos[idx - 1], obj.photos[idx]] = [obj.photos[idx], obj.photos[idx - 1]]; dirty(sec); draw(); } }) : null,
            idx < obj.photos.length - 1 ? h("button", { type: "button", text: "→", "aria-label": "Move photograph later", title: "Move photograph later", onclick: () => { [obj.photos[idx + 1], obj.photos[idx]] = [obj.photos[idx], obj.photos[idx + 1]]; dirty(sec); draw(); } }) : null,
            h("button", { type: "button", text: "Remove", onclick: () => { obj.photos.splice(idx, 1); dirty(sec); draw(); } })
          )
        );
        listRow.append(item);
      });
      const fi = h("input", { type: "file", multiple: true, hidden: true, accept: "image/jpeg,image/png,image/webp" });
      fi.onchange = async () => {
        for (const f of [...fi.files]) {
          if (obj.photos.length >= maxPhotos) {
            toast("Maximum " + maxPhotos + " photos allowed per event.", true);
            break;
          }
          try {
            const m2 = await upload(f, "image");
            obj.photos.push(m2.id);
            dirty(sec);
          } catch (e) { toast(f.name + ": " + e.message, true); }
        }
        fi.value = "";
        draw();
      };
      const atLimit = obj.photos.length >= maxPhotos;
      const btnRow = h("div", { class: "pickrow" },
        h("button", { type: "button", disabled: atLimit, onclick: () => fi.click(), text: obj.photos.length ? "Add photos / certificates (" + obj.photos.length + "/" + maxPhotos + ")" : "Choose photo(s)" }),
        obj.photos.length > 1 ? h("button", { type: "button", onclick: () => { obj.photos = []; dirty(sec); draw(); }, text: "Clear all" }) : null,
        fi
      );
      wrap.append(listRow, btnRow, h("p", { class: "hint", text: "Upload 1 photo for a normal milestone, or up to " + maxPhotos + " images to display as a stacked card deck." }));
    };
    draw(); return wrap;
  }
  async function upload(file, kind) {
    const fd = new FormData(); fd.append("file", file); fd.append("kind", kind);
    toast("Uploading…"); const m = await api("/admin/upload", fd); M[m.id] = m; toast("Uploaded"); return m;
  }
  function list(arr, sec, make, label, body, opts = {}) {
    const box = h("div");
    let addBtn = null;
    const syncAdd = () => {
      if (!addBtn || !opts.max) return;
      const atMax = arr.length >= opts.max;
      addBtn.disabled = atMax;
      addBtn.textContent = (opts.addText || "Add") + " (" + arr.length + "/" + opts.max + ")";
    };
    const redraw = (fk) => {
      const y = scrollY;
      box.replaceChildren(...build());
      syncAdd();
      scrollTo(0, y);
      if (fk) { const n = box.querySelector('[data-fk="' + fk + '"]'); if (n && !n.disabled) n.focus({ preventScroll: true }); }
    };
    const build = () => arr.map((it, i) => {
      const acts = h("div", { class: "ab" });
      const b = (t, f, k, dis) => h("button", { type: "button", "data-fk": (it.id || it.key) + ":" + k, onclick: f, disabled: dis || false, text: t });
      const idle = () => acts.replaceChildren(
        b("Up", () => { [arr[i - 1], arr[i]] = [arr[i], arr[i - 1]]; dirty(sec); redraw((it.id || it.key) + ":up"); }, "up", i === 0),
        b("Down", () => { [arr[i + 1], arr[i]] = [arr[i], arr[i + 1]]; dirty(sec); redraw((it.id || it.key) + ":dn"); }, "dn", i === arr.length - 1),
        b("Remove", () => confirm(), "rm"));
      const confirm = () => { acts.replaceChildren(h("span", { text: "Remove this? " }), b("Yes, remove", () => { arr.splice(i, 1); dirty(sec); redraw(); }, "y"), b("Keep", () => { idle(); acts.querySelector('[data-fk$=":rm"]').focus(); }, "k")); acts.querySelector('[data-fk$=":k"]').focus(); };
      idle();
      return h("div", { class: "row" }, h("div", { class: "rh" }, h("span", { class: "t", text: label(it) || "(new item)" }), acts), body(it, i));
    });
    box.append(...build());
    const wrapper = h("div", null, box);
    if (!opts.noAdd) {
      addBtn = h("button", {
        type: "button", class: "p", text: opts.addText || "Add",
        onclick: () => {
          if (opts.max && arr.length >= opts.max) { toast("Maximum limit (" + opts.max + ") reached.", true); return; }
          arr.push(make()); dirty(sec); redraw();
        }
      });
      syncAdd();
      wrapper.append(addBtn);
    }
    return wrapper;
  }
  async function save(sec, payload, btn) {
    btn.disabled = true;
    try {
      const r = await api("/admin/save/" + sec, payload);
      if (sec !== "strings") Object.assign(S, r.updated);
      DIRTY.delete(sec); toast("Saved. It is live on the website now.");
      render();
    } catch (e) { toast(e.message, true); btn.disabled = false; }
  }
  function section(id, title, body, payload) {
    const d = h("details", { class: "as" }), badge = h("span", { class: "badge", "data-badge": id, hidden: !DIRTY.has(id), text: "Unsaved" });
    d.open = !!OPEN[id]; d.ontoggle = () => { OPEN[id] = d.open; };
    const sb = h("button", { type: "button", class: "p", text: "Save " + title.toLowerCase() });
    sb.onclick = () => save(id, payload(), sb);
    d.append(h("summary", null, h("span", { text: title }), badge), h("div", { class: "sb" }, body, h("div", { class: "sticky" }, sb)));
    return d;
  }

  /* ---- sections ---- */
  function identity() {
    const s = "identity";
    return section(s, "Memorial details", [
      txt("Full name", S, "name", { max: 80 }, s), txt("Born (year or date)", S, "born", { max: 30 }, s), txt("Passed away (year or date)", S, "died", { max: 30 }, s),
      bil("Memorial quote", S, "quote", { area: 1, max: 240 }, s), bil("Bible verse", S, "verse", { area: 1, max: 200 }, s), bil("Verse reference", S, "verse_ref", { max: 60 }, s),
      pick("Portrait photo", S, "portrait", "image", s),
      h("p", { class: "hint", text: "Please compare the Malayalam verse with the Bible your family uses before publishing." }),
    ], () => ({ name: S.name, born: S.born, died: S.died, quote: S.quote, verse: S.verse, verse_ref: S.verse_ref, portrait: S.portrait }));
  }
  function story() {
    const s = "story";
    return section(s, "Biography and chapters", [
      bil("Main biography", S, "bio", { area: 1, rows: 6, max: 4000 }, s),
      h("h3", { text: "Chapters" }), h("p", { class: "hint", text: "Chapters appear as tap-to-open cards. A chapter with no text is hidden." }),
      list(S.chapters, s, () => ({ id: uid(), title: { en: "", ml: "" }, text: { en: "", ml: "" } }), (c) => c.title.en, (c) => [bil("Chapter title", c, "title", { max: 60 }, s), bil("Chapter text", c, "text", { area: 1, rows: 5, max: 3000 }, s)], { addText: "Add a chapter", max: lim.chapters || 8 }),
    ], () => ({ bio: S.bio, chapters: S.chapters }));
  }
  function family() {
    const s = "family";
    return section(s, "Family", [list(S.family, s, () => ({ id: uid(), role: { en: "", ml: "" }, name: "", photo: "" }), (f) => (f.role.en || "") + (f.name ? ": " + f.name : ""),
      (f) => [bil("Relationship", f, "role", { max: 60 }, s), txt("Name", f, "name", { max: 80 }, s), pick("Photo", f, "photo", "image", s)], { addText: "Add a family member", max: lim.family || 20 }),
      h("p", { class: "hint", text: "A member with no name and no photo is not shown on the website." })], () => ({ family: S.family }));
  }
  function life() {
    const s = "life";
    return section(s, "Life timeline", [list(S.events, s, () => ({ id: uid(), year: "", title: { en: "", ml: "" }, text: { en: "", ml: "" }, photo: "", photos: [] }), (e) => (e.title.en || "") + (e.year ? " (" + e.year + ")" : ""),
      (e) => [txt("Year or date", e, "year", { max: 30 }, s), bil("Title", e, "title", { max: 80 }, s), bil("Description", e, "text", { area: 1, max: 800 }, s), pickMulti("Photo(s) / Certificates", e, s)], { addText: "Add a life event", max: lim.events || 40 }),
      h("p", { class: "hint", text: "Events with no year, no description and no photo are not shown." })], () => ({ events: S.events }));
  }
  function gallery() {
    const s = "gallery", maxGal = lim.gallery || 60;
    const multi = h("input", { type: "file", multiple: true, hidden: true, accept: "image/jpeg,image/png,image/webp" });
    const g = h("div");
    multi.onchange = async () => {
      for (const f of [...multi.files]) {
        if (S.gallery.length >= maxGal) {
          toast("Maximum " + maxGal + " gallery photographs allowed.", true);
          break;
        }
        try { const m = await upload(f, "image"); S.gallery.push({ id: uid(), media: m.id, caption: { en: "", ml: "" } }); dirty(s); } catch (e) { toast(f.name + ": " + e.message, true); }
      }
      multi.value = ""; render();
    };
    g.append(h("button", { type: "button", class: "p", disabled: S.gallery.length >= maxGal, text: "Add photographs (" + S.gallery.length + "/" + maxGal + ")", onclick: () => multi.click() }), multi,
      list(S.gallery, s, null, (x) => (x.caption.en || "Photograph"), (x) => [M[x.media] ? h("img", { class: "th", src: M[x.media].thumb, alt: "" }) : null, bil("Caption", x, "caption", { max: 120 }, s)], { noAdd: true }),
      h("h3", { text: "Video" }), pick("Video file", S.video, "media", "video", s), bil("Video caption", S.video, "caption", { max: 120 }, s));
    return section(s, "Photographs and video", g, () => ({ gallery: S.gallery, video: S.video }));
  }
  function visit() {
    const s = "visit", v = S.visit, c = S.contact, bad = h("p", { class: "warn", hidden: true, text: "This does not look like an email address yet." });
    const email = txt("Family email", c, "email", { max: 120, hint: "Visitors tap Contact us and their email app opens, addressed to this email. It is an ordinary email, not private messaging. Leave empty to hide the button." }, s);
    email.querySelector("input").addEventListener("input", (e) => { bad.hidden = !e.target.value.trim() || /^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/.test(e.target.value.trim()); });
    return section(s, "Visit, remember and contact", [txt("Resting place name", v, "rest_name", { max: 120 }, s),
      txt("Resting place address", v, "rest_addr", { area: 1, rows: 2, max: 240, hint: "An Open in Maps button is added when the address has at least 6 characters." }, s),
      txt("Memorial service date", v, "service_date", { max: 60 }, s), txt("Memorial service time", v, "service_time", { max: 40 }, s), txt("Memorial service place", v, "service_place", { max: 120 }, s),
      bil("Anniversary", v, "anniv", { area: 1, max: 300 }, s), email, bad], () => ({ ...v, email: c.email }));
  }
  function candle() {
    const s = "candle", box = h("div"), draw = () => {
      box.replaceChildren(...(candles.length ? candles.map((c) => {
        const act = h("div", { class: "ab" }), idle = () => act.replaceChildren(h("button", { type: "button", text: "Remove", onclick: () => { act.replaceChildren(h("span", { text: "Remove? " }), h("button", { type: "button", class: "bad", text: "Yes", onclick: async () => { try { await api("/admin/candles/" + c.id + "/delete"); candles = candles.filter((x) => x.id !== c.id); draw(); toast("Candle removed"); } catch (e) { toast(e.message, true); } } }), h("button", { type: "button", text: "Keep", onclick: idle })); } }));
        idle(); return h("div", { class: "row" }, h("div", { class: "rh" }, h("span", { class: "t", text: c.name || "(anonymous)" }), act));
      }) : [h("p", { class: "hint", text: "No candles are burning." })]));
    };
    draw();
    return section(s, "Candle", [pick("Optional background photo behind the candle", S, "candle_bg", "image", s),
      h("p", { class: "hint", text: "The candle wall holds up to " + lim.candle_max + " candles for up to " + lim.candle_hours + " hours (set in the .env file)." }),
      h("h3", { text: "Candles on the wall" }), h("p", { class: "hint", text: "Remove a candle if a name is inappropriate." }), box], () => ({ candle_bg: S.candle_bg }));
  }
  const LAB = { story: "Her story", family: "Her family", candle: "Candle", life: "Life timeline", gallery: "Photographs and video", visit: "Visit and remember" };
  function layout() {
    const s = "layout";
    return section(s, "Sections and order", [list(S.layout, s, null, (x) => LAB[x.key], (x) => {
      const id = "f" + ++fid, c = h("input", { id, type: "checkbox", checked: x.on }); c.onchange = () => { x.on = c.checked; dirty(s); };
      return h("div", null, h("label", { for: id }, c, " Show on the website"));
    }, { noAdd: true }), h("p", { class: "hint", text: "Sections with no content are hidden automatically. The candle section stays available." })], () => ({ layout: S.layout }));
  }
  function texts() {
    const s = "strings", q = h("input", { type: "text", placeholder: "Search labels…", "aria-label": "Search labels" }), box = h("div");
    const draw = () => {
      const f = q.value.trim().toLowerCase();
      box.replaceChildren(...STR.filter((x) => !f || (x.key + x.en + x.ml + x.den).toLowerCase().includes(f)).map((x) => {
        const a = h("input", { type: "text", value: x.en, maxlength: 400, "aria-label": x.key + " English" }), m = h("input", { type: "text", value: x.ml, maxlength: 400, lang: "ml", "aria-label": x.key + " Malayalam" });
        a.oninput = () => { x.en = a.value; dirty(s); }; m.oninput = () => { x.ml = m.value; dirty(s); };
        return h("div", { class: "str" }, h("code", { text: x.key }), h("div", { class: "bi two" }, h("div", null, h("small", { text: "English" }), a), h("div", null, h("small", { text: "Malayalam" }), m)),
          h("button", { type: "button", text: "Reset to original", onclick: () => { x.en = x.den; x.ml = x.dml; dirty(s); draw(); } }));
      }));
    };
    q.oninput = draw; draw();
    return section(s, "Texts and labels", [h("p", { class: "hint", text: "Every button, heading and message on the website. {hours}, {max}, {n}, {name} and {days} are filled in automatically; keep them in the text." }), q, box],
      () => ({ strings: Object.fromEntries(STR.map((x) => [x.key, { en: x.en, ml: x.ml }])) }));
  }
  function safety() {
    const d = h("details", { class: "as" });
    d.open = !!OPEN.safety; d.ontoggle = () => { OPEN.safety = d.open; };
    d.append(h("summary", null, h("span", { text: "Backup and activity" })), h("div", { class: "sb" },
      h("p", { class: "hint", text: "Backup downloads one file with the whole website (texts, photos, candles). Keep it somewhere safe. Login sessions are never included." }),
      h("div", { class: "pickrow vactions" },
        h("button", { type: "button", class: "p", text: "Download backup", onclick: () => document.getElementById("backupForm").submit() }),
        h("a", { class: "btn", href: "/admin/visitors", text: "View visitor logs" })
      ),
      h("h3", { text: "Recent admin activity" }), h("ul", { class: "log" }, boot.audit.map((a) => h("li", { text: a.at.replace("T", " ").replace("Z", " UTC") + "  " + a.event })))));
    return d;
  }
  function render() {
    const y = scrollY; fid = 0;
    app.replaceChildren(identity(), story(), family(), life(), gallery(), visit(), candle(), layout(), texts(), safety());
    scrollTo(0, y);
  }
  render();
})();
