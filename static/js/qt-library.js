/* QT 影音庫 — 動態渲染、書卷篩選、排序、URL Hash 同步、原生 <dialog> 連播燈箱 */
(function () {
  "use strict";
  var root = document.querySelector(".qtlib");
  if (!root) return;

  var srcUrl = root.getAttribute("data-qtlib-src") || "/data/qtvideos.json";
  var sidebar = root.querySelector("[data-qtlib-sidebar]");
  var drawerBtn = root.querySelector("[data-qtlib-drawer-btn]");
  var mobileStrip = root.querySelector("[data-qtlib-mobile-strip]");
  var tPills = Array.prototype.slice.call(root.querySelectorAll("[data-qtlib-t]"));
  var bookBtns = Array.prototype.slice.call(root.querySelectorAll(".qtlib__book"));
  var currentEl = root.querySelector("[data-qtlib-current]");
  var countEl = root.querySelector("[data-qtlib-count]");
  var sortBtn = root.querySelector("[data-qtlib-sort]");
  var searchEl = root.querySelector("[data-qtlib-search]");
  var clearBtn = root.querySelector("[data-qtlib-clear]");
  var gridEl = root.querySelector("[data-qtlib-grid]");
  var emptyEl = root.querySelector("[data-qtlib-empty]");
  var moreWrap = root.querySelector("[data-qtlib-more-wrap]");
  var moreBtn = root.querySelector("[data-qtlib-more]");

  var modal = root.querySelector("[data-qtlib-modal]");
  var player = root.querySelector("[data-qtlib-player]");
  var modalTitle = root.querySelector("[data-qtlib-modal-title]");
  var modalBook = root.querySelector("[data-qtlib-modal-book]");
  var prevBtn = root.querySelector("[data-qtlib-prev]");
  var nextBtn = root.querySelector("[data-qtlib-next]");
  var articleBtn = root.querySelector("[data-qtlib-article]");

  var BATCH = 60;
  var data = null;
  var state = { testament: "", book: "", q: "", sort: "order", limit: BATCH };
  var activePlaylist = [];
  var activeIndex = -1;
  var supportsDisplayTransition;

  function esc(s) {
    return String(s || "").replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function norm(s) {
    return String(s || "").toLowerCase().replace(/\s+/g, "");
  }

  function buildArticleUrl(subId, slug) {
    if (!subId || !slug) return "";
    return "/daily-qt/" + encodeURIComponent(subId) + "/" + encodeURIComponent(slug) + "/";
  }

  function cardHtml(v, idx) {
    var title = esc(v.passage);
    var date = esc(v.date);
    var book = esc(v.book || "");
    var yt = encodeURIComponent(v.yt || "");
    var articleUrl = buildArticleUrl(v.subId, v.slug);
    var linkHtml = articleUrl
      ? '<a class="qtlib__article-link" href="' + articleUrl + '">閱讀 QT ↗</a>'
      : "";
    var metaText = [book, date].filter(Boolean).join(" · ");

    return (
      '<article class="qtlib__card">' +
        '<button type="button" class="qtlib__thumb" data-idx="' + idx + '" data-yt="' + yt + '" aria-label="播放 ' + title + '">' +
          '<img loading="lazy" width="320" height="180" src="https://i.ytimg.com/vi/' + yt + '/mqdefault.jpg" alt="' + title + '">' +
          '<span class="qtlib__play" aria-hidden="true">▶</span>' +
        "</button>" +
        '<div class="qtlib__info">' +
          '<span class="qtlib__cardtitle">' + title + "</span>" +
          '<div class="qtlib__card-foot">' +
            '<span class="qtlib__cardbook">' + metaText + "</span>" +
            linkHtml +
          "</div>" +
        "</div>" +
      "</article>"
    );
  }

  function syncNavUI() {
    bookBtns.forEach(function (b) {
      var bt = b.getAttribute("data-testament") || "";
      var bb = b.getAttribute("data-book") || "";
      var match = bt === state.testament && bb === state.book;
      b.classList.toggle("is-active", match);
    });
    tPills.forEach(function (p) {
      var pt = p.getAttribute("data-qtlib-t") || "";
      p.classList.toggle("is-active", !state.book && pt === state.testament);
    });
    if (mobileStrip) {
      var mpills = mobileStrip.querySelectorAll(".qtlib__mpill");
      Array.prototype.forEach.call(mpills, function (m) {
        var mt = m.getAttribute("data-testament") || "";
        var mb = m.getAttribute("data-book") || "";
        m.classList.toggle("is-active", mt === state.testament && mb === state.book);
      });
    }
  }

  function syncMobileStrip(json) {
    if (!mobileStrip || !json) return;
    var pills = [
      { t: "", b: "", label: "全部", name: "全部影片" },
    ];
    (json.testaments || []).forEach(function (t) {
      pills.push({ t: t.id, b: "", label: t.name + " " + t.video_count, name: t.name + "全部" });
    });
    (json.testaments || []).forEach(function (t) {
      (t.books || []).forEach(function (b) {
        if ((b.videos || []).length > 0) {
          pills.push({ t: t.id, b: b.name, label: b.name + " " + b.videos.length, name: b.name });
        }
      });
    });
    mobileStrip.innerHTML = pills
      .map(function (p) {
        return (
          '<button type="button" class="qtlib__mpill" data-testament="' +
          esc(p.t) +
          '" data-book="' +
          esc(p.b) +
          '" data-name="' +
          esc(p.name) +
          '">' +
          esc(p.label) +
          "</button>"
        );
      })
      .join("");
  }

  function writeHash() {
    if (!window.history || !window.history.replaceState) return;
    var nextHash = "";
    if (state.book) {
      nextHash = "#book=" + encodeURIComponent(state.book);
    } else if (state.testament) {
      nextHash = "#t=" + encodeURIComponent(state.testament);
    }
    var base = window.location.pathname + window.location.search;
    window.history.replaceState(null, "", base + nextHash);
  }

  function applyHash() {
    var h = (window.location.hash || "").replace(/^#/, "");
    if (!h) {
      selectFilter("", "", "全部影片", false);
      return;
    }
    var parts = h.split("=");
    var key = parts[0];
    var val = "";
    try {
      val = decodeURIComponent(parts.slice(1).join("="));
    } catch (_) {
      val = "";
    }
    if (key === "book" && val) {
      var found = bookBtns.find(function (b) {
        return (b.getAttribute("data-book") || "") === val;
      });
      if (found) {
        selectFilter(found.getAttribute("data-testament") || "", val, found.getAttribute("data-name") || val, false);
        return;
      }
    }
    if (key === "t" && val) {
      var tp = tPills.find(function (p) {
        return (p.getAttribute("data-qtlib-t") || "") === val;
      });
      if (tp) {
        var label = val === "ntqt" ? "新約全部" : "舊約全部";
        selectFilter(val, "", label, false);
      }
    }
  }

  function selectFilter(testament, book, label, updateHash) {
    state.testament = testament || "";
    state.book = book || "";
    state.limit = BATCH;
    if (currentEl) currentEl.textContent = label || "全部影片";
    syncNavUI();
    if (updateHash !== false) writeHash();
    render();
  }

  function render() {
    if (!data || !gridEl) return;
    var q = norm(state.q);
    var groups = [];
    var flat = [];

    (data.testaments || []).forEach(function (t) {
      if (state.testament && t.id !== state.testament) return;
      (t.books || []).forEach(function (b) {
        if (state.book && b.name !== state.book) return;
        var vids = (b.videos || []).filter(function (v) {
          if (!q) return true;
          return norm((v.passage || "") + " " + (v.date || "") + " " + b.name).indexOf(q) !== -1;
        });
        if (!vids.length) return;
        var mapped = vids.map(function (v) {
          return {
            yt: v.yt || "",
            passage: v.passage || "",
            date: v.date || "",
            slug: v.slug || "",
            subId: t.id || "",
            testament: t.name || "",
            book: b.name || "",
          };
        });
        groups.push({ testament: t.name, book: b.name, videos: mapped });
      });
    });

    if (state.sort === "latest") {
      var allSorted = [];
      groups.forEach(function (g) {
        allSorted = allSorted.concat(g.videos);
      });
      allSorted.sort(function (a, b) {
        return String(b.date || "").localeCompare(String(a.date || ""));
      });
      groups = allSorted.length
        ? [{ testament: "最新上架", book: state.book || "依日期降序", videos: allSorted }]
        : [];
    }

    groups.forEach(function (g) {
      g.videos.forEach(function (item) {
        flat.push(item);
      });
    });
    activePlaylist = flat;

    var totalMatched = flat.length;
    if (countEl) countEl.textContent = totalMatched + " 支";

    if (!totalMatched) {
      gridEl.innerHTML = "";
      if (emptyEl) emptyEl.hidden = false;
      if (moreWrap) moreWrap.hidden = true;
      return;
    }

    if (emptyEl) emptyEl.hidden = true;

    var cap = state.book ? Infinity : state.limit;
    var remaining = cap;
    var html = [];
    var globalIdx = 0;

    for (var i = 0; i < groups.length && remaining > 0; i++) {
      var g = groups[i];
      var slice = remaining === Infinity ? g.videos : g.videos.slice(0, remaining);
      remaining = remaining === Infinity ? Infinity : remaining - slice.length;
      var cards = [];
      for (var j = 0; j < slice.length; j++) {
        cards.push(cardHtml(slice[j], globalIdx++));
      }
      html.push(
        '<section class="qtlib__section">' +
          '<h3 class="qtlib__section-hd">' + esc(g.testament) + " · " + esc(g.book) +
            "<small>" + g.videos.length + " 支</small></h3>" +
          '<div class="qtlib__cards">' + cards.join("") + "</div>" +
        "</section>"
      );
    }

    gridEl.innerHTML = html.join("");

    var shown = Math.min(totalMatched, cap);
    if (moreWrap && moreBtn) {
      if (shown < totalMatched) {
        moreBtn.textContent = "載入更多影片（已顯示 " + shown + " / " + totalMatched + " 支）";
        moreWrap.hidden = false;
      } else {
        moreWrap.hidden = true;
      }
    }
  }

  /* ===== 現代原生 <dialog> 動畫與 Fallback（依據 modern-web-guidance） ===== */
  function canTransitionDisplay() {
    if (supportsDisplayTransition !== undefined) return supportsDisplayTransition;
    if (!window.CSS || !window.CSS.supports || !window.CSS.supports("transition-behavior", "allow-discrete") || !document.body) {
      supportsDisplayTransition = false;
      return false;
    }
    var probe = document.createElement("div");
    probe.style.cssText = "transition: display 1s allow-discrete !important; display: block;";
    document.body.appendChild(probe);
    window.getComputedStyle(probe).display;
    probe.style.display = "none";
    supportsDisplayTransition = window.getComputedStyle(probe).display === "block";
    probe.remove();
    return supportsDisplayTransition;
  }

  function supportsTopLayerExit() {
    return Boolean(window.CSS && window.CSS.supports && window.CSS.supports("overlay", "auto") && canTransitionDisplay());
  }

  function closeTopLayer() {
    if (!modal || !modal.open) return;
    if (!supportsTopLayerExit()) {
      modal.setAttribute("data-closing", "");
      var anims = modal.getAnimations ? modal.getAnimations({ subtree: true }) : [];
      if (anims.length > 0) {
        Promise.race([
          Promise.allSettled(anims.map(function (a) { return a.finished; })),
          new Promise(function (r) { window.setTimeout(r, 400); }),
        ]).then(function () {
          if (!modal.hasAttribute("data-closing")) return;
          modal.removeAttribute("data-closing");
          if (modal.open) modal.close();
        });
        return;
      }
      modal.removeAttribute("data-closing");
    }
    modal.close();
  }

  function showVideoAt(idx) {
    if (!modal || !player || idx < 0 || idx >= activePlaylist.length) return;
    var item = activePlaylist[idx];
    if (!item || !item.yt) return;
    activeIndex = idx;

    player.innerHTML =
      '<iframe src="https://www.youtube.com/embed/' +
      encodeURIComponent(item.yt) +
      '?autoplay=1&rel=0" title="' +
      esc(item.passage) +
      '" allow="autoplay; encrypted-media; picture-in-picture; fullscreen" allowfullscreen loading="lazy"></iframe>';

    if (modalTitle) modalTitle.textContent = item.passage || "影片播放";
    if (modalBook) {
      modalBook.textContent = [item.book, item.date].filter(Boolean).join(" · ");
    }
    if (prevBtn) prevBtn.disabled = idx <= 0;
    if (nextBtn) nextBtn.disabled = idx >= activePlaylist.length - 1;
    if (articleBtn) {
      var aUrl = buildArticleUrl(item.subId, item.slug);
      if (aUrl) {
        articleBtn.href = aUrl;
        articleBtn.hidden = false;
      } else {
        articleBtn.hidden = true;
      }
    }

    if (!modal.open) {
      modal.removeAttribute("data-closing");
      modal.showModal();
    }
  }

  if (modal) {
    modal.addEventListener("cancel", function (e) {
      e.preventDefault();
      closeTopLayer();
    });

    modal.addEventListener("close", function () {
      modal.removeAttribute("data-closing");
      if (player) player.innerHTML = "";
      modal.returnValue = "";
    });

    if (!("closedBy" in HTMLDialogElement.prototype)) {
      var pressedOutside = false;
      var isOutside = function (e) {
        var r = modal.getBoundingClientRect();
        return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
      };
      modal.addEventListener("pointerdown", function (e) {
        pressedOutside = isOutside(e);
      });
      modal.addEventListener("pointerup", function (e) {
        if (pressedOutside && isOutside(e)) closeTopLayer();
        pressedOutside = false;
      });
    }
  }

  /* ===== 事件綁定 ===== */
  tPills.forEach(function (pill) {
    pill.addEventListener("click", function () {
      var t = pill.getAttribute("data-qtlib-t") || "";
      var label = t === "ntqt" ? "新約全部" : (t === "otqt" ? "舊約全部" : "全部影片");
      selectFilter(t, "", label, true);
    });
  });

  bookBtns.forEach(function (btn) {
    btn.addEventListener("click", function () {
      selectFilter(
        btn.getAttribute("data-testament") || "",
        btn.getAttribute("data-book") || "",
        btn.getAttribute("data-name") || "全部影片",
        true
      );
      if (sidebar && drawerBtn && sidebar.classList.contains("is-open")) {
        sidebar.classList.remove("is-open");
        drawerBtn.setAttribute("aria-expanded", "false");
      }
    });
  });

  if (mobileStrip) {
    mobileStrip.addEventListener("click", function (e) {
      var mp = e.target.closest && e.target.closest(".qtlib__mpill");
      if (!mp) return;
      selectFilter(
        mp.getAttribute("data-testament") || "",
        mp.getAttribute("data-book") || "",
        mp.getAttribute("data-name") || "全部影片",
        true
      );
    });
  }

  if (drawerBtn && sidebar) {
    drawerBtn.addEventListener("click", function () {
      var open = sidebar.classList.toggle("is-open");
      drawerBtn.setAttribute("aria-expanded", open ? "true" : "false");
    });
  }

  if (sortBtn) {
    sortBtn.addEventListener("click", function () {
      state.sort = state.sort === "order" ? "latest" : "order";
      var isLatest = state.sort === "latest";
      sortBtn.setAttribute("aria-pressed", isLatest ? "true" : "false");
      sortBtn.textContent = isLatest ? "排序：最新上架" : "排序：書卷順序";
      state.limit = BATCH;
      render();
    });
  }

  if (searchEl) {
    var timer = 0;
    searchEl.addEventListener("input", function () {
      if (clearBtn) clearBtn.hidden = !searchEl.value;
      window.clearTimeout(timer);
      timer = window.setTimeout(function () {
        state.q = searchEl.value;
        state.limit = BATCH;
        render();
      }, 150);
    });
  }

  if (clearBtn && searchEl) {
    clearBtn.addEventListener("click", function () {
      searchEl.value = "";
      clearBtn.hidden = true;
      state.q = "";
      state.limit = BATCH;
      render();
      searchEl.focus();
    });
  }

  if (moreBtn) {
    moreBtn.addEventListener("click", function () {
      state.limit += BATCH;
      render();
    });
  }

  if (prevBtn) {
    prevBtn.addEventListener("click", function () {
      if (activeIndex > 0) showVideoAt(activeIndex - 1);
    });
  }
  if (nextBtn) {
    nextBtn.addEventListener("click", function () {
      if (activeIndex < activePlaylist.length - 1) showVideoAt(activeIndex + 1);
    });
  }

  root.addEventListener("click", function (e) {
    var thumb = e.target.closest && e.target.closest(".qtlib__thumb");
    if (thumb) {
      e.preventDefault();
      var idx = parseInt(thumb.getAttribute("data-idx") || "-1", 10);
      showVideoAt(idx);
      return;
    }
    if (e.target.closest && e.target.closest("[data-qtlib-close]")) {
      closeTopLayer();
    }
  });

  window.addEventListener("hashchange", function () {
    if (data) applyHash();
  });

  fetch(srcUrl, { credentials: "same-origin" })
    .then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    })
    .then(function (json) {
      data = json;
      syncMobileStrip(json);
      applyHash();
    })
    .catch(function () {
      if (gridEl) gridEl.innerHTML = '<div class="qtlib__empty">影片清單載入失敗，請重新整理。</div>';
    });
})();
