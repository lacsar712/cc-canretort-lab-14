window.CR = {
  tokenKey: "canretort_token",
  getToken() {
    try { return sessionStorage.getItem(this.tokenKey) || ""; } catch (_) { return ""; }
  },
  setToken(token) {
    try {
      if (token) sessionStorage.setItem(this.tokenKey, token);
      else sessionStorage.removeItem(this.tokenKey);
    } catch (_) {}
  },
  headers(extra) {
    const h = Object.assign({}, extra || {});
    const token = this.getToken();
    if (token) h["X-Canretort-Token"] = token;
    return h;
  },
  wireChrome() {
    const btn = document.getElementById("btn-logout");
    if (btn && !btn.dataset.bound) {
      btn.dataset.bound = "1";
      btn.onclick = async () => {
        try { await this.post("/api/logout", {}); } catch (_) {}
        this.setToken("");
        location.href = "/login";
      };
    }
  },
  async boot(title) {
    this.wireChrome();
    let me = null;
    try {
      me = await this.get("/api/me");
    } catch (_) {
      me = null;
    }
    if (!me || !me.user) {
      location.href = "/login";
      return;
    }
    const banner = document.getElementById("session-banner");
    if (banner) banner.textContent = me.user.username + " · " + me.user.role + (title ? " · " + title : "");
    if (me.user.role !== "dispatcher") {
      document.querySelectorAll("[data-write-only]").forEach((el) => {
        el.style.opacity = .5;
        el.querySelectorAll("input,button,select").forEach(i => i.disabled = true);
      });
    }
    this.renderChainHint();
  },
  renderChainHint() {
    const box = document.getElementById("triage-hint");
    if (!box) return;
    this.get("/api/gate/triage").then((data) => {
      if (!data.items || !data.items.length) {
        box.innerHTML = '<span class="chip ok">当前无阻断提示</span>';
        return;
      }
      box.innerHTML = `<p class="muted">共 ${data.count} 条</p><ul class="hint-list">` +
        data.items.slice(0, 12).map(i => `<li><span class="chip warn">${i.kind}</span> ${i.ref} · ${i.text}</li>`).join("") +
        "</ul>";
    }).catch((e) => { box.textContent = e.message || String(e); });
  },
  renderReadiness(el, readiness) {
    if (!el || !readiness) return;
    const cards = (readiness.checks || []).map(c =>
      `<div class="readiness-card ${c.ok ? "" : "blocked"}"><div class="status-pill">${c.title}</div>` +
      `<div class="chip ${c.ok ? "ok" : "warn"}">${c.ok ? "可继续" : "阻断"}</div><p class="muted">${c.detail}</p></div>`
    ).join("");
    el.innerHTML = `<p>${readiness.summary_zh || ""}</p><div class="readiness-grid">${cards}</div>`;
  },
  renderVentBars(el, rows) {
    if (!el) return;
    if (!rows || !rows.length) { el.innerHTML = "<p class=\"muted\">暂无排气条</p>"; return; }
    el.innerHTML = rows.map(r => {
      const blocked = !!r.revert_blocked;
      const chip = blocked
        ? `<span class="chip warn">禁回试排</span><span class="muted">${r.reject_reason || ""}</span>`
        : `<span class="chip ok">可升正式</span>`;
      return `<div class="vent-bar ${blocked ? "blocked" : ""}"><span class="bar-id">#${r.id} · ${r.vent_no || ""}</span>` +
        `<span class="bar-status">${r.status}</span>${chip}</div>`;
    }).join("");
  },
  renderVentSplit(el, g) {
    if (!el || !g) return;
    const group = (name, rows, cls) => {
      const body = rows.length
        ? rows.map(r => `<li>#${r.id} · ${r.vent_no} · ${r.status}</li>`).join("")
        : '<li class="muted">空</li>';
      return `<div class="split-pane ${cls}"><h3>${name}（${rows.length}）</h3><ul>${body}</ul></div>`;
    };
    el.innerHTML = `<p class="muted">两轨拆读 · 不得并成一行${g.shadow_conflict ? " · <span class=\"chip warn\">同窗残留试排影</span>" : ""}</p>` +
      `<div class="split-grid">${group("正式排气", g.formal || [], "formal")}${group("试排", g.trial || [], "trial")}</div>`;
  },
  renderVentDetail(el, d) {
    if (!el || !d) return;
    const chips = (d.chips || []).map(c =>
      `<div class="readiness-card ${c.green ? "" : "blocked"}"><div class="status-pill">${c.label}</div>` +
      `<div class="chip ${c.green ? "ok" : "warn"}">${c.green ? "绿" : "不绿"}</div><p class="muted">${c.text}</p></div>`
    ).join("");
    el.innerHTML = `<p>${d.shadow_conflict ? '<span class="chip warn">定档芯片与试排影不得同屏绿</span>' : '<span class="chip ok">无冲突</span>'}</p>` +
      `<div class="readiness-grid">${chips}</div>`;
  },
  async get(url) {
    const r = await fetch(url, { credentials: "same-origin", headers: this.headers() });
    if (r.status === 401) { this.setToken(""); location.href = "/login"; throw new Error("未登录"); }
    return r.json();
  },
  async post(url, body) {
    const r = await fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: this.headers({ "Content-Type": "application/json" }),
      body: JSON.stringify(body || {})
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || ("HTTP " + r.status));
    return data;
  },
  renderTable(el, rows, prefer) {
    if (!el) return;
    if (!rows || !rows.length) { el.innerHTML = "<p class=\"muted\">暂无数据</p>"; return; }
    const keys = prefer && prefer.length ? [...new Set([...prefer, ...Object.keys(rows[0])])] : Object.keys(rows[0]);
    el.innerHTML = "<table><thead><tr>" + keys.map(k => `<th>${k}</th>`).join("") + "</tr></thead><tbody>" +
      rows.map(r => "<tr>" + keys.map(k => `<td>${r[k] ?? ""}</td>`).join("") + "</tr>").join("") + "</tbody></table>";
  },
  flash(msg, err) {
    const bar = document.getElementById("flash-bar");
    if (!bar) { alert(msg); return; }
    bar.classList.remove("hidden");
    bar.classList.toggle("err", !!err);
    bar.textContent = String(msg && msg.message ? msg.message : msg);
  }
};
CR.wireChrome();
