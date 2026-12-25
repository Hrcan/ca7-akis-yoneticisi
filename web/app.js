(() => {
  "use strict";

  const KART_G = 216;
  const KART_Y = 82;
  const ROW_H = 28;

  const state = {
    satirlar: [],
    seciliJob: "",
    detay: null,
    aktifSekme: "sema",
    agacYuklu: false,
    sablonYuklu: false,
    kunyeYuklu: false,
    sabitDosya: "",
    // Canvas kamera durumu
    camX: 0,
    camY: 0,
    scale: 1,
    dragging: false,
    dragStartX: 0,
    dragStartY: 0,
    dragCamX: 0,
    dragCamY: 0,
    hoverId: null,
    highlightId: null,
    nodeMap: new Map(),
    rafPending: false,
    istekNo: 0,
  };

  const $ = (id) => document.getElementById(id);

  function toast(msg, sure = 3200) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(el._t);
    el._t = setTimeout(() => el.classList.add("hidden"), sure);
  }

  async function api(url, opts = {}) {
    const res = await fetch(url, opts);
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const j = await res.json();
        if (j.detail) detail = j.detail;
      } catch (_) {}
      throw new Error(detail);
    }
    return res;
  }

  // ------------------ TEMA ------------------
  function temaUygula(tema) {
    document.documentElement.setAttribute("data-theme", tema);
    localStorage.setItem("ca7_tema", tema);
    $("cmb-tema").value = tema;
    cizPlanla();
  }

  // ------------------ ÖZET & LİSTE (SANAL SCROLL) ------------------
  async function ozetYukle() {
    try {
      const d = await (await api("/api/ozet")).json();
      $("lbl-surum").textContent = `v${d.surum}`;
      state.sabitDosya = d.sabit_dosya_yolu || "";
      const son = d.son_dosya ? ` • Son: ${d.son_dosya}` : "";
      const sab = state.sabitDosya ? ` • Sabit: ${state.sabitDosya}` : "";
      $("lbl-ozet").textContent =
        `İş: ${d.is_sayisi} • Zamanlama: ${d.zamanlama_sayisi} • Bağlantı: ${d.baglanti_sayisi} • Silinen: ${d.silinen_sayisi}${son}${sab}`;
    } catch (e) {
      toast("Özet alınamadı: " + e.message);
    }
  }

  async function listeYukle() {
    const q = new URLSearchParams({
      arama: $("txt-ara").value.trim(),
      sadece_aktif: $("chk-aktif").checked ? "true" : "false",
      sadece_bagli: $("chk-bagli").checked ? "true" : "false",
      bc_goster: $("chk-bc").checked ? "true" : "false",
      limit: "20000",
    });
    try {
      const d = await (await api(`/api/isler?${q}`)).json();
      state.satirlar = d.satirlar || [];
      $("lbl-liste-sayac").textContent = `${d.toplam} iş (${d.sure_ms} ms)`;
      $("job-list-spacer").style.height = `${state.satirlar.length * ROW_H}px`;
      sanalListeCiz();
    } catch (e) {
      toast("Liste yüklenemedi: " + e.message);
    }
  }

  function sanalListeCiz() {
    const vp = $("job-list-viewport");
    const rowsEl = $("job-list-rows");
    const scrollTop = vp.scrollTop;
    const vpH = vp.clientHeight || 500;
    const bas = Math.max(0, Math.floor(scrollTop / ROW_H) - 8);
    const bit = Math.min(state.satirlar.length, Math.ceil((scrollTop + vpH) / ROW_H) + 8);
    rowsEl.style.transform = `translateY(${bas * ROW_H}px)`;

    const frag = document.createDocumentFragment();
    for (let i = bas; i < bit; i++) {
      const s = state.satirlar[i];
      const div = document.createElement("div");
      div.className = "job-row" + (s.job_adi === state.seciliJob ? " active" : "");
      div.dataset.job = s.job_adi;
      div.innerHTML =
        `<span class="c-job" title="${s.job_adi}">${s.job_adi}</span>` +
        `<span class="c-tur">${s.tur || "-"}</span>` +
        `<span class="c-saat">${s.baslangic || "-"}</span>` +
        `<span class="c-bag">${s.on_sart_sayisi}/${s.devam_sayisi}</span>`;
      div.onclick = () => isSec(s.job_adi);
      frag.appendChild(div);
    }
    rowsEl.replaceChildren(frag);
  }

  function listedeSeciliyeKaydir(jobAdi) {
    const idx = state.satirlar.findIndex((s) => s.job_adi === jobAdi);
    if (idx < 0) return;
    const vp = $("job-list-viewport");
    const hedefY = idx * ROW_H;
    if (hedefY < vp.scrollTop || hedefY > vp.scrollTop + vp.clientHeight - ROW_H) {
      vp.scrollTop = Math.max(0, hedefY - vp.clientHeight / 2);
    }
    sanalListeCiz();
  }

  // ------------------ İŞ DETAYI & SEKMELER ------------------
  async function isSec(jobAdi, schid = "") {
    const no = ++state.istekNo;
    const derinlik = $("cmb-derinlik").value;
    const bcGoster = $("chk-sema-bc").checked ? "true" : "false";
    const q = new URLSearchParams({ schid, derinlik, bc_goster: bcGoster });
    try {
      const d = await (await api(`/api/is/${encodeURIComponent(jobAdi)}?${q}`)).json();
      if (no !== state.istekNo) return; // Eski istek iptal
      state.detay = d;
      state.seciliJob = d.is.job_adi;
      state.highlightId = null;
      state.agacYuklu = false;
      state.sablonYuklu = false;
      state.kunyeYuklu = false;

      // SCHID combo güncelle
      const cmb = $("cmb-schid");
      cmb.innerHTML = `<option value="">Tümü</option>`;
      for (const s of d.schidler || []) {
        const opt = document.createElement("option");
        opt.value = s;
        opt.textContent = `SCHID=${s}`;
        cmb.appendChild(opt);
      }
      cmb.value = d.aktif_schid || "";

      const b = d.is;
      $("lbl-secili").textContent =
        `Seçili İş: ${b.job_adi} • Tür: ${b.tur || "-"} • Durum: ${b.aktif ? "Aktif" : "Pasif"} • ` +
        `Saat: ${b.zaman_ozeti} • Doğrudan Ön: ${d.dogrudan_on_sart_sayisi} • Doğrudan Devam: ${d.dogrudan_devam_sayisi} (${d.sure_ms} ms)`;

      zamanTabloDoldur(d.zamanlamalar || []);
      semaVerisiYukle(d.sema);
      listedeSeciliyeKaydir(state.seciliJob);
      aktifSekmeYukle();
    } catch (e) {
      toast("İş detayı alınamadı: " + e.message);
    }
  }

  function zamanTabloDoldur(satirlar) {
    const tb = $("tbl-zaman-body");
    if (!satirlar.length) {
      tb.innerHTML = `<tr><td colspan="8" style="color:var(--muted)">Zamanlama tanımı yok.</td></tr>`;
      return;
    }
    tb.innerHTML = satirlar
      .map(
        (z) =>
          `<tr><td>${z.schid}</td><td>${z.startm}</td><td>${z.subtm}</td><td>${z.dotm}</td>` +
          `<td>${z.leadtm}</td><td>${z.tekrar}</td><td>${z.periyot}</td><td>${z.gun_ay}</td></tr>`
      )
      .join("");
  }

  async function aktifSekmeYukle() {
    if (!state.detay) return;
    const job = state.seciliJob;
    const schid = $("cmb-schid").value;

    if (state.aktifSekme === "kunye" && !state.kunyeYuklu) {
      const b = state.detay.is;
      const son = b.son_calisma && b.son_calisma_tarih !== b.son_calisma
        ? `${b.son_calisma_tarih} (${b.son_calisma})`
        : (b.son_calisma || "-");
      const satirlar = [
        ["JOB", b.job_adi, "İş (Job) adı"],
        ["JCL ID", b.jcl_id || "-", "JCL kütüphane indeksi"],
        ["MEMBER", b.member || "-", "JCL PDS üye adı"],
        ["SYSTEM", b.system || "-", "Sistem / uygulama adı"],
        ["USER ID", b.user_id || "-", "Kullanıcı kimliği"],
        ["MAIN ID", b.tur || "-", "Çalışma ortamı (ALL / XPJ / SY1)"],
        ["PROSE", b.prose || "-", "Prose doküman numarası"],
        ["SCHED", b.aktif ? "YES (Aktif)" : "NO (Pasif)", "Otomatik çizelgeleniyor mu"],
        ["STEPS", b.step_sayisi ?? 0, "JCL adım (STEP) sayısı"],
        ["DDS", b.dd_sayisi ?? 0, "JCL DD sayısı"],
        ["RUNS", b.calisma_sayisi ?? 0, "Toplam çalışma sayısı"],
        ["LAST-RUN", son, "Son çalışma (Jülyen → tarih)"],
        ["CALENDAR", b.takvim || "-", "CA-7 takvim adı"],
      ];
      $("tbl-kunye-body").innerHTML = satirlar
        .map(([a, v, ac]) => `<tr><td><b>${a}</b></td><td>${v}</td><td>${ac}</td></tr>`)
        .join("");
      state.kunyeYuklu = true;
    } else if (state.aktifSekme === "agac" && !state.agacYuklu) {
      $("tree-on").textContent = "Ağaç yükleniyor...";
      $("tree-dev").textContent = "Ağaç yükleniyor...";
      try {
        const d = await (await api(`/api/is/${encodeURIComponent(job)}/agac?schid=${encodeURIComponent(schid)}`)).json();
        agacRender("tree-on", "lbl-on-agac", "Ön Şart Ağacı", d.on_sart_agaci);
        agacRender("tree-dev", "lbl-dev-agac", "Devamındaki İşler Ağacı", d.devam_agaci);
        state.agacYuklu = true;
      } catch (e) {
        toast("Ağaç yüklenemedi: " + e.message);
      }
    } else if (state.aktifSekme === "sablon" && !state.sablonYuklu) {
      $("txt-sablon").textContent = "Şablon üretiliyor...";
      try {
        const metin = await (await api(`/api/is/${encodeURIComponent(job)}/sablon.txt?schid=${encodeURIComponent(schid)}`)).text();
        $("txt-sablon").textContent = metin;
        state.sablonYuklu = true;
      } catch (e) {
        toast("Şablon üretilemedi: " + e.message);
      }
    } else if (state.aktifSekme === "silinen") {
      silinenleriYukle();
    }
  }

  function agacRender(containerId, labelId, baslik, agac) {
    const bcNot = agac.beraber_calismaz_sayisi > 0 ? ` (${agac.beraber_calismaz_sayisi} beraber çalışmaz)` : "";
    $(labelId).textContent = `${baslik} — Bağlı: ${agac.toplam_bagli_is}${bcNot} • Derinlik: ${agac.maks_derinlik}`;
    const el = $(containerId);
    const frag = document.createDocumentFragment();
    let sayac = 0;
    const LIMIT = 1500;

    function gez(d, seviye) {
      if (sayac >= LIMIT) return;
      sayac++;
      const div = document.createElement("div");
      div.className = "tree-node";
      if (d.dongu) div.classList.add("tree-dongu");
      else if (d.beraber_calismaz) div.classList.add("tree-bc");
      else if (d.tur === "REF") div.classList.add("tree-ref");
      else if (d.tur === "XPJ") div.classList.add("tree-xpj");
      div.style.paddingLeft = `${seviye * 16 + 4}px`;
      const ek = d.dongu ? " [DÖNGÜ]" : (d.beraber_calismaz ? " [BERABER ÇALIŞMAZ]" : "");
      const saat = d.zaman_ozeti && d.zaman_ozeti !== "Zamanlama yok" ? ` — ${d.zaman_ozeti}` : "";
      div.textContent = `[S${seviye}] ${d.job_adi}${ek}${saat}`;
      div.ondblclick = () => isSec(d.job_adi);
      frag.appendChild(div);
      for (const c of d.cocuklar || []) gez(c, seviye + 1);
    }
    gez(agac.kok, 0);
    if (sayac >= LIMIT) {
      const uyari = document.createElement("div");
      uyari.className = "tree-node tree-ref";
      uyari.textContent = `... (İlk ${LIMIT} satır gösterildi; tam liste için Akış Şablonu / Excel kullanın)`;
      frag.appendChild(uyari);
    }
    el.replaceChildren(frag);
  }

  async function silinenleriYukle() {
    try {
      const d = await (await api("/api/silinenler")).json();
      $("lbl-silinen").textContent = `Silinen Akışlar — Toplam ${d.toplam} kayıt`;
      $("tbl-silinen-body").innerHTML = (d.satirlar || [])
        .map(
          (s) =>
            `<tr><td>${s.silinme_tarihi || ""}</td><td>${s.kayit_tipi || ""}</td><td><b>${s.job_adi || ""}</b></td>` +
            `<td>${s.detay || ""}</td><td>${s.kaynak_dosya || ""}</td></tr>`
        )
        .join("") || `<tr><td colspan="5" style="color:var(--muted)">Silinen akış kaydı yok.</td></tr>`;
    } catch (_) {}
  }

  // ------------------ 60 FPS HTML5 CANVAS GRAF MOTORU ------------------
  function renkPaleti(n, kritikVurgula) {
    if (n.dongu) return ["#FEF2F2", "#DC2626", "#991B1B"];
    if (n.beraber_calismaz) return ["#FDF2F8", "#DB2777", "#9D174D"];
    if (n.dongu_ref) return ["#F3F4F6", "#9CA3AF", "#4B5563"];
    if (n.rol === "secili") return ["#EFF6FF", "#2563EB", "#1D4ED8"];
    if (n.tur === "REF") return ["#F3F4F6", "#9CA3AF", "#4B5563"];
    if (n.tur === "XPJ") return ["#F5F3FF", "#7C3AED", "#5B21B6"];
    if (n.rol === "on") {
      return kritikVurgula && n.kritik ? ["#FFFBEB", "#F59E0B", "#B45309"] : ["#FFFBEB", "#D97706", "#92400E"];
    }
    return kritikVurgula && n.kritik ? ["#ECFDF5", "#F59E0B", "#B45309"] : ["#ECFDF5", "#059669", "#065F46"];
  }

  function semaVerisiYukle(sema) {
    state.nodeMap = new Map();
    for (const n of sema.dugumler || []) state.nodeMap.set(n.id, n);

    const bcEk = sema.beraber_calismaz_toplam > 0 ? ` • Beraber Çalışmaz (/): ${sema.beraber_calismaz_toplam}` : "";
    let kisitEk = "";
    if (sema.maks_seviye) {
      kisitEk = sema.oto_kisitlandi
        ? ` • <span style="color:#D97706"><b>Büyük akış: ±${sema.maks_seviye} seviye (${sema.dugumler.length} kart)</b></span>`
        : ` • ±${sema.maks_seviye} seviye (${sema.dugumler.length} kart)`;
    }
    $("lbl-sema-baslik").innerHTML =
      `<b>${sema.secili_id}</b> • Ön Şart: ${sema.on_sart_toplam} → <b>Seçili İş</b> → Devam: ${sema.devam_toplam}${bcEk}${kisitEk}`;

    const kBar = $("lbl-kritik-yol");
    const zincir = sema.kritik_zincir || [];
    if (zincir.length > 1) {
      const parcalar = zincir.map((ad) =>
        ad === sema.secili_id ? `<b style="color:var(--accent)">[${ad}]</b>` : `<b>${ad}</b>`
      );
      kBar.innerHTML = `<span style="color:#F59E0B;font-weight:700;">★ Ana Akış (${zincir.length} adım):</span> ${parcalar.join(" → ")}`;
      kBar.classList.remove("hidden");
    } else {
      kBar.classList.add("hidden");
    }

    if ((sema.dugumler || []).length > 8) {
      kartaOdakla(sema.secili_id);
    } else {
      sigdir();
    }
  }

  function canvasBoyutla() {
    const canvas = $("sema-canvas");
    const wrap = canvas.parentElement;
    const dpr = window.devicePixelRatio || 1;
    const w = Math.max(100, wrap.clientWidth);
    const h = Math.max(100, wrap.clientHeight);
    if (canvas.width !== Math.floor(w * dpr) || canvas.height !== Math.floor(h * dpr)) {
      canvas.width = Math.floor(w * dpr);
      canvas.height = Math.floor(h * dpr);
    }
    return { w, h, dpr };
  }

  function kartaOdakla(nodeId) {
    const n = state.nodeMap.get(nodeId);
    if (!n) return sigdir();
    const { w, h } = canvasBoyutla();
    state.scale = 1;
    state.camX = w / 2 - (n.x + KART_G / 2);
    state.camY = h / 2 - (n.y + KART_Y / 2);
    cizPlanla();
  }

  function sigdir() {
    if (!state.detay || !state.detay.sema.dugumler.length) return cizPlanla();
    const { w, h } = canvasBoyutla();
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (const n of state.detay.sema.dugumler) {
      if (n.x < minX) minX = n.x;
      if (n.y < minY) minY = n.y;
      if (n.x + KART_G > maxX) maxX = n.x + KART_G;
      if (n.y + KART_Y > maxY) maxY = n.y + KART_Y;
    }
    const pad = 44;
    const bw = Math.max(1, maxX - minX + pad * 2);
    const bh = Math.max(1, maxY - minY + pad * 2);
    state.scale = Math.min(1.2, Math.max(0.08, Math.min(w / bw, h / bh)));
    state.camX = w / 2 - ((minX + maxX) / 2) * state.scale;
    state.camY = h / 2 - ((minY + maxY) / 2) * state.scale;
    cizPlanla();
  }

  function cizPlanla() {
    if (state.rafPending) return;
    state.rafPending = true;
    requestAnimationFrame(() => {
      state.rafPending = false;
      canvasCiz();
    });
  }

  function yuvarlakDikdortgen(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.lineTo(x + w - r, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + r);
    ctx.lineTo(x + w, y + h - r);
    ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    ctx.lineTo(x + r, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - r);
    ctx.lineTo(x, y + r);
    ctx.quadraticCurveTo(x, y, x + r, y);
    ctx.closePath();
  }

  function canvasCiz(hedefCtx = null, customW = null, customH = null, customDpr = null) {
    const canvas = $("sema-canvas");
    const dim = hedefCtx ? { w: customW, h: customH, dpr: customDpr } : canvasBoyutla();
    const ctx = hedefCtx || canvas.getContext("2d");
    const { w, h, dpr } = dim;

    ctx.save();
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const bg = getComputedStyle(document.documentElement).getPropertyValue("--canvas-bg").trim() || "#f8fafc";
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, w, h);

    if (!state.detay || !state.detay.sema) {
      ctx.fillStyle = "#64748b";
      ctx.font = "14px Segoe UI, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("Soldan bir CA-7 işi seçin veya .txt dosyası yükleyin.", w / 2, h / 2);
      ctx.restore();
      return;
    }

    const sema = state.detay.sema;
    const kritikVurgula = $("chk-kritik").checked;
    const yanSoluk = $("chk-soluk").checked && kritikVurgula;
    const viewMinX = (-state.camX) / state.scale - 260;
    const viewMaxX = (w - state.camX) / state.scale + 260;
    const viewMinY = (-state.camY) / state.scale - 140;
    const viewMaxY = (h - state.camY) / state.scale + 140;

    ctx.translate(state.camX, state.camY);
    ctx.scale(state.scale, state.scale);

    const hl = state.highlightId;

    // 0) Sütun başlıkları (ÖN ŞART S1, SEÇİLİ İŞ, DEVAM S1...)
    if (state.scale >= 0.35 && sema.katmanlar) {
      const koyu = document.documentElement.getAttribute("data-theme") !== "acik";
      ctx.font = "700 11px Segoe UI, sans-serif";
      ctx.textAlign = "left";
      for (const kb of sema.katmanlar) {
        if (kb.x + KART_G < viewMinX || kb.x > viewMaxX || kb.y < viewMinY || kb.y > viewMaxY) continue;
        if (kb.katman === 0) ctx.fillStyle = koyu ? "#60A5FA" : "#1D4ED8";
        else if (kb.katman < 0) ctx.fillStyle = koyu ? "#FBBF24" : "#92400E";
        else ctx.fillStyle = koyu ? "#34D399" : "#065F46";
        ctx.fillText(kb.baslik, kb.x + 6, kb.y);
      }
    }

    // 1) Kenarlar (Önce yan dallar, en üstte Kritik Yol okları — Viewport Culling ile)
    const kenarCiz = (sadeceKritik) => {
      for (const e of sema.kenarlar) {
        const isK = kritikVurgula && Boolean(e.kritik);
        if (sadeceKritik !== isK) continue;
        const k = state.nodeMap.get(e.kaynak);
        const t = state.nodeMap.get(e.hedef);
        if (!k || !t) continue;
        const x1 = k.x + KART_G, y1 = k.y + KART_Y / 2;
        const x2 = t.x, y2 = t.y + KART_Y / 2;
        if (Math.max(x1, x2) < viewMinX || Math.min(x1, x2) > viewMaxX ||
            Math.max(y1, y2) < viewMinY || Math.min(y1, y2) > viewMaxY) {
          continue;
        }
        const ilgili = !hl || e.kaynak === hl || e.hedef === hl;
        ctx.save();
        if (hl) {
          ctx.globalAlpha = ilgili ? 1.0 : 0.12;
        } else if (isK) {
          ctx.globalAlpha = 1.0;
        } else {
          ctx.globalAlpha = yanSoluk ? 0.22 : 0.72;
        }

        if (hl && ilgili) {
          ctx.strokeStyle = isK ? "#F59E0B" : "#3B82F6";
          ctx.lineWidth = isK ? 3.2 : 2.3;
        } else if (isK) {
          ctx.strokeStyle = "#F59E0B";
          ctx.lineWidth = 3.0;
        } else if (e.beraber_calismaz) {
          ctx.strokeStyle = "#DB2777";
          ctx.lineWidth = 1.5;
        } else if (e.dongu) {
          ctx.strokeStyle = "#9CA3AF";
          ctx.lineWidth = 1.4;
        } else {
          ctx.strokeStyle = "#64748B";
          ctx.lineWidth = 1.5;
        }
        if ((e.dongu || e.beraber_calismaz) && !isK) ctx.setLineDash([6, 4]);

        ctx.beginPath();
        ctx.moveTo(x1, y1);
        if (x2 > x1 + 10) {
          const dx = (x2 - x1) * 0.45;
          ctx.bezierCurveTo(x1 + dx, y1, x2 - dx, y2, x2, y2);
        } else {
          const ustY = Math.min(y1, y2) - 65;
          ctx.bezierCurveTo(x1 + 40, ustY, x2 - 40, ustY, x2, y2);
        }
        ctx.stroke();

        // Ok ucu
        ctx.setLineDash([]);
        ctx.fillStyle = ctx.strokeStyle;
        const ucBoy = isK ? 9.5 : 7.5;
        const ucYari = isK ? 5.2 : 4.2;
        ctx.beginPath();
        ctx.moveTo(x2, y2);
        ctx.lineTo(x2 - ucBoy, y2 - ucYari);
        ctx.lineTo(x2 - ucBoy, y2 + ucYari);
        ctx.closePath();
        ctx.fill();
        ctx.restore();
      }
    };
    kenarCiz(false);
    kenarCiz(true);

    // 2) Kartlar (Viewport Culling)
    const detayGoster = state.scale >= 0.35;
    for (const n of sema.dugumler) {
      if (n.x + KART_G < viewMinX || n.x > viewMaxX || n.y + KART_Y < viewMinY || n.y > viewMaxY) {
        continue;
      }
      const [arka, kenar, vurgu] = renkPaleti(n, kritikVurgula);
      const isK = kritikVurgula && Boolean(n.kritik);
      const vurgulu = n.id === hl || n.id === state.hoverId;

      ctx.save();
      if (!hl && yanSoluk && !isK) ctx.globalAlpha = 0.45;
      yuvarlakDikdortgen(ctx, n.x, n.y, KART_G, KART_Y, 8);
      ctx.fillStyle = arka;
      ctx.fill();

      // Üst şerit
      ctx.save();
      ctx.clip();
      ctx.fillStyle = kenar;
      ctx.fillRect(n.x, n.y, KART_G, 7);
      ctx.restore();

      ctx.strokeStyle = kenar;
      ctx.lineWidth = (n.rol === "secili" || isK || vurgulu) ? 2.8 : 1.5;
      if (n.beraber_calismaz || n.dongu_ref) ctx.setLineDash([6, 3]);
      ctx.stroke();
      ctx.setLineDash([]);

      if (detayGoster) {
        ctx.fillStyle = "#111827";
        ctx.font = "700 13px Segoe UI, sans-serif";
        ctx.textAlign = "left";
        ctx.fillText(n.job_adi, n.x + 12, n.y + 28, KART_G - 24);

        let saat = n.zaman_ozeti || "-";
        if (n.beraber_calismaz && (saat === "-" || saat === "Zamanlama yok")) saat = "Alt akış gösterilmez";
        if (saat.length > 26) saat = saat.slice(0, 25) + "…";
        ctx.fillStyle = "#374151";
        ctx.font = "11.5px Segoe UI, sans-serif";
        ctx.fillText(saat, n.x + 12, n.y + 49, KART_G - 24);

        let rozet = `${n.tur} · ${n.aktif ? "Aktif" : "Pasif"} · S${n.seviye}`;
        if (n.dongu_ref) rozet = `DÖNGÜ REF · S${n.seviye}`;
        else if (n.beraber_calismaz) rozet = n.rol === "secili" ? "SEÇİLİ · BERABER ÇALIŞMAZ" : `BERABER ÇALIŞMAZ · S${n.seviye}`;
        else if (n.rol === "secili") rozet = `SEÇİLİ · ${n.tur}`;
        else if (isK) rozet = `★ ANA AKIŞ · S${n.seviye}`;
        else if (n.tur === "REF") rozet = "DIŞ / REF";
        ctx.fillStyle = vurgu;
        ctx.font = "700 10.5px Segoe UI, sans-serif";
        ctx.fillText(rozet, n.x + 12, n.y + 69, KART_G - 24);
      }
      ctx.restore();
    }
    ctx.restore();
  }

  function ekranToDunya(clientX, clientY) {
    const rect = $("sema-canvas").getBoundingClientRect();
    const sx = clientX - rect.left;
    const sy = clientY - rect.top;
    return {
      sx, sy,
      wx: (sx - state.camX) / state.scale,
      wy: (sy - state.camY) / state.scale,
    };
  }

  function kartBul(wx, wy) {
    if (!state.detay) return null;
    for (const n of state.detay.sema.dugumler) {
      if (wx >= n.x && wx <= n.x + KART_G && wy >= n.y && wy <= n.y + KART_Y) return n;
    }
    return null;
  }

  // ------------------ DOSYA YÜKLE / SENKRON / PNG ------------------
  async function dosyaYukleGonder(file) {
    if (!file) return;
    const temizle = confirm(`"${file.name}" yüklenecek.\n\nMevcut veriler temizlenip sıfırdan yüklensin mi?\n(İptal derseniz mevcut verilerin üzerine birleştirilir)`);
    const fd = new FormData();
    fd.append("dosya", file);
    fd.append("temizle", temizle ? "true" : "false");
    toast(`"${file.name}" ayrıştırılıyor ve kaydediliyor...`, 15000);
    try {
      const r = await (await api("/api/yukle", { method: "POST", body: fd })).json();
      toast(`Yüklendi: ${r.is_sayisi} iş, ${r.baglanti_sayisi} bağlantı (${r.sure_ms} ms)`, 5000);
      await ozetYukle();
      await listeYukle();
    } catch (e) {
      toast("Yükleme hatası: " + e.message, 6000);
    }
  }

  function pngIndir() {
    if (!state.detay) return;
    const canvas = $("sema-canvas");
    const a = document.createElement("a");
    a.download = `CA7_Sema_${state.seciliJob.replace("/", "_")}.png`;
    a.href = canvas.toDataURL("image/png");
    a.click();
  }

  // ------------------ OLAY BAĞLANTILARI ------------------
  function olaylariBagla() {
    const savedTema = localStorage.getItem("ca7_tema") || "acik";
    temaUygula(savedTema);
    $("cmb-tema").onchange = (e) => temaUygula(e.target.value);

    // Debounce arama
    let araTimer = null;
    $("txt-ara").oninput = () => {
      clearTimeout(araTimer);
      araTimer = setTimeout(listeYukle, 200);
    };
    $("chk-aktif").onchange = listeYukle;
    $("chk-bagli").onchange = listeYukle;
    $("chk-bc").onchange = listeYukle;
    $("job-list-viewport").onscroll = sanalListeCiz;

    // Sekmeler
    document.querySelectorAll(".tab").forEach((btn) => {
      btn.onclick = () => {
        document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
        document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
        btn.classList.add("active");
        state.aktifSekme = btn.dataset.tab;
        $(`tab-${state.aktifSekme}`).classList.add("active");
        if (state.aktifSekme === "sema") cizPlanla();
        else aktifSekmeYukle();
      };
    });

    // Şema kontrolleri
    $("chk-kritik").onchange = cizPlanla;
    $("chk-soluk").onchange = cizPlanla;
    $("cmb-schid").onchange = () => state.seciliJob && isSec(state.seciliJob, $("cmb-schid").value);
    $("cmb-derinlik").onchange = () => state.seciliJob && isSec(state.seciliJob, $("cmb-schid").value);
    $("chk-sema-bc").onchange = () => state.seciliJob && isSec(state.seciliJob, $("cmb-schid").value);
    $("btn-arti").onclick = () => { zoomMerkez(1.22); };
    $("btn-eksi").onclick = () => { zoomMerkez(1 / 1.22); };
    $("btn-100").onclick = () => state.detay && kartaOdakla(state.detay.sema.secili_id);
    $("btn-ilk").onclick = () => state.detay && kartaOdakla(state.detay.sema.ilk_id);
    $("btn-odak").onclick = () => state.detay && kartaOdakla(state.detay.sema.secili_id);
    $("btn-son").onclick = () => state.detay && kartaOdakla(state.detay.sema.son_id);
    $("btn-sigdir").onclick = sigdir;
    $("btn-png").onclick = pngIndir;

    function zoomMerkez(carpan) {
      const { w, h } = canvasBoyutla();
      const yeni = Math.min(3.0, Math.max(0.06, state.scale * carpan));
      const r = yeni / state.scale;
      state.camX = w / 2 - (w / 2 - state.camX) * r;
      state.camY = h / 2 - (h / 2 - state.camY) * r;
      state.scale = yeni;
      cizPlanla();
    }

    // Canvas mouse etkileşimleri
    const cv = $("sema-canvas");
    cv.addEventListener("wheel", (e) => {
      e.preventDefault();
      const { sx, sy } = ekranToDunya(e.clientX, e.clientY);
      const carpan = e.deltaY < 0 ? 1.18 : 1 / 1.18;
      const yeni = Math.min(3.0, Math.max(0.06, state.scale * carpan));
      const r = yeni / state.scale;
      state.camX = sx - (sx - state.camX) * r;
      state.camY = sy - (sy - state.camY) * r;
      state.scale = yeni;
      cizPlanla();
    }, { passive: false });

    let moved = false;
    cv.addEventListener("mousedown", (e) => {
      if (e.button !== 0) return;
      state.dragging = true;
      moved = false;
      state.dragStartX = e.clientX;
      state.dragStartY = e.clientY;
      state.dragCamX = state.camX;
      state.dragCamY = state.camY;
      cv.classList.add("dragging");
    });

    window.addEventListener("mousemove", (e) => {
      if (state.dragging) {
        const dx = e.clientX - state.dragStartX;
        const dy = e.clientY - state.dragStartY;
        if (Math.abs(dx) > 3 || Math.abs(dy) > 3) moved = true;
        state.camX = state.dragCamX + dx;
        state.camY = state.dragCamY + dy;
        cizPlanla();
        return;
      }
      if (e.target !== cv) return;
      const { sx, sy, wx, wy } = ekranToDunya(e.clientX, e.clientY);
      const k = kartBul(wx, wy);
      const tt = $("canvas-tooltip");
      if (k) {
        cv.style.cursor = "pointer";
        if (state.hoverId !== k.id) { state.hoverId = k.id; cizPlanla(); }
        tt.textContent = k.beraber_calismaz
          ? `${k.job_adi} — Beraber Çalışmaz (Mutual Exclusion)\nAlt dalları açılmaz. İlgili işe gitmek için çift tıklayın.`
          : `${k.job_adi}\nTür: ${k.tur} • Durum: ${k.aktif ? "Aktif" : "Pasif"} • Seviye: S${k.seviye}\nSaat: ${k.zaman_ozeti}\nTek tık: Okları vurgula • Çift tık: Merkez iş yap`;
        tt.style.left = `${Math.min(cv.clientWidth - 280, sx + 14)}px`;
        tt.style.top = `${Math.max(8, sy + 14)}px`;
        tt.classList.remove("hidden");
      } else {
        cv.style.cursor = "grab";
        if (state.hoverId !== null) { state.hoverId = null; cizPlanla(); }
        tt.classList.add("hidden");
      }
    });

    window.addEventListener("mouseup", (e) => {
      if (!state.dragging) return;
      state.dragging = false;
      cv.classList.remove("dragging");
      if (!moved && e.target === cv) {
        const { wx, wy } = ekranToDunya(e.clientX, e.clientY);
        const k = kartBul(wx, wy);
        state.highlightId = k ? (state.highlightId === k.id ? null : k.id) : null;
        cizPlanla();
      }
    });

    cv.addEventListener("dblclick", (e) => {
      const { wx, wy } = ekranToDunya(e.clientX, e.clientY);
      const k = kartBul(wx, wy);
      if (k) isSec(k.job_adi);
    });

    window.addEventListener("resize", cizPlanla);

    // Üst bar butonları
    $("btn-yukle").onclick = () => $("inp-dosya").click();
    $("inp-dosya").onchange = (e) => {
      if (e.target.files[0]) dosyaYukleGonder(e.target.files[0]);
      e.target.value = "";
    };

    $("btn-sabit").onclick = async () => {
      const yol = prompt("Sürekli senkronize edilecek CA-7 (.txt) dosyasının tam yolunu girin:", state.sabitDosya);
      if (yol === null) return;
      try {
        await api("/api/sabit-dosya", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ yol }),
        });
        toast("Sabit dosya yolu kaydedildi.");
        ozetYukle();
      } catch (e) {
        toast("Hata: " + e.message, 5000);
      }
    };

    $("btn-senkron").onclick = async () => {
      toast("Sabit dosya senkronize ediliyor...", 15000);
      try {
        const r = await (await api("/api/senkronize", { method: "POST" })).json();
        toast(
          `Senkron tamam (${r.sure_ms} ms): +${r.eklenen_is} yeni, ~${r.guncellenen_is} güncel, -${r.silinen_is} silinen`,
          6000
        );
        await ozetYukle();
        await listeYukle();
      } catch (e) {
        toast("Senkronizasyon hatası: " + e.message, 5000);
      }
    };

    $("btn-temizle").onclick = async () => {
      if (!confirm("CA-7 veritabanındaki tüm işler, zamanlamalar ve bağlantılar silinecek. Onaylıyor musunuz?")) return;
      try {
        await api("/api/temizle", { method: "POST" });
        state.detay = null;
        state.seciliJob = "";
        state.nodeMap.clear();
        $("lbl-secili").textContent = "Veritabanı temizlendi.";
        $("tbl-zaman-body").innerHTML = "";
        cizPlanla();
        await ozetYukle();
        await listeYukle();
        toast("Veritabanı temizlendi.");
      } catch (e) {
        toast("Temizleme hatası: " + e.message);
      }
    };

    $("btn-kapat").onclick = async () => {
      if (!confirm("CA-7 İş Akışı Yöneticisi kapatılsın mı?")) return;
      try { await api("/api/kapat", { method: "POST" }); } catch (_) {}
      window.close();
      document.body.innerHTML = "<div style='padding:40px;font-family:Segoe UI'>Uygulama kapatıldı. Bu pencereyi kapatabilirsiniz.</div>";
    };

    // Şablon indirme / kopyalama
    $("btn-sablon-kopyala").onclick = async () => {
      await navigator.clipboard.writeText($("txt-sablon").textContent || "");
      toast("Şablon panoya kopyalandı.");
    };
    $("btn-sablon-txt").onclick = () => {
      if (!state.seciliJob) return;
      const schid = encodeURIComponent($("cmb-schid").value);
      window.open(`/api/is/${encodeURIComponent(state.seciliJob)}/sablon.txt?schid=${schid}`, "_blank");
    };
    $("btn-sablon-xlsx").onclick = () => {
      if (!state.seciliJob) return;
      const schid = encodeURIComponent($("cmb-schid").value);
      window.location.href = `/api/is/${encodeURIComponent(state.seciliJob)}/sablon.xlsx?schid=${schid}`;
    };

    // Sürükle-bırak dosya yükleme
    const overlay = $("drop-overlay");
    let dragCount = 0;
    window.addEventListener("dragenter", (e) => {
      e.preventDefault();
      dragCount++;
      overlay.classList.remove("hidden");
    });
    window.addEventListener("dragleave", () => {
      dragCount = Math.max(0, dragCount - 1);
      if (dragCount === 0) overlay.classList.add("hidden");
    });
    window.addEventListener("dragover", (e) => e.preventDefault());
    window.addEventListener("drop", (e) => {
      e.preventDefault();
      dragCount = 0;
      overlay.classList.add("hidden");
      const file = e.dataTransfer?.files?.[0];
      if (file) dosyaYukleGonder(file);
    });
  }

  olaylariBagla();
  ozetYukle();
  listeYukle();
})();
