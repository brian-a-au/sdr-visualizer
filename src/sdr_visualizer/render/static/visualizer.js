/* sdr-visualizer client-side logic.
 *
 * Reads the embedded JSON payload, drives catalog rendering, search,
 * filtering, sorting, and the detail panel. No framework, no fetches,
 * no external state.
 */
(function () {
  "use strict";

  var dataNode = document.getElementById("sdr-data");
  if (!dataNode) {
    console.error("sdr-visualizer: payload script element missing");
    return;
  }
  var payload;
  try {
    payload = JSON.parse(dataNode.textContent);
  } catch (e) {
    console.error("sdr-visualizer: payload is not valid JSON", e);
    return;
  }

  /* ----- Build a flat catalog list ----- */

  var catalog = [];
  payload.components.forEach(function (c) { catalog.push(c); });
  payload.segments.forEach(function (s) { catalog.push(s); });
  payload.calculated_metrics.forEach(function (c) { catalog.push(c); });

  // Map id -> entry for O(1) lookup (used by detail panel reference links).
  // Precompute per-entry search/sort keys in the same pass: one O(n) walk at
  // load is cheaper than shipping a server-built index (which duplicated
  // name/description/formula text in the payload) and far cheaper than
  // recomputing per keystroke.
  var byId = Object.create(null);
  // cja_auto_sdr writes a derived field twice with one ID: as a metric or
  // dimension row, and as a derived field. Reference links use the ID alone.
  // A catalog row, a change row and the URL also give the type.
  var byTypeAndId = new Map();
  function typedKey(type, id) { return JSON.stringify([type, id]); }
  catalog.forEach(function (entry) {
    byId[entry.id] = entry;
    byTypeAndId.set(typedKey(entry.type, entry.id), entry);
    entry._search = [
      entry.id || "",
      entry.name || "",
      entry.description || "",
      entry.formula_text || "",
      (entry.tags || []).join(" "),
    ].join(" ").toLowerCase();
    entry._sortName = (entry.name || "").toLowerCase();
  });

  // Detail links and counts share the graph's resolved, deduplicated edges.
  var outgoing = Object.create(null);
  var unresolved = Object.create(null);
  (payload.graph.edges || []).forEach(function (edge) {
    (outgoing[edge.source] || (outgoing[edge.source] = [])).push(edge.target);
  });
  (payload.graph.unresolved || []).forEach(function (ref) {
    (unresolved[ref.source] || (unresolved[ref.source] = [])).push(ref);
  });
  var USED_BY_HELP = "Number of components in this snapshot that directly reference this component.";
  var USES_HELP = "Number of components in this snapshot directly referenced by this component.";

  // Typed identities keep supplementary evidence separate from reference navigation.
  var workspaceUsage = payload.workspace_usage;
  var workspaceByComponent = new Map();
  if (workspaceUsage) workspaceUsage.display.forEach(function (row) {
    workspaceByComponent.set(JSON.stringify([row.component.type, row.component.id]), row);
  });
  var workspacePage = 0;
  var WORKSPACE_PAGE_SIZE = 50;

  /* ----- DOM refs ----- */

  var $body = document.getElementById("catalog-body");
  var $empty = document.getElementById("catalog-empty");
  var $resultCount = document.getElementById("result-count");
  var $search = document.getElementById("search-input");
  var $typeFilter = document.getElementById("type-filter");
  var $descriptionFilter = document.getElementById("description-filter");
  var $referencesFilter = document.getElementById("references-filter");
  var $modifiedFilter = document.getElementById("modified-filter");
  var $detailPanel = document.getElementById("detail-panel");
  var $detailOverlay = document.getElementById("detail-overlay");
  var $detailBody = document.getElementById("detail-body");
  var $detailClose = document.getElementById("detail-close");
  var $headers = document.querySelectorAll(".catalog-table th.sortable");

  /* ----- State ----- */

  var sortKey = "type";
  var sortDir = "asc";
  // Always sort by name as a secondary key for stable ordering.
  // Master list kept in sorted order; re-sorted only when the sort key or
  // direction changes. applyFilters() filters it without re-sorting.
  var sortedCatalog = catalog.slice();
  var lastFiltered = [];
  var rowHtmlCache = new WeakMap();
  // Cap rendered rows — innerHTML parse + layout cost grows linearly and
  // blows the §6 filter budget past a few thousand rows. "Show all" opts out.
  var ROW_RENDER_CAP = 1000;

  /* ----- Shareable URL state (#q=...&types=...) -----
   * Catalog filters, sort, active view, and open detail entry live in
   * location.hash so a filtered view can be shared as a link. Restored
   * once at load; not a hashchange listener (back/forward not in scope).
   */

  var activeView = "catalog";
  var openDetailId = null;
  var openDetailEntry = null;
  var detailOpener = null;
  var detailOpenerRow = null;

  function updateHash() {
    var params = new URLSearchParams();
    var q = ($search.value || "").trim();
    if (q) params.set("q", q);
    var types = selectedTypes();
    if (types.length !== $typeFilter.querySelectorAll("input").length) params.set("types", types.join(","));
    if ($descriptionFilter.value !== "all") params.set("desc", $descriptionFilter.value);
    if ($referencesFilter.value !== REFS_DEFAULT) params.set("refs", $referencesFilter.value);
    if ($modifiedFilter.value !== "all") params.set("mod", $modifiedFilter.value);
    if (sortKey !== "type" || sortDir !== "asc") {
      params.set("sort", sortKey);
      params.set("dir", sortDir);
    }
    if (activeView !== "catalog") params.set("view", activeView);
    if (openDetailId) params.set("detail", openDetailId);
    // An ID alone opens the derived-field entry of a pair, so name the other one.
    if (openDetailId && openDetailEntry !== byId[openDetailId]) params.set("detail_type", openDetailEntry.type);
    var encoded = params.toString();
    try {
      history.replaceState(null, "", encoded ? "#" + encoded : location.pathname + location.search);
    } catch (e) {
      /* file:// in some browsers disallows replaceState; sharing just won't work there.
         Safari also rate-throttles replaceState, so the hash may lag during very rapid
         typing and self-corrects on pause. */
    }
  }

  function setSelectIfValid(select, value) {
    if (!value) return;
    for (var i = 0; i < select.options.length; i++) {
      if (select.options[i].value === value) {
        select.value = value;
        return;
      }
    }
  }

  function restoreFromHash() {
    if (!location.hash || location.hash.length < 2) return null;
    var params = new URLSearchParams(location.hash.slice(1));
    if (params.get("q")) $search.value = params.get("q");
    var typesParam = params.get("types");
    if (typesParam !== null) {
      var wanted = new Set();
      var validCount = 0;
      typesParam.split(",").forEach(function (t) {
        if (KNOWN_TYPES.has(t)) { wanted.add(t); validCount++; }
      });
      // Apply when at least one token is valid, or when the param is the
      // explicit empty state ("types=", every type unchecked). All-garbage
      // tokens still fall back to the default all-checked state.
      if (validCount > 0 || typesParam === "") {
        $typeFilter.querySelectorAll("input").forEach(function (input) {
          input.checked = wanted.has(input.value);
        });
      }
    }
    setSelectIfValid($descriptionFilter, params.get("desc"));
    setSelectIfValid($referencesFilter, params.get("refs"));
    setSelectIfValid($modifiedFilter, params.get("mod"));
    var VALID_SORT_KEYS = new Set(["name", "type", "in_degree", "modified_at"]);
    var sortParam = params.get("sort");
    if (sortParam && VALID_SORT_KEYS.has(sortParam)) {
      sortKey = sortParam;
      sortDir = params.get("dir") === "desc" ? "desc" : "asc";
    }
    return params;
  }

  // Honor --exclude-orphans by defaulting the references-filter dropdown.
  if (payload.meta && payload.meta.exclude_orphans_default) {
    var refSelect = document.getElementById("references-filter");
    if (refSelect) refSelect.value = "referenced";
  }

  // The references dropdown's at-rest value depends on a build flag
  // (--exclude-orphans). Only encode refs into the hash when the user
  // diverges from THIS build's default, so shared URLs don't impose one
  // build's default onto another's.
  var REFS_DEFAULT = (payload.meta && payload.meta.exclude_orphans_default) ? "referenced" : "all";

  // Allowed type tokens for URL restore, derived from the rendered
  // checkboxes so the template stays the single source of truth.
  var KNOWN_TYPES = new Set();
  $typeFilter.querySelectorAll("input").forEach(function (input) {
    KNOWN_TYPES.add(input.value);
  });

  /* ----- Helpers ----- */

  function escapeHtml(value) {
    if (value == null) return "";
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatTypeLabel(type, derivedKind) {
    switch (type) {
      case "metric": return "Metric";
      case "dimension": return "Dimension";
      case "derived_field":
        if (derivedKind === "dimension") return "Derived dimension";
        if (derivedKind === "metric") return "Derived metric";
        return "Derived field";
      case "segment": return "Segment";
      case "calculated_metric": return "Calc metric";
      default: return type;
    }
  }

  function formatDate(value) {
    if (!value) return "—";
    // The display is date-only and server timestamps lead with the date
    // ("YYYY-MM-DD..." — ISO or the cja_auto_sdr space shape), so take the
    // prefix directly. Date-parsing naive strings is engine-dependent:
    // Safari rejects the space shape outright, and Chrome reads it as LOCAL
    // time while the server-computed modified_ts assumed UTC — the shown
    // date could disagree with the modified filter by a day.
    var m = /^(\d{4}-\d{2}-\d{2})/.exec(String(value));
    if (m) return m[1];
    // Only text that is not an ISO date gets here, and a failed parse shows it as it is.
    // ast-grep-ignore: js-no-date-parse
    var date = new Date(value);
    if (isNaN(date.getTime())) return value;
    var y = date.getUTCFullYear();
    var mo = String(date.getUTCMonth() + 1).padStart(2, "0");
    var d = String(date.getUTCDate()).padStart(2, "0");
    return y + "-" + mo + "-" + d;
  }

  function tagsOf(entry) {
    return entry.tags || [];
  }

  /* ----- Filtering ----- */

  function selectedTypes() {
    var checked = $typeFilter.querySelectorAll("input:checked");
    var out = [];
    for (var i = 0; i < checked.length; i++) out.push(checked[i].value);
    return out;
  }

  function applyFilters() {
    var query = ($search.value || "").trim().toLowerCase();
    var types = selectedTypes();
    var typeSet = Object.create(null);
    types.forEach(function (t) { typeSet[t] = true; });
    var descriptionMode = $descriptionFilter.value;
    var referencesMode = $referencesFilter.value;
    var modifiedMode = $modifiedFilter.value;
    var modifiedDays = modifiedMode === "all" ? Infinity : Number(modifiedMode);
    var nowMs = Date.now();

    var filtered = sortedCatalog.filter(function (entry) {
      var typeMatches = typeSet[entry.type] || (entry.derived_kind && typeSet[entry.derived_kind]);
      if (!typeMatches) return false;

      if (query && entry._search.indexOf(query) === -1) return false;

      if (descriptionMode === "has" && !entry.description) return false;
      if (descriptionMode === "missing" && entry.description) return false;

      if (referencesMode === "referenced" && !((entry.in_degree || 0) > 0)) return false;
      if (referencesMode === "orphaned" && (entry.in_degree || 0) > 0) return false;

      if (modifiedDays !== Infinity) {
        if (!entry.modified_ts) return false;
        if ((nowMs - entry.modified_ts) / 86400000 > modifiedDays) return false;
      }

      return true;
    });

    lastFiltered = filtered;
    updateHash();
    renderRows(filtered, false);
  }

  function resort() {
    sortedCatalog.sort(compareEntries);
  }

  function compareEntries(a, b) {
    var primary = compareByKey(a, b, sortKey);
    if (primary !== 0) return sortDir === "desc" ? -primary : primary;
    if (sortKey !== "name") return compareByKey(a, b, "name");
    return 0;
  }

  function compareByKey(a, b, key) {
    var av = a[key];
    var bv = b[key];
    if (key === "in_degree") {
      av = av || 0;
      bv = bv || 0;
      return av - bv;
    }
    if (key === "modified_at") {
      return (a.modified_ts || 0) - (b.modified_ts || 0);
    }
    if (key === "name") {
      av = a._sortName;
      bv = b._sortName;
    } else {
      av = (av || "").toString().toLowerCase();
      bv = (bv || "").toString().toLowerCase();
    }
    if (av < bv) return -1;
    if (av > bv) return 1;
    return 0;
  }

  /* ----- Rendering ----- */

  // Rows on screen, in order. renderedSort names the order they were sorted by.
  var renderedRows = [];
  var renderedSort = "";

  function renderRows(entries, showAll) {
    var truncated = !showAll && entries.length > ROW_RENDER_CAP;
    var visible = truncated ? entries.slice(0, ROW_RENDER_CAP) : entries;
    var sort = sortKey + sortDir;
    if (sort !== renderedSort || !updateRowsInPlace(visible)) {
      $body.innerHTML = visible.map(rowHtml).join("");
    }
    renderedRows = visible;
    renderedSort = sort;
    if (truncated) {
      $body.insertAdjacentHTML("beforeend", '<tr class="catalog-truncated"><td colspan="7">Showing ' +
        ROW_RENDER_CAP + " of " + entries.length +
        ' rows · <button type="button" id="show-all-rows" class="ghost-button ui">Show all</button></td></tr>');
    }
    $empty.hidden = entries.length > 0;
    $resultCount.textContent = entries.length === catalog.length
      ? entries.length + " components"
      : entries.length + " of " + catalog.length;
    updateHeaderSortIndicators();
  }

  // With the sort unchanged, both lists are in the same order. Keep the rows
  // they share, so the browser does not parse and lay them out again.
  function updateRowsInPlace(visible) {
    var last = $body.lastElementChild;
    if (last && last.classList.contains("catalog-truncated")) last.remove();
    if ($body.children.length !== renderedRows.length) return false;
    var keep = new Set(visible);
    var kept = 0;
    renderedRows.forEach(function (entry) { if (keep.has(entry)) kept++; });
    if (kept * 2 < visible.length) return false;
    var row = $body.firstElementChild;
    var wanted = 0;
    var pending = "";
    renderedRows.forEach(function (entry) {
      var next = row.nextElementSibling;
      if (!keep.has(entry)) row.remove();
      else {
        while (visible[wanted] !== entry) pending += rowHtml(visible[wanted++]);
        if (pending) row.insertAdjacentHTML("beforebegin", pending);
        pending = "";
        wanted++;
      }
      row = next;
    });
    while (wanted < visible.length) pending += rowHtml(visible[wanted++]);
    if (pending) $body.insertAdjacentHTML("beforeend", pending);
    return true;
  }

  function rowHtml(entry) {
    // Row HTML is a pure function of the entry — build once, reuse on every
    // subsequent filter/sort render.
    if (!rowHtmlCache.has(entry)) rowHtmlCache.set(entry, buildRowHtml(entry));
    return rowHtmlCache.get(entry);
  }

  function buildRowHtml(entry) {
    var allTags = tagsOf(entry);
    var tags = allTags.slice(0, 4).map(function (t) {
      return '<span class="tag">' + escapeHtml(t) + "</span>";
    }).join("");
    if (allTags.length > 4) {
      tags += '<span class="tag">+' + (allTags.length - 4) + "</span>";
    }
    if (!tags) tags = "—";
    var desc = entry.description;
    var descHtml = desc
      ? escapeHtml(desc)
      : (entry.formula_text
          ? '<span class="mono">' + escapeHtml(entry.formula_text) + "</span>"
          : '<span class="is-missing-marker">(no description)</span>');
    var descClass = desc || entry.formula_text ? "col-description" : "col-description is-missing";
    var refs = entry.in_degree || 0;
    return (
      '<tr data-id="' + escapeHtml(entry.id) + '" data-type="' + escapeHtml(entry.type) + '">' +
        '<td class="col-name">' +
          '<div class="row-name-cell">' +
            '<button type="button" class="row-open">' + escapeHtml(entry.name) + "</button>" +
          "</div>" +
          '<span class="row-id mono">' + escapeHtml(entry.id) + "</span>" +
        "</td>" +
        '<td class="col-type"><span class="dot dot-' + escapeHtml(entry.type) + '"></span>' + escapeHtml(formatTypeLabel(entry.type, entry.derived_kind)) + "</td>" +
        '<td class="' + descClass + '">' + descHtml + "</td>" +
        '<td class="col-tags">' + tags + "</td>" +
        '<td class="col-refs num' + (refs === 0 ? " zero" : "") + '">' + escapeHtml(refs) + "</td>" +
        '<td class="col-modified">' + escapeHtml(formatDate(entry.modified_at)) + "</td>" +
        '<td class="col-owner">' + escapeHtml(entry.owner || "—") + "</td>" +
      "</tr>"
    );
  }

  function updateHeaderSortIndicators() {
    $headers.forEach(function (th) {
      th.classList.remove("is-sorted", "is-desc");
      th.removeAttribute("aria-sort");
      if (th.getAttribute("data-sort") === sortKey) {
        th.classList.add("is-sorted");
        if (sortDir === "desc") th.classList.add("is-desc");
        th.setAttribute("aria-sort", sortDir === "desc" ? "descending" : "ascending");
      }
    });
  }

  /* ----- Detail panel ----- */

  function openDetail(id, type) {
    var entry = (type && byTypeAndId.get(typedKey(type, id))) || byId[id];
    if (!entry) return;
    // Remember where keyboard focus was so closing the panel can return it.
    if (!openDetailId && document.activeElement && !$detailPanel.contains(document.activeElement)) {
      detailOpener = document.activeElement;
      var row = detailOpener.closest("#catalog-body tr[data-id]");
      detailOpenerRow = row && [row.getAttribute("data-type"), row.getAttribute("data-id")];
    }
    openDetailId = id;
    openDetailEntry = entry;
    updateHash();
    workspacePage = 0;
    $detailBody.innerHTML = detailHtml(entry);
    $detailPanel.classList.add("is-open");
    $detailPanel.setAttribute("aria-hidden", "false");
    $detailPanel.inert = false;
    setBackgroundInert(true);
    $detailOverlay.classList.add("is-open");
    $detailOverlay.setAttribute("aria-hidden", "false");
    document.body.style.overflow = "hidden";
    // The panel keeps its scroll position, so start each component at its name.
    $detailPanel.scrollTop = 0;
    // Also covers following a reference inside the panel, whose button is replaced.
    $detailClose.focus({ preventScroll: true });
  }

  function closeDetail() {
    if (!openDetailId) return;
    openDetailId = null;
    openDetailEntry = null;
    updateHash();
    // Wake the page and move focus out of the panel before hiding it, so the
    // panel is never aria-hidden while it still holds focus.
    setBackgroundInert(false);
    // A search that was still pending has replaced the rows. Find the same row
    // again, or go back to the search field when it no longer matches.
    if (detailOpenerRow && !document.contains(detailOpener)) {
      detailOpener = Array.from($body.querySelectorAll("tr[data-id]")).filter(function (row) {
        return row.getAttribute("data-id") === detailOpenerRow[1] && row.getAttribute("data-type") === detailOpenerRow[0];
      }).map(function (row) { return row.querySelector(".row-open"); })[0] || $search;
    }
    // An opener in a view that has since been hidden cannot take focus.
    if (detailOpener && document.contains(detailOpener) && detailOpener.getClientRects().length > 0) {
      detailOpener.focus({ preventScroll: true });
    } else if ($detailPanel.contains(document.activeElement)) {
      document.activeElement.blur();
    }
    detailOpener = null;
    detailOpenerRow = null;
    $detailPanel.classList.remove("is-open");
    $detailPanel.setAttribute("aria-hidden", "true");
    $detailPanel.inert = true;
    $detailOverlay.classList.remove("is-open");
    $detailOverlay.setAttribute("aria-hidden", "true");
    document.body.style.overflow = "";
  }

  // While the panel is open the rest of the page is inert, so Tab stays in
  // the panel. The overlay stays live so a click on it still closes the panel.
  function setBackgroundInert(isInert) {
    document.querySelectorAll("body > header, body > nav, body > section.view, body > footer").forEach(function (el) {
      el.inert = isInert;
    });
  }

  function detailHtml(entry) {
    var typeColor = '<span class="dot dot-' + escapeHtml(entry.type) + '"></span>';
    var pieces = [
      '<div class="detail-eyebrow">' + typeColor + escapeHtml(formatTypeLabel(entry.type, entry.derived_kind)) + "</div>",
      '<h2 class="detail-name">' + escapeHtml(entry.name) + "</h2>",
      '<div class="detail-id mono">' + escapeHtml(entry.id) + "</div>",
    ];

    if (entry.description) {
      pieces.push('<div class="detail-section"><h3>Description</h3><p class="detail-description">' + escapeHtml(entry.description) + "</p></div>");
    } else {
      pieces.push('<div class="detail-section"><h3>Description</h3><p class="detail-description is-missing">No description.</p></div>');
    }

    if (entry.type === "calculated_metric") {
      if (entry.formula_text) {
        pieces.push('<div class="detail-section"><h3>Formula</h3><div class="formula-block">' + escapeHtml(entry.formula_text) + "</div></div>");
      }
      var formulaTree = (payload.formula_trees || {})[entry.id];
      if (formulaTree) {
        pieces.push('<div class="detail-section"><h3>Anatomy</h3><div class="formula-tree">' + renderFormulaTree(formulaTree) + "</div></div>");
      }
      var calcMeta = '<dl class="detail-grid">';
      calcMeta += "<dt>Attribution</dt><dd>" + escapeHtml(entry.attribution_model || "—") + "</dd>";
      calcMeta += "<dt>Allocation</dt><dd>" + escapeHtml(entry.allocation || "—") + "</dd>";
      if (typeof entry.complexity_score === "number") {
        calcMeta += "<dt>Complexity</dt><dd>" + escapeHtml(entry.complexity_score) + "</dd>";
      }
      calcMeta += "</dl>";
      pieces.push('<div class="detail-section"><h3>Properties</h3>' + calcMeta + "</div>");
    } else if (entry.type === "segment") {
      var segMeta = '<dl class="detail-grid">';
      segMeta += "<dt>Nesting depth</dt><dd>" + escapeHtml(entry.nesting_depth || 0) + "</dd>";
      segMeta += "<dt>Containers</dt><dd>" + escapeHtml((entry.container_types || []).join(", ") || "—") + "</dd>";
      segMeta += "</dl>";
      pieces.push('<div class="detail-section"><h3>Properties</h3>' + segMeta + "</div>");

      var segTree = (payload.segment_trees || {})[entry.id];
      if (segTree) {
        pieces.push('<div class="detail-section"><h3>Anatomy</h3><div class="anatomy">' + renderSegmentTree(segTree) + "</div></div>");
      }
    } else {
      var compMeta = '<dl class="detail-grid">';
      compMeta += "<dt>Type</dt><dd>" + escapeHtml(formatTypeLabel(entry.type, entry.derived_kind)) + "</dd>";
      compMeta += "<dt>Data type</dt><dd>" + escapeHtml(entry.data_type || "—") + "</dd>";
      if (entry.polarity) compMeta += "<dt>Polarity</dt><dd>" + escapeHtml(entry.polarity) + "</dd>";
      compMeta += "</dl>";
      pieces.push('<div class="detail-section"><h3>Properties</h3>' + compMeta + "</div>");
    }

    var meta = '<dl class="detail-grid">';
    meta += '<dt aria-describedby="detail-used-by-help">Used by</dt><dd>' + escapeHtml(entry.in_degree || 0) + "</dd>";
    meta += '<dt aria-describedby="detail-uses-help">Uses</dt><dd>' + escapeHtml(entry.out_degree || 0) + "</dd>";
    meta += "<dt>Owner</dt><dd>" + escapeHtml(entry.owner || "—") + "</dd>";
    meta += "<dt>Modified</dt><dd>" + escapeHtml(formatDate(entry.modified_at)) + "</dd>";
    meta += "<dt>Created</dt><dd>" + escapeHtml(formatDate(entry.created_at)) + "</dd>";
    if (tagsOf(entry).length) {
      meta += "<dt>Tags</dt><dd>" + tagsOf(entry).map(function (t) {
        return '<span class="tag">' + escapeHtml(t) + "</span>";
      }).join(" ") + "</dd>";
    }
    meta += "</dl>";
    pieces.push('<div class="detail-section"><h3>Catalog</h3>' + meta +
      '<p id="detail-used-by-help" class="reference-help">Used by: ' + USED_BY_HELP + '</p>' +
      '<p id="detail-uses-help" class="reference-help">Uses: ' + USES_HELP + '</p></div>');

    var refs = outgoing[entry.id] || [];
    if (refs.length) {
      var listed = refs.map(function (r) {
        var label = byId[r].name + " · " + r;
        return '<li><button type="button" class="ref-link" data-id="' + escapeHtml(r) + '">' + escapeHtml(label) + '</button></li>';
      }).join("");
      pieces.push('<div class="detail-section"><h3>Uses these components</h3><ul class="detail-references">' + listed + "</ul></div>");
    }
    var missingRefs = unresolved[entry.id] || [];
    if (missingRefs.length) {
      var missingList = missingRefs.map(function (ref) {
        var reason = ref.reason === "ambiguous" ? "ambiguous in inventory" : "not in inventory; availability unverified";
        var type = ref.reference_type ? " · " + ref.reference_type : "";
        return '<li><span class="ref-dangling mono">' + escapeHtml(ref.reference + type) + " (" + reason + ")</span></li>";
      }).join("");
      var absenceHelp = missingRefs.some(function (ref) { return ref.reason === "missing"; })
        ? " Inventory absence leaves availability unverified." : "";
      pieces.push('<div class="detail-section"><h3>Unresolved outgoing references</h3><p>Excluded from Uses and graph edges.' + absenceHelp + '</p><ul class="detail-references">' + missingList + "</ul></div>");
    }

    pieces.push(workspaceUsageHtml(entry));
    return pieces.join("");
  }

  /* ----- Offline Workspace evidence ----- */

  function workspaceRow(entry) {
    return workspaceByComponent.get(JSON.stringify([entry.type, entry.id]));
  }

  function workspaceProjects(row) {
    return row && typeof row.result_index === "number"
      ? workspaceUsage.evidence.results[row.result_index].projects : [];
  }

  function workspaceProjectPage(row) {
    var projects = workspaceProjects(row);
    var start = workspacePage * WORKSPACE_PAGE_SIZE;
    var end = Math.min(start + WORKSPACE_PAGE_SIZE, projects.length);
    var html = '<p class="workspace-page-status" role="status" aria-live="polite">Showing ' + (start + 1) + '–' + end + ' of ' + projects.length + '</p>';
    if (projects.length > WORKSPACE_PAGE_SIZE) {
      html += '<div class="workspace-pagination"><button type="button" data-workspace-page="previous"' + (start === 0 ? ' disabled' : '') +
        '>Previous</button><button type="button" data-workspace-page="next"' + (end === projects.length ? ' disabled' : '') + '>Next</button></div>';
    }
    html += '<ul class="workspace-projects">' + projects.slice(start, end).map(function (project) {
      return '<li class="workspace-project"><span>' + escapeHtml(project.name === null ? "Name not supplied" : project.name) +
        '</span><span class="mono workspace-project-id">' + escapeHtml(project.id) + '</span></li>';
    }).join("") + '</ul>';
    return html;
  }

  function workspaceUsageHtml(entry) {
    var html = '<section class="detail-section workspace-usage" aria-label="Workspace project usage"><h3>Workspace project usage</h3>';
    if (!workspaceUsage) {
      return html + '<p>Not checked — Workspace usage was not collected or supplied.</p>' +
        '<dl class="detail-grid"><dt>Usage checked at</dt><dd>Not supplied.</dd><dt>Project scope</dt><dd>Not supplied.</dd><dt>Permission visibility</dt><dd>Unknown.</dd></dl></section>';
    }
    var row = workspaceRow(entry);
    var evidence = workspaceUsage.evidence;
    var collection = evidence.collection;
    var projects = workspaceProjects(row);
    var candidate = row && row.match_basis === "unverified_lookup";
    var state = row ? row.state : "not_checked";
    var message;
    if (state === "not_checked") {
      message = row && row.reason === "no_result_collected" ? "Not checked — requested, but no result was collected." : "Not checked — component was not included.";
    } else if (state === "failed") {
      message = "Lookup failed — no conclusion available.";
    } else if (projects.length && candidate) {
      message = "Possible project references returned by lookup; exact component and environment match unverified.";
    } else if (projects.length) {
      message = "Project references found (" + projects.length + ")" + (state === "partial" ? "; results are partial." : ".");
    } else if (state === "no_references_found") {
      message = "No project references found within the checked scope.";
    } else {
      message = "Partial or unverified lookup — no references returned; no conclusion available.";
    }
    html += '<p class="workspace-status">' + escapeHtml(message) + '</p>';
    var time = !row || row.time_quality === "missing" ? "Not supplied." :
      row.time_quality === "invalid" ? "Invalid timestamp supplied." : row.checked_at_utc;
    var scope = collection.project_scope;
    var scopeText = scope.kind === "explicit_projects" ? "Explicit projects (" + scope.project_ids.length + ")" : "Accessible projects";
    var details = [
      ["Usage checked at", time],
      ["Report generated at", payload.meta.generated_at],
      ["Project scope", scopeText],
      ["Permission visibility", collection.permission_visibility],
      ["Collection completion", collection.status],
      ["Component attempts", "Attempted " + workspaceUsage.summary.attempted + " of " + workspaceUsage.summary.requested + " requested components"],
      ["Result completion", workspaceUsage.summary.complete + " complete; " + workspaceUsage.summary.partial + " partial; " + workspaceUsage.summary.failed + " failed"],
      ["Platform", evidence.target.platform.toUpperCase()],
      ["Organization context", evidence.target.ims_org_id + " (supplied by report author)"],
      [evidence.target.platform === "aa" ? "Report suite" : "Data view", evidence.target.rsid || evidence.target.data_view_id],
      ["Snapshot binding", "Evidence matches this snapshot. Context supplied by the report author is not authentication."],
    ];
    if (evidence.target.platform === "aa") details.push(["Company context", evidence.target.global_company_id + " (supplied by report author)"]);
    if (row && row.failure) details.push(["Failure category", row.failure]);
    if (collection.source) details.push(["Lookup source", collection.source.sdk + " " + (collection.source.version || "version not supplied")]);
    html += '<dl class="detail-grid">' + details.map(function (pair) {
      return '<dt>' + escapeHtml(pair[0]) + '</dt><dd>' + escapeHtml(pair[1]) + '</dd>';
    }).join("") + '</dl>';
    if (row && row.time_quality === "future") html += '<p>Timestamp is after report generation; timing unverified.</p>';
    if (row && row.age_at_generation === "older_than_24h") html += '<p>More than 24 hours old when this report was generated.</p>';
    if (collection.retrieval) {
      var retrieval = collection.retrieval;
      html += '<h4>API retrieval</h4><dl class="detail-grid">' + [
        ["Status", retrieval.status], ["Started at", retrieval.started_at || "Timing unverified"],
        ["Finished at", retrieval.finished_at || "Timing unverified"], ["Requested visibility", retrieval.include_type],
        ["Request attempts", retrieval.request_attempts], ["Pages fetched", retrieval.pages_fetched],
        ["Projects discovered", retrieval.projects_discovered], ["Projects fetched", retrieval.projects_fetched],
        ["Projects failed", retrieval.projects_failed],
      ].map(function (pair) { return '<dt>' + escapeHtml(pair[0]) + '</dt><dd>' + escapeHtml(pair[1]) + '</dd>'; }).join("") + '</dl>';
    }
    var componentLimits = Array.from(new Set(row ? (row.component_limitations || row.limitations) : []));
    var componentLimitSet = new Set(componentLimits);
    var collectionLimits = Array.from(new Set(
      (collection.limitations || []).concat(collection.retrieval ? collection.retrieval.limitations : [])
    )).filter(function (limit) { return !componentLimitSet.has(limit); });
    if (componentLimits.length) html += '<h4>Component limits</h4><ul>' + componentLimits.map(function (limit) {
      return '<li>' + escapeHtml(limit) + '</li>';
    }).join("") + '</ul>';
    if (collectionLimits.length) {
      html += '<details class="workspace-collection-limits"><summary>Collection-wide limits (' + collectionLimits.length + ')</summary><ul>' +
        collectionLimits.map(function (limit) { return '<li>' + escapeHtml(limit) + '</li>'; }).join("") +
        '</ul></details>';
    }
    if (state !== "not_checked") {
      html += '<p class="workspace-qualification">Results describe the checked scope only. Other projects may be inaccessible or uncollected. An empty result does not establish that this component is unused or safe to delete.</p>';
    }
    if (projects.length) {
      if (!candidate) html += '<p class="workspace-qualification">A project reference records a dependency observed in the collected evidence, not recent project activity.</p>';
      html += '<h4>' + (candidate ? "Possible project references" : "Project references") + ' (' + projects.length + ')</h4>';
      html += '<div class="workspace-project-page">' + workspaceProjectPage(row) + '</div>';
    }
    return html + '</section>';
  }

  /* ----- Anatomy renderers (segment + formula trees) ----- */

  function anatomyLink(node, original, label) {
    var target = Object.prototype.hasOwnProperty.call(node, "resolved_id") ? node.resolved_id : original;
    if (target && byId[target]) {
      return '<button type="button" class="ref-link" data-id="' + escapeHtml(target) + '">' + escapeHtml(label) + '</button>';
    }
    var reason = node.resolution_reason === "ambiguous" ? "ambiguous in inventory" : "not in inventory; availability unverified";
    return '<span class="ref-dangling">' + escapeHtml(label) + ' (' + reason + ')</span>';
  }

  function renderSegmentTree(node) {
    if (!node || typeof node !== "object") return "";
    switch (node.kind) {
      case "container": {
        var ctx = node.context || "";
        var inner = node.child ? renderSegmentTree(node.child) : "";
        return (
          '<div class="anatomy-container" data-context="' + escapeHtml(ctx) + '">' +
            '<div class="anatomy-label">' + escapeHtml(ctx) + "</div>" +
            inner +
          "</div>"
        );
      }
      case "logical": {
        var op = node.op || "and";
        var children = (node.children || []).map(renderSegmentTree).join("");
        return (
          '<div class="anatomy-logical">' +
            '<span class="anatomy-logical-op anatomy-op-' + escapeHtml(op) + '">' + escapeHtml(op) + "</span>" +
            '<div class="anatomy-children">' + children + "</div>" +
          "</div>"
        );
      }
      case "criterion": {
        var target = node.target_label || "value";
        var opLabel = node.op || "";
        var value = node.value !== undefined && node.value !== null ? JSON.stringify(node.value) : "";
        return (
          '<div class="anatomy-criterion">' +
            '<span class="criterion-target">' + (node.target_id ? anatomyLink(node, node.target_id, target) : escapeHtml(target)) + "</span>" +
            '<span class="criterion-op">' + escapeHtml(opLabel) + "</span>" +
            (value ? '<span class="criterion-value">' + escapeHtml(value) + "</span>" : "") +
          "</div>"
        );
      }
      case "segment_ref": {
        var sid = node.segment_id || "";
        return '<div class="anatomy-segment-ref">' + anatomyLink(node, sid, sid) + '</div>';
      }
      case "unknown":
      default:
        return '<div class="anatomy-unknown">' +
          (node.func ? "Unrecognized: " + escapeHtml(node.func) : "Unrecognized expression") +
          "</div>";
    }
  }

  function renderFormulaTree(node) {
    if (!node || typeof node !== "object") return "";
    switch (node.kind) {
      case "operation": {
        var op = node.op || "?";
        var names = node.arg_names || [];
        var args = (node.args || []).map(function (arg, index) {
          var name = names[index] ? '<span class="formula-arg-name">' + escapeHtml(names[index]) + "</span>" : "";
          return name ? '<div class="formula-named-arg">' + name + renderFormulaTree(arg) + "</div>" : renderFormulaTree(arg);
        }).join("");
        var options = Object.keys(node.options || {}).map(function (key) {
          return escapeHtml(key.replace(/-/g, " ") + ": " + node.options[key]);
        }).join(", ");
        return (
          '<div class="formula-op">' +
            '<span class="formula-op-name">' + escapeHtml(op) + "</span>" +
            (options ? '<span class="formula-options">' + options + "</span>" : "") +
          "</div>" +
          '<div class="formula-args">' + args + "</div>"
        );
      }
      case "metric_ref": {
        var mid = node.metric_id || "";
        var label = node.label || mid;
        var model = node.attribution
          ? ' <span class="formula-options">attribution: ' + escapeHtml(node.attribution) + "</span>" : "";
        return '<div class="formula-metric-ref">' + anatomyLink(node, mid, label) + model + '</div>';
      }
      case "segment_ref":
        return renderSegmentTree(node);
      case "filtered_formula":
        return '<div class="formula-segment-scope">Filters' +
          (node.filters || []).map(renderSegmentTree).join("") + '</div>' + renderFormulaTree(node.child);
      case "constant": {
        return '<div class="formula-constant">' + escapeHtml(JSON.stringify(node.value)) + "</div>";
      }
      case "segment_scope": {
        var sid = node.segment_id || "";
        var inner = node.child ? renderFormulaTree(node.child) : "";
        return (
          '<div class="formula-segment-scope">' +
            "scoped to " + anatomyLink(node, sid, sid) +
          "</div>" + inner
        );
      }
      case "unknown":
      default:
        return '<div class="anatomy-unknown">' +
          (node.func ? "Unrecognized: " + escapeHtml(node.func) : "Unrecognized expression") +
          "</div>";
    }
  }

  /* ----- Wiring ----- */

  // Shared by the catalog and graph search boxes — the two are documented
  // as matching, so the value lives in one place.
  var SEARCH_DEBOUNCE_MS = 120;

  var searchDebounceTimer = null;
  $search.addEventListener("input", function () {
    clearTimeout(searchDebounceTimer);
    searchDebounceTimer = setTimeout(applyFilters, SEARCH_DEBOUNCE_MS);
  });
  $typeFilter.addEventListener("change", applyFilters);
  $descriptionFilter.addEventListener("change", applyFilters);
  $referencesFilter.addEventListener("change", applyFilters);
  $modifiedFilter.addEventListener("change", applyFilters);

  $headers.forEach(function (th) {
    th.addEventListener("click", function () {
      var key = th.getAttribute("data-sort");
      if (sortKey === key) {
        sortDir = sortDir === "asc" ? "desc" : "asc";
      } else {
        sortKey = key;
        sortDir = key === "in_degree" || key === "modified_at" ? "desc" : "asc";
      }
      resort();
      applyFilters();
    });
  });

  $body.addEventListener("click", function (event) {
    if (event.target.closest("#show-all-rows")) {
      renderRows(lastFiltered, true);
      // The pressed button is gone. Continue from the first row it added.
      var firstNew = $body.querySelectorAll(".row-open")[ROW_RENDER_CAP];
      if (firstNew) firstNew.focus({ preventScroll: true });
      return;
    }
    var row = event.target.closest("tr[data-id]");
    if (row) openDetail(row.getAttribute("data-id"), row.getAttribute("data-type"));
  });

  $detailClose.addEventListener("click", closeDetail);
  $detailOverlay.addEventListener("click", closeDetail);
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape") closeDetail();
  });

  $detailBody.addEventListener("click", function (event) {
    var pageButton = event.target.closest("button[data-workspace-page]");
    if (pageButton && !pageButton.disabled) {
      var direction = pageButton.getAttribute("data-workspace-page");
      workspacePage += direction === "next" ? 1 : -1;
      var pageContainer = $detailBody.querySelector(".workspace-project-page");
      pageContainer.innerHTML = workspaceProjectPage(workspaceRow(openDetailEntry));
      // Replacing a page removes the old focused button. Keep keyboard users
      // on the same control, or the available opposite control on the last page.
      var focusButton = pageContainer.querySelector('[data-workspace-page="' + direction + '"]:not(:disabled)') || pageContainer.querySelector('button:not(:disabled)');
      if (focusButton) focusButton.focus();
      return;
    }
    var btn = event.target.closest("button.ref-link");
    if (btn) openDetail(btn.getAttribute("data-id"));
  });

  var initialHashParams = restoreFromHash();
  resort();
  applyFilters();

  // Perf instrumentation consumed by scripts/perf_browser_check.py.
  // Not a public API. timeFilter bypasses the input debounce so the §6
  // filter-latency budget measures the actual work.
  window.__sdrPerf = {
    timeFilter: function (query) {
      clearTimeout(searchDebounceTimer);
      $search.value = query;
      return new Promise(function (resolve) {
        requestAnimationFrame(function () {
          var t0 = performance.now();
          applyFilters();
          // Include style/layout work caused by the new rows, then wait for
          // the following frame so callers measure completed browser work.
          $body.getBoundingClientRect();
          requestAnimationFrame(function () {
            resolve(performance.now() - t0);
          });
        });
      });
    },
    // Includes the truncation indicator row when the result set is capped.
    rowCount: function () { return $body.children.length; },
  };

  /* ===========================================================
   * Graph view (D3 force-directed)
   * =========================================================== */

  var GRAPH_NODE_THRESHOLD = (payload.meta && typeof payload.meta.max_graph_nodes === "number")
    ? payload.meta.max_graph_nodes
    : 1000;
  var GRAPH_EDGE_THRESHOLD = 8000;

  var $viewButtons = document.querySelectorAll(".view-button[data-view]");
  var $catalogView = document.getElementById("catalog-view");
  var $graphView = document.getElementById("graph-view");
  var $changesView = document.getElementById("changes-view");
  var $trendView = document.getElementById("trend-view");
  var $graphCanvas = document.getElementById("graph-canvas");
  var $graphSearch = document.getElementById("graph-search");
  var $graphTypeFilter = document.getElementById("graph-type-filter");
  var $graphOrphanFilter = document.getElementById("graph-orphan-filter");
  var $graphReset = document.getElementById("graph-reset");
  var $graphStats = document.getElementById("graph-stats");
  var $graphDegraded = document.getElementById("graph-degraded");
  var $graphRenderAnyway = document.getElementById("graph-render-anyway");

  var graphState = {
    initialized: false,
    simulation: null,
    nodeSel: null,
    linkSel: null,
    zoom: null,
    g: null,
    nodes: [],
    links: [],
    neighborMap: {},
    selectedTypes: {},
    orphanMode: "connected",
    query: "",
    hoverId: null,
  };

  function showView(name) {
    activeView = name;
    $catalogView.hidden = name !== "catalog";
    $graphView.hidden = name !== "graph";
    if ($changesView) $changesView.hidden = name !== "changes";
    if ($trendView) $trendView.hidden = name !== "trend";
    $viewButtons.forEach(function (b) {
      var isCurrent = b.getAttribute("data-view") === name;
      b.classList.toggle("is-active", isCurrent);
      if (isCurrent) b.setAttribute("aria-current", "page");
      else b.removeAttribute("aria-current");
    });
    if (name === "graph" && !graphState.initialized) {
      maybeInitGraph();
    }
    if (name === "changes") initChanges();
    if (name === "trend") trendController.init();
    updateHash();
  }

  $viewButtons.forEach(function (b) {
    b.addEventListener("click", function () {
      var name = b.getAttribute("data-view");
      if (name === activeView) return;
      showView(name);
      // The tabs stay on screen while a long view scrolls. Start the next view
      // at its top, not at the scroll position of the view before it.
      var nav = b.closest(".view-nav");
      var section = document.getElementById(name + "-view");
      var top = section.getBoundingClientRect().top + window.scrollY - nav.offsetHeight;
      if (window.scrollY > top) window.scrollTo(0, top);
    });
  });

  // The two catalog entries of a derived field are one component, so the graph
  // draws the derived-field entry only. Edges name the ID alone and end there.
  function graphEntries() {
    return catalog.filter(function (entry) {
      return (entry.type !== "metric" && entry.type !== "dimension") ||
        !byTypeAndId.has(typedKey("derived_field", entry.id));
    });
  }

  function maybeInitGraph() {
    var totalNodes = graphEntries().length;
    var totalEdges = ((payload.graph && payload.graph.edges) || []).length;
    if (totalNodes > GRAPH_NODE_THRESHOLD || totalEdges > GRAPH_EDGE_THRESHOLD) {
      $graphDegraded.hidden = false;
      return;
    }
    initGraph();
  }

  // Wired once — re-entering the graph view before opting in must not
  // stack duplicate listeners. initGraph() self-guards on re-entry.
  $graphRenderAnyway.addEventListener("click", function () {
    $graphDegraded.hidden = true;
    initGraph();
  });

  function initGraph() {
    if (graphState.initialized) return;
    graphState.initialized = true;
    if (!window.d3) {
      console.error("sdr-visualizer: D3 not loaded; graph view unavailable");
      return;
    }
    var d3 = window.d3;

    // Node copies derived from the catalog (id/type/name/in_degree all live
    // there) — D3 mutates node objects, so don't share with the catalog.
    var srcEdges = (payload.graph && payload.graph.edges) || [];
    graphState.nodes = graphEntries().map(function (n) {
      return {
        id: n.id,
        type: n.type,
        derived_kind: n.derived_kind,
        label: n.name,
        in_degree: n.in_degree || 0,
        // Lowercased once for the graph search — recomputeGraphFilter must
        // not allocate per-node strings on every pass (same pattern as the
        // catalog's entry._search blob).
        _lc: ((n.name || "") + " " + n.id).toLowerCase(),
      };
    });
    graphState.links = srcEdges.map(function (e) { return { source: e.source, target: e.target }; });

    // Adjacency for hover-highlight. Null-prototype objects: ids come from
    // untrusted snapshots, and a component id like "constructor" would
    // otherwise hit inherited Object.prototype members in truthiness checks.
    graphState.neighborMap = Object.create(null);
    srcEdges.forEach(function (e) {
      (graphState.neighborMap[e.source] = graphState.neighborMap[e.source] || Object.create(null))[e.target] = true;
      (graphState.neighborMap[e.target] = graphState.neighborMap[e.target] || Object.create(null))[e.source] = true;
    });

    // One-time neighbor counts — recomputeGraphFilter runs per filter change and
    // must not allocate Object.keys() per node.
    graphState.nodes.forEach(function (n) {
      var m = graphState.neighborMap[n.id];
      n._neighborCount = m ? Object.keys(m).length : 0;
    });

    // SVG setup
    var svg = d3.select($graphCanvas);
    var rect = $graphCanvas.getBoundingClientRect();
    var width = rect.width || 800;
    var height = rect.height || 560;
    svg.attr("viewBox", "0 0 " + width + " " + height);

    var g = svg.append("g");
    graphState.g = g;

    // The settled layout is about 150 * sqrt(nodes) wide and high. Let the user
    // zoom out until all of it fits, with a margin; a small graph fits at 0.2.
    var layoutSize = 170 * Math.sqrt(graphState.nodes.length);
    var minZoom = Math.min(0.2, Math.min(width, height) / layoutSize);
    graphState.zoom = d3.zoom()
      .scaleExtent([minZoom, 6])
      .on("zoom", function (event) {
        g.attr("transform", event.transform);
        g.classed("graph-labels-all", event.transform.k >= 1.4);
        growSymbols(event.transform.k);
      });
    svg.call(graphState.zoom);

    // Below a zoom of 0.2, symbols and lines would shrink to less than a pixel.
    // Let them grow in steps of two, so that few zoom events restyle the graph.
    var symbolGrowth = 1;
    function growSymbols(zoom) {
      var growth = zoom < 0.2 ? Math.pow(2, Math.ceil(Math.log2(0.3 / zoom))) : 1;
      if (growth === symbolGrowth) return;
      symbolGrowth = growth;
      g.classed("graph-far", growth > 1).style("--graph-growth", growth);
    }

    // Styles are inlined before this script runs, so computed custom
    // properties are the single color source for both CSS and D3 rendering.
    var computedColors = getComputedStyle(document.documentElement);
    function semanticColor(role) {
      return computedColors.getPropertyValue("--sdr-" + role).trim();
    }
    var color = {
      metric: semanticColor("component-metric"),
      dimension: semanticColor("component-dimension"),
      derived_field: semanticColor("component-derived-field"),
      segment: semanticColor("component-segment"),
      calculated_metric: semanticColor("visualizer-calculated-metric"),
    };
    var symbolType = {
      metric: d3.symbolCircle,
      dimension: d3.symbolSquare,
      derived_field: d3.symbolDiamond,
      segment: d3.symbolTriangle,
      calculated_metric: d3.symbolCross,
    };
    var symbolGenerator = Object.create(null);
    Object.keys(symbolType).forEach(function (type) {
      symbolGenerator[type] = d3.symbol().type(symbolType[type]);
    });
    var typeLabel = {
      metric: "Metric",
      dimension: "Dimension",
      derived_field: "Derived field",
      segment: "Segment",
      calculated_metric: "Calculated metric",
    };

    var linkSel = g.append("g")
      .attr("stroke", semanticColor("visualizer-graph-link"))
      .attr("stroke-opacity", 0.6)
      .selectAll("line")
      .data(graphState.links)
      .enter().append("line")
      .attr("class", "graph-edge");
    graphState.linkSel = linkSel;

    var nodeSel = g.append("g")
      .selectAll("g.graph-node")
      .data(graphState.nodes)
      .enter().append("g")
      .attr("class", "graph-node")
      .attr("role", "img")
      .attr("aria-label", function (d) {
        return d.label + " — " + (typeLabel[d.type] || "Component");
      });
    graphState.nodeSel = nodeSel;

    nodeSel.append("path")
      .attr("class", function (d) { return "graph-node-symbol graph-node-symbol-" + d.type; })
      .attr("d", function (d) {
        var radius = Math.max(3, Math.min(14, 3 + Math.sqrt(d.in_degree)));
        var generator = symbolGenerator[d.type] || symbolGenerator.metric;
        return generator.size(Math.PI * radius * radius)();
      })
      .attr("fill", function (d) { return color[d.type] || semanticColor("text-muted"); });

    nodeSel.append("text")
      .attr("dx", function (d) { return Math.max(4, Math.min(16, 4 + Math.sqrt(d.in_degree))); })
      .attr("dy", "0.32em")
      .text(function (d) { return d.label; });

    // Label culling: painting a text element per node is the dominant frame
    // cost at scale. Show labels for the highest-in-degree nodes by default;
    // zooming past 1.4x reveals all (see the zoom handler); hover/highlight
    // always reveals via CSS.
    var LABEL_BUDGET = 60;
    if (graphState.nodes.length > 200) {
      var labeled = Object.create(null);
      graphState.nodes.slice()
        .sort(function (a, b) { return b.in_degree - a.in_degree; })
        .slice(0, LABEL_BUDGET)
        .forEach(function (n) { labeled[n.id] = true; });
      nodeSel.classed("is-labeled", function (d) { return !!labeled[d.id]; });
    } else {
      nodeSel.classed("is-labeled", true);
    }

    nodeSel.on("mouseover", function (event, d) { graphState.hoverId = d.id; scheduleGraphPaint(); })
      .on("mouseout", function () { graphState.hoverId = null; scheduleGraphPaint(); })
      .on("click", function (event, d) { if (openDetailId !== d.id) openDetail(d.id); });

    // How far tick() draws the graph from its real positions. Only a large graph
    // that waits for its first tick is shifted; see WARM_MAX_NODES below.
    var shiftX = 0;
    var shiftY = 0;

    // A press that moves up to this many pixels on the screen is a click.
    var CLICK_DISTANCE = 4;
    // Where the pointer or the finger is on the screen. A drag gives its own place in
    // units of the graph, which depend on the zoom.
    function onScreen(event) {
      var source = event.sourceEvent;
      var touch = Array.prototype.find.call(source.changedTouches || [], function (t) {
        return t.identifier === event.identifier;
      });
      return [(touch || source).clientX, (touch || source).clientY];
    }

    nodeSel.call(d3.drag()
      .clickDistance(CLICK_DISTANCE)
      // A drag starts where the node shows.
      .subject(function (event, d) {
        return { x: d.x + shiftX, y: d.y + shiftY, pressed: onScreen(event), moved: false };
      })
      .on("start", function (event, d) {
        // Hold the node under the pointer while the layout runs. This does not wake a
        // layout at rest: on a large graph that blocks the page for seconds.
        if (graphState.simulation) { d.fx = event.x; d.fy = event.y; }
      })
      .on("drag", function (event, d) {
        var press = event.subject;
        if (!press.moved) {
          var now = onScreen(event);
          var distance = Math.hypot(now[0] - press.pressed[0], now[1] - press.pressed[1]);
          if (distance <= CLICK_DISTANCE) return;
          press.moved = true;
        }
        if (graphState.simulation) {
          if (graphState.simulation.alphaTarget() === 0) {
            graphState.simulation.alphaTarget(0.3).restart();
          }
          d.fx = event.x; d.fy = event.y;
        } else {
          // Radial mode: no simulation — move the node and repaint.
          d.x = event.x; d.y = event.y;
          tick();
        }
      })
      .on("end", function (event, d) {
        // The browser gives the click to the canvas when the pointer has left the small
        // symbol, so open the details here. A tap keeps the browser's own click: with
        // the panel already open, that click would close it.
        if (!event.subject.moved && event.sourceEvent.type === "mouseup") openDetail(d.id);
        if (!graphState.simulation) return;
        if (!event.active) graphState.simulation.alphaTarget(0);
        d.fx = null; d.fy = null;
      }));

    // Force-directed layouts look strange with very few nodes — below 20,
    // skip the simulation and place nodes evenly on a circle. d3.forceLink is
    // still used (when simulating) to resolve edge endpoints; in radial mode
    // we resolve them ourselves before painting.
    var RADIAL_THRESHOLD = 20;
    if (graphState.nodes.length > 0 && graphState.nodes.length < RADIAL_THRESHOLD) {
      graphState.simulation = null;
      radialLayout();
      tick();
    } else {
      // Degraded physics — a coarser Barnes-Hut theta and faster alpha decay
      // trade a little layout quality for ~30% cheaper ticks and earlier
      // settling — applies on either axis: above the opt-in gate
      // (GRAPH_NODE_THRESHOLD, --max-graph-nodes — the user was warned), or
      // above the 1,000-node line where tick cost was measured to hurt
      // (§6's interactive ceiling). Raising --max-graph-nodes to skip the
      // "Render anyway" click must not silently buy full-precision physics
      // at 5k nodes.
      var FRAME_MS = 1000 / 60;
      var CATCH_UP_BUDGET_MS = 50;
      var MAX_MISSED = 8;
      var missed = 0;
      var lastTickAt = 0;
      var isLargeGraph = graphState.nodes.length > Math.min(GRAPH_NODE_THRESHOLD, 1000);
      graphState.simulation = d3.forceSimulation(graphState.nodes)
        .force("link", d3.forceLink(graphState.links).id(function (d) { return d.id; }).distance(60).strength(0.5))
        .force("charge", d3.forceManyBody().strength(-90).theta(isLargeGraph ? 1.2 : 0.9))
        .force("center", d3.forceCenter(width / 2, height / 2))
        .force("collide", d3.forceCollide().radius(function (d) {
          return Math.max(6, 5 + Math.sqrt(d.in_degree)) + 2;
        }))
        .alphaDecay(isLargeGraph ? 0.08 : 0.05)
        .on("tick", function () {
          shiftX = shiftY = 0;
          // The simulation runs one tick per frame. When a frame takes longer
          // than 1/60 s, catch up on missed ticks before painting once: the
          // tick sequence, and so the final layout, stays the same. A drag
          // (alphaTarget above 0) gets short frames instead.
          var started = performance.now();
          // Time since the last painted tick, in ticks. This frame's own tick is
          // already done; a remainder carries over to the next frame.
          missed = lastTickAt ? missed + (started - lastTickAt) / FRAME_MS - 1 : 0;
          missed = Math.max(0, Math.min(missed, MAX_MISSED));
          var simulation = graphState.simulation;
          while (
            missed >= 1 &&
            simulation.alphaTarget() === 0 &&
            simulation.alpha() >= simulation.alphaMin() &&
            performance.now() - started < CATCH_UP_BUDGET_MS
          ) {
            simulation.tick();
            missed--;
          }
          lastTickAt = started;
          tick();
        })
        .on("end", function () {
          lastTickAt = 0;
          // Async settling can move a hovered node out from under a
          // stationary pointer with no mouseout. When the simulation ends,
          // drop a hover the browser no longer reports as hovered.
          if (graphState.hoverId !== null && !$graphCanvas.querySelector("g.graph-node:hover")) {
            graphState.hoverId = null;
            scheduleGraphPaint();
          }
        })
        .stop();

      // Warm-start: run the early high-energy ticks synchronously before
      // first paint so the graph appears mostly settled instead of exploding
      // into place — until near-settled (alpha threshold, immune to decay
      // retunes) or the time budget elapses, whichever comes first. A fixed
      // tick count froze the view switch for seconds at 5k nodes (~18ms/
      // tick); graphs that can't settle in budget hand the remainder to the
      // async simulation (page stays interactive).
      // Above WARM_MAX_NODES even one tick is slow (about 100 ms at 20k nodes), and
      // the few that fit in the budget settle nothing. Such a graph shows its
      // starting positions first, and every tick runs after that paint.
      // Manual tick() does not dispatch the tick event, so paint once
      // explicitly, then restart wherever the warm-up got to (floored at low
      // alpha for the gentle finish fully-warmed graphs get).
      var WARM_BUDGET_MS = 150;
      var SETTLE_ALPHA = 0.02;
      var WARM_MAX_NODES = 5000;
      var startLayout = function () {
        graphState.simulation.alpha(Math.max(0.12, graphState.simulation.alpha())).restart();
      };
      var warmStart = performance.now();
      while (
        graphState.nodes.length <= WARM_MAX_NODES &&
        graphState.simulation.alpha() > SETTLE_ALPHA &&
        performance.now() - warmStart < WARM_BUDGET_MS
      ) {
        graphState.simulation.tick();
      }
      if (graphState.nodes.length <= WARM_MAX_NODES) {
        tick();
        startLayout();
      } else {
        // d3 starts the nodes around 0,0 and the first tick moves them to the
        // middle. Draw them there already, but leave their positions alone: the
        // final layout depends on them.
        shiftX = width / 2;
        shiftY = height / 2;
        tick();
        // A frame callback runs before its paint, a timer set in it runs after.
        requestAnimationFrame(function () { setTimeout(startLayout, 0); });
      }
    }

    function radialLayout() {
      var n = graphState.nodes.length;
      var radius = Math.max(60, Math.min(width, height) / 2 - 80);
      graphState.nodes.forEach(function (d, i) {
        var angle = (i / n) * 2 * Math.PI - Math.PI / 2;
        d.x = width / 2 + radius * Math.cos(angle);
        d.y = height / 2 + radius * Math.sin(angle);
      });
      // Without a simulation, link source/target stay as id strings —
      // resolve them to node objects so tick() can read .x/.y.
      var nodeById = Object.create(null);
      graphState.nodes.forEach(function (d) { nodeById[d.id] = d; });
      graphState.links.forEach(function (l) {
        if (typeof l.source === "string") l.source = nodeById[l.source];
        if (typeof l.target === "string") l.target = nodeById[l.target];
      });
    }

    function tick() {
      // Turn each coordinate into text once; every edge of a node reuses it.
      graphState.nodes.forEach(function (d) {
        d._x = String(d.x + shiftX);
        d._y = String(d.y + shiftY);
      });
      linkSel.each(function (d) {
        this.setAttribute("x1", d.source._x);
        this.setAttribute("y1", d.source._y);
        this.setAttribute("x2", d.target._x);
        this.setAttribute("y2", d.target._y);
      });
      nodeSel.each(function (d) { this.setAttribute("transform", "translate(" + d._x + "," + d._y + ")"); });
    }

    // Wire filter UI. Search debounced like the catalog's — each keystroke
    // otherwise costs a full recompute + paint pass over every node and edge.
    // Any filter change cancels an active hover (matching pre-rewrite
    // behavior): paintGraph gives hover precedence, so a stale hoverId would
    // otherwise keep the new filter state invisible until the next mouseout.
    // The repaint lands on the next animation frame (scheduleGraphPaint).
    var graphSearchTimer = null;
    function onGraphFilterChange() {
      // A pending search timer is either superseded by this change (the
      // recompute reads the query live) or would later fire as a no-op that
      // wrongly cancels a hover — kill it.
      clearTimeout(graphSearchTimer);
      graphState.hoverId = null;
      recomputeGraphFilter();
      scheduleGraphPaint();
    }
    selectedTypesFromUI();
    graphState.orphanMode = $graphOrphanFilter.value;
    recomputeGraphFilter();
    paintGraph();
    $graphTypeFilter.addEventListener("change", function () { selectedTypesFromUI(); onGraphFilterChange(); });
    $graphOrphanFilter.addEventListener("change", function () { graphState.orphanMode = $graphOrphanFilter.value; onGraphFilterChange(); });
    $graphSearch.addEventListener("input", function () {
      clearTimeout(graphSearchTimer);
      graphSearchTimer = setTimeout(function () {
        // No-op edits (select-all + retype the same text) must not cancel a
        // hover the user started after typing.
        if ($graphSearch.value.trim().toLowerCase() !== graphState.query) onGraphFilterChange();
      }, SEARCH_DEBOUNCE_MS);
    });
    $graphReset.addEventListener("click", function () {
      svg.transition().duration(150).call(graphState.zoom.transform, d3.zoomIdentity);
      if (graphState.simulation) {
        graphState.simulation.alpha(0.6).restart();
      } else {
        radialLayout();
        tick();
      }
    });

    $graphStats.textContent = graphState.nodes.length + " nodes · " + graphState.links.length + " edges";
  }

  function selectedTypesFromUI() {
    graphState.selectedTypes = Object.create(null);
    var checked = $graphTypeFilter.querySelectorAll("input:checked");
    for (var i = 0; i < checked.length; i++) graphState.selectedTypes[checked[i].value] = true;
  }

  // Filter state (per-node _visible/_matched) is recomputed only when a
  // filter input changes; painting reads it. Hover previously re-derived
  // this on every mouseout — at thousands of nodes that made each hover
  // event a full state pass plus 4–6 selection walks. The query is read
  // live from the input (not from a debounce-committed copy) so no
  // recompute caller can ever see a stale query.
  function recomputeGraphFilter() {
    graphState.query = $graphSearch.value.trim().toLowerCase();
    var query = graphState.query;
    graphState.nodes.forEach(function (n) {
      var typeOk = !!(graphState.selectedTypes[n.type] || (n.derived_kind && graphState.selectedTypes[n.derived_kind]));
      var orphanOk = true;
      if (graphState.orphanMode === "connected") {
        orphanOk = n._neighborCount > 0;
      } else if (graphState.orphanMode === "orphans") {
        orphanOk = n._neighborCount === 0;
      }
      n._matched = !query || n._lc.indexOf(query) !== -1;
      n._visible = typeOk && orphanOk;
    });
  }

  // Single pass over nodes and one over links, setting every class at once
  // (the old code walked each selection once per class). Contract: hover
  // fading wins over filter fading while active; search-match highlights
  // persist through hover; filter changes cancel hover (see the filter
  // wiring in initGraph). Link endpoints are node objects (resolved by
  // forceLink in the simulation branch, by radialLayout otherwise), so
  // visibility and identity read straight off the nodes — no parallel id
  // maps to keep in sync.
  function paintGraph() {
    if (!graphState.nodeSel) return;
    var hoverId = graphState.hoverId;
    var neighbors = hoverId ? (graphState.neighborMap[hoverId] || Object.create(null)) : null;
    var query = graphState.query;

    graphState.nodeSel.each(function (d) {
      var hover = false;
      var faded;
      var highlighted = !!(query && d._matched && d._visible);
      if (hoverId) {
        hover = d.id === hoverId;
        faded = !hover && !neighbors[d.id];
      } else {
        faded = !d._visible || !!(query && !d._matched);
      }
      var cl = this.classList;
      cl.toggle("is-hover", hover);
      cl.toggle("is-faded", faded);
      cl.toggle("is-highlighted", highlighted);
    });

    graphState.linkSel.each(function (d) {
      var faded;
      var highlighted = false;
      if (hoverId) {
        highlighted = d.source.id === hoverId || d.target.id === hoverId;
        faded = !highlighted;
      } else {
        faded = !(d.source._visible && d.target._visible);
      }
      var cl = this.classList;
      cl.toggle("is-faded", faded);
      cl.toggle("is-highlighted", highlighted);
    });
  }

  // Coalesce paints to one per frame. Sweeping the pointer across a dense
  // graph fires many mouseover/mouseout pairs per frame; painting each one
  // synchronously janked at ~3.6ms/event on 5k nodes.
  var graphPaintQueued = false;
  function scheduleGraphPaint() {
    if (graphPaintQueued) return;
    graphPaintQueued = true;
    requestAnimationFrame(function () {
      graphPaintQueued = false;
      paintGraph();
    });
  }

  /* ===========================================================
   * Changes view (comparative report, payload.changes)
   * =========================================================== */

  function formatChangeValue(value) {
    if (value === null || value === undefined || value === "") return "—";
    return String(value);
  }

  function changeFieldHtml(f) {
    var label = '<span class="change-field-name mono">' + escapeHtml(f.field) + "</span> ";
    if (f.added !== undefined || f.removed !== undefined) {
      var parts = [];
      (f.added || []).forEach(function (v) {
        parts.push('<span class="change-list-added">+ ' + escapeHtml(v) + "</span>");
      });
      (f.removed || []).forEach(function (v) {
        parts.push('<span class="change-list-removed">− ' + escapeHtml(v) + "</span>");
      });
      return '<li class="change-field">' + label + parts.join(" ") + "</li>";
    }
    return (
      '<li class="change-field">' + label +
      '<span class="change-old">' + escapeHtml(formatChangeValue(f.old)) + "</span>" +
      '<span class="change-arrow"> → </span>' +
      '<span class="change-new">' + escapeHtml(formatChangeValue(f.new)) + "</span></li>"
    );
  }

  function changeEntryLabel(entry, linkable) {
    var label =
      '<span class="dot dot-' + escapeHtml(entry.type) + '"></span>' +
      '<span class="change-name">' + escapeHtml(entry.name) + "</span> " +
      '<span class="row-id mono">' + escapeHtml(entry.id) + "</span>";
    if (linkable && byId[entry.id]) {
      return (
        '<button type="button" class="ref-link change-link" data-id="' +
        escapeHtml(entry.id) + '" data-type="' + escapeHtml(entry.type) + '">' + label + "</button>"
      );
    }
    return '<span class="change-static">' + label + "</span>";
  }

  function changeRowSearchAttr(entry) {
    return ' data-search="' + escapeHtml((entry.name + " " + entry.id).toLowerCase()) + '"';
  }

  // Per-type breakdown for a summary count, e.g. "(3 metrics, 9 dimensions)".
  // Counts entry.type occurrences preserving first-seen order; empty lists
  // get no parenthetical. Types are a fixed vocabulary, but the assembled
  // text is still routed through escapeHtml for consistency with the rest
  // of this view.
  function changeTypeBreakdown(entries) {
    if (!entries.length) return "";
    var order = [];
    var counts = Object.create(null);
    entries.forEach(function (entry) {
      if (!(entry.type in counts)) {
        counts[entry.type] = 0;
        order.push(entry.type);
      }
      counts[entry.type]++;
    });
    var parts = order.map(function (type) {
      var count = counts[type];
      return count + " " + formatTypeLabel(type).toLowerCase() + (count > 1 ? "s" : "");
    });
    return " (" + escapeHtml(parts.join(", ")) + ")";
  }

  var CHANGES_BATCH_SIZE = 250;
  var CHANGES_RENDER_CAP = ROW_RENDER_CAP;
  var changesState = {
    initialized: false,
    entries: [],
    filtered: [],
    revealed: CHANGES_BATCH_SIZE,
  };

  function renderChangeRow(item) {
    var entry = item.entry;
    if (item.kind === "added") {
      var catalogEntry = byTypeAndId.get(typedKey(entry.type, entry.id));
      var noDesc = catalogEntry && !catalogEntry.description
        ? '<span class="change-no-desc ui">no description</span>'
        : "";
      return (
        '<div class="change-row change-added"' + changeRowSearchAttr(entry) + ">" +
          changeEntryLabel(entry, true) + noDesc + "</div>"
      );
    }
    if (item.kind === "removed") {
      // Removed components no longer exist in the primary snapshot: no link.
      return (
        '<div class="change-row change-removed"' + changeRowSearchAttr(entry) + ">" +
          changeEntryLabel(entry, false) + "</div>"
      );
    }
    var fields = entry.fields || [];
    return (
      '<details class="change-row change-modified"' + changeRowSearchAttr(entry) + "><summary>" +
        changeEntryLabel(entry, true) +
        '<span class="change-field-count ui">' + fields.length + " field" +
          (fields.length === 1 ? "" : "s") + "</span>" +
      "</summary>" +
      '<ul class="change-fields">' + fields.map(changeFieldHtml).join("") + "</ul>" +
      "</details>"
    );
  }

  function renderChangesBatch(preservePagingState) {
    var $changesBody = document.getElementById("changes-body");
    // Paging retains the existing filtered order; filtering starts a fresh batch.
    var openRows = preservePagingState ? Array.from(
      $changesBody.querySelectorAll("details.change-modified")
    ).map(function (row) { return row.open; }) : [];
    var restoreFocus = preservePagingState &&
      document.activeElement === document.getElementById("changes-show-next");
    var available = Math.min(changesState.filtered.length, CHANGES_RENDER_CAP);
    var visible = changesState.filtered.slice(0, Math.min(changesState.revealed, available));
    var parts = [];
    if (!visible.length) {
      var emptyMessage = changesState.entries.length
        ? "No changes match this filter."
        : "No changes between these snapshots.";
      parts.push('<p class="changes-empty">' + emptyMessage + "</p>");
    }
    [
      ["added", "Added"],
      ["removed", "Removed"],
      ["modified", "Modified"],
    ].forEach(function (group) {
      var rows = visible.filter(function (item) { return item.kind === group[0]; });
      if (!rows.length) return;
      var matching = changesState.filtered.filter(function (item) { return item.kind === group[0]; }).length;
      var count = rows.length < matching ? rows.length + " of " + matching : matching;
      parts.push(
        '<h2 class="change-group-title ui">' + group[1] + " (" + count + ")</h2>"
      );
      rows.forEach(function (item) { parts.push(renderChangeRow(item)); });
    });

    var shown = visible.length;
    var total = changesState.filtered.length;
    var status = "Showing " + shown + " of " + total + " matching changes.";
    if (total > CHANGES_RENDER_CAP && shown >= CHANGES_RENDER_CAP) {
      status += " Refine the filter to see changes outside the 1,000-result limit.";
    }
    parts.push('<div id="changes-status" class="changes-status ui" aria-live="polite">');
    parts.push("<span>" + escapeHtml(status) + "</span>");
    if (shown < available) {
      parts.push(
        '<button type="button" id="changes-show-next" class="progressive-button">' +
        "Show next " + Math.min(CHANGES_BATCH_SIZE, available - shown) + "</button>"
      );
    }
    parts.push("</div>");
    $changesBody.innerHTML = parts.join("");
    $changesBody.querySelectorAll("details.change-modified").forEach(function (row, index) {
      row.open = !!openRows[index];
    });
    if (restoreFocus) {
      var nextButton = document.getElementById("changes-show-next");
      var focusTarget = nextButton || document.getElementById("changes-status");
      if (!nextButton) focusTarget.setAttribute("tabindex", "-1");
      focusTarget.focus();
    }
  }

  function filterChanges() {
    var query = document.getElementById("changes-search").value.trim().toLowerCase();
    changesState.filtered = changesState.entries.filter(function (item) {
      return !query || item.search.indexOf(query) !== -1;
    });
    changesState.revealed = CHANGES_BATCH_SIZE;
    renderChangesBatch();
  }

  function initChanges() {
    if (changesState.initialized || !$changesView || !payload.changes) return;
    changesState.initialized = true;
    var ch = payload.changes;
    var baselineLabel = ch.baseline
      ? ch.baseline.taken_at || ch.baseline.source || "baseline"
      : "baseline";
    document.getElementById("changes-summary").innerHTML =
      '<span class="change-count change-count-added">+' + ch.added.length + " added" +
        changeTypeBreakdown(ch.added) + "</span>" +
      '<span class="separator" aria-hidden="true">·</span>' +
      '<span class="change-count change-count-removed">−' + ch.removed.length + " removed" +
        changeTypeBreakdown(ch.removed) + "</span>" +
      '<span class="separator" aria-hidden="true">·</span>' +
      '<span class="change-count change-count-modified">~' + ch.modified.length + " modified" +
        changeTypeBreakdown(ch.modified) + "</span>" +
      '<span class="changes-baseline">against ' + escapeHtml(baselineLabel) + "</span>";

    [
      ["added", ch.added],
      ["removed", ch.removed],
      ["modified", ch.modified],
    ].forEach(function (group) {
      group[1].forEach(function (entry) {
        changesState.entries.push({
          kind: group[0],
          entry: entry,
          search: ((entry.name || "") + " " + (entry.id || "")).toLowerCase(),
        });
      });
    });
    changesState.filtered = changesState.entries.slice();
    renderChangesBatch();

    $changesView.addEventListener("click", function (event) {
      if (event.target.closest("#changes-show-next")) {
        changesState.revealed = Math.min(
          changesState.revealed + CHANGES_BATCH_SIZE,
          CHANGES_RENDER_CAP
        );
        renderChangesBatch(true);
        return;
      }
      var btn = event.target.closest("button.ref-link");
      if (!btn) return;
      // A link inside <summary> must open the detail panel, not toggle the
      // <details> element — preventDefault cancels the toggle.
      event.preventDefault();
      openDetail(btn.getAttribute("data-id"), btn.getAttribute("data-type"));
    });

    var changesSearchDebounceTimer = null;
    document.getElementById("changes-search").addEventListener("input", function (event) {
      clearTimeout(changesSearchDebounceTimer);
      changesSearchDebounceTimer = setTimeout(function () {
        filterChanges();
      }, SEARCH_DEBOUNCE_MS);
    });
  }

  /* ===========================================================
   * Trend view (interval log; charts are server-rendered SVG)
   * =========================================================== */

  var trendController = window.SdrVisualizerTrend.create({
    payload: payload,
    view: $trendView,
    log: document.getElementById("trend-log"),
    escapeHtml: escapeHtml,
    formatDate: formatDate,
  });

  // Deferred URL-state restore: showView/openDetail need the graph section's
  // definitions, so view/detail restore runs after everything is wired. The
  // params were captured at load, before the first updateHash() rewrote
  // location.hash.
  function restoreViewAndDetail(params) {
    if (!params) return;
    var viewParam = params.get("view");
    if (viewParam === "graph") showView("graph");
    if (viewParam === "changes" && $changesView) showView("changes");
    if (viewParam === "trend" && $trendView) showView("trend");
    var detailId = params.get("detail");
    if (detailId && byId[detailId]) openDetail(detailId, params.get("detail_type"));
  }
  restoreViewAndDetail(initialHashParams);
})();
