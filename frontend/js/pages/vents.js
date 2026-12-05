/* 罐头杀菌釜台 · 排气封口 */
(function () {
  const api = "/api/vents";
  const title = "排气封口";
  async function refresh() {
    const rows = await CR.get(api);
    const items = rows.items || [];
    CR.renderTable(document.getElementById("data-table"), items, ["id", "status", "batch_no", "revert_blocked", "reject_reason", "note"]);
    CR.renderVentBars(document.getElementById("vent-bar"), items);
    const sum = await CR.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }
  function bind() {
    CR.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => CR.flash(e, true));
    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        await CR.post(api, body);
        CR.flash(title + "已写入", false);
        e.target.reset();
        await refresh();
      } catch (ex) {
        CR.flash(ex, true);
      }
    };
    document.getElementById("btn-cross").onclick = async () => {
      try {
        const pile = document.getElementById("cross-batch").value.trim();
        const out = await CR.get("/api/gate/snapshot?batch_no=" + encodeURIComponent(pile));
        document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
        const readyBox = document.getElementById("readiness-box");
        if (readyBox) CR.renderReadiness(readyBox, out.readiness);
      } catch (ex) {
        CR.flash(ex, true);
      }
    };
    document.getElementById("btn-split").onclick = async () => {
      try {
        const batch = document.getElementById("split-batch").value.trim();
        const g = await CR.get("/api/vents/grouped?batch_no=" + encodeURIComponent(batch));
        CR.renderVentSplit(document.getElementById("split-out"), g);
        const d = await CR.get("/api/vents/guard-report?batch_no=" + encodeURIComponent(batch) +
          "&before_trial=" + (g.trial || []).length + "&before_formal=" + (g.formal || []).length);
        document.getElementById("guard-out").textContent = JSON.stringify(d, null, 2);
      } catch (ex) {
        CR.flash(ex, true);
      }
    };
    document.getElementById("btn-detail").onclick = async () => {
      try {
        const id = document.getElementById("detail-id").value.trim();
        const d = await CR.get("/api/vents/" + encodeURIComponent(id) + "/detail");
        CR.renderVentDetail(document.getElementById("detail-out"), d);
      } catch (ex) {
        CR.flash(ex, true);
      }
    };
  }
  function start() {
    bind();
    setTimeout(async () => {
      try {
        await CR.boot(title);
        await refresh();
      } catch (e) {
        CR.flash(e, true);
      }
    }, 50);
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
