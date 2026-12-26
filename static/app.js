/* Rota Segura — interface behaviour: bilingual form, explanations and panels. */
(function () {
  "use strict";

  var STORAGE_KEY = "rota-segura-lang";
  var BAND_ORDER = ["low", "moderate", "high", "very_high"];
  var GAUGE_MAX = 0.30;
  var FACTOR_MAIN = 6;

  var state = {
    lang: "pt",
    options: null,
    insights: null,
    examples: [],
    defaultExample: null,
    phaseByHour: [],
    threshold: 0.12,
    bands: [],
    version: "0.1.0",
    selectedExample: null,
    lastResult: null,
    lastContext: null,
    loading: false,
    segmentsExpanded: false,
    segmentUf: "all",
    insightsError: false
  };

  var $ = function (selector, root) {
    return (root || document).querySelector(selector);
  };
  var $$ = function (selector, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(selector));
  };

  function escapeHtml(value) {
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function t(key, vars) {
    var dict = (window.ROTA_I18N && window.ROTA_I18N[state.lang]) || {};
    var text = Object.prototype.hasOwnProperty.call(dict, key) ? dict[key] : key;
    if (vars) {
      Object.keys(vars).forEach(function (name) {
        text = text.replace(new RegExp("\\{" + name + "\\}", "g"), String(vars[name]));
      });
    }
    return text;
  }

  function locale() {
    return state.lang === "pt" ? "pt-BR" : "en-US";
  }

  function fmtNum(value, digits) {
    return new Intl.NumberFormat(locale(), {
      minimumFractionDigits: digits === undefined ? 0 : digits,
      maximumFractionDigits: digits === undefined ? 0 : digits
    }).format(value);
  }

  function fmtInt(value) {
    return new Intl.NumberFormat(locale(), { maximumFractionDigits: 0 }).format(value);
  }

  function fmtPct(value, digits) {
    var d = digits === undefined ? 1 : digits;
    return new Intl.NumberFormat(locale(), {
      style: "percent",
      minimumFractionDigits: d,
      maximumFractionDigits: d
    }).format(value);
  }

  function fmtSigned(value, digits) {
    var rounded = Number(value.toFixed(digits));
    var text = fmtNum(Math.abs(rounded), digits);
    if (rounded > 0) return "+" + text;
    if (rounded < 0) return "−" + text;
    return text;
  }

  function fmtHour(hour) {
    var h = String(hour).padStart(2, "0");
    return state.lang === "pt" ? h + "h" : h + ":00";
  }

  function monthName(month) {
    var index = parseInt(month, 10) - 1;
    var names = window.ROTA_MONTHS[state.lang];
    var name = names[index] || String(month);
    return name.charAt(0).toUpperCase() + name.slice(1);
  }

  function localizedValue(field, raw) {
    var value = String(raw);
    if (field === "mes") return monthName(value);
    if (field === "hora") return fmtHour(value);
    if (field === "br") {
      return value === "0" ? t("br.unknown") : "BR-" + value;
    }
    if (field === "uf") return value;
    var map = window.ROTA_VALUES[state.lang][field];
    return (map && map[value]) || value;
  }

  function featureLabel(feature) {
    return t("feature." + feature);
  }

  function bandFor(probability) {
    if (state.bands && state.bands.length) {
      for (var i = 0; i < state.bands.length; i += 1) {
        if (probability < state.bands[i].upper) return state.bands[i].id;
      }
      return state.bands[state.bands.length - 1].id;
    }
    if (probability < 0.06) return "low";
    if (probability < 0.10) return "moderate";
    if (probability < 0.12) return "high";
    return "very_high";
  }

  function announce(message) {
    var region = $("#live-region");
    if (!region) return;
    region.textContent = "";
    window.setTimeout(function () {
      region.textContent = message;
    }, 30);
  }

  function fetchJSON(url, options, timeoutMs) {
    var controller = new AbortController();
    var timer = window.setTimeout(function () { controller.abort(); }, timeoutMs || 30000);
    var opts = Object.assign({ headers: { Accept: "application/json" } }, options || {});
    opts.signal = controller.signal;
    return window.fetch(url, opts).then(function (response) {
      if (!response.ok) {
        return response.json().catch(function () { return null; }).then(function (body) {
          var detail = body && body.detail;
          if (Array.isArray(detail)) {
            detail = detail.map(function (item) { return item.msg || ""; }).join("; ");
          }
          throw new Error(detail || ("HTTP " + response.status));
        });
      }
      return response.json();
    }).finally(function () {
      window.clearTimeout(timer);
    });
  }

  /* ---------------- Static translations ---------------- */

  function applyStaticTranslations() {
    document.documentElement.lang = state.lang === "pt" ? "pt-BR" : "en";
    document.title = t("meta.title");

    $$("[data-i18n]").forEach(function (node) {
      node.textContent = t(node.getAttribute("data-i18n"));
    });
    $$("[data-i18n-aria-label]").forEach(function (node) {
      node.setAttribute("aria-label", t(node.getAttribute("data-i18n-aria-label")));
    });

    $$("#lang-pt, #lang-en").forEach(function (button) {
      button.setAttribute("aria-pressed", button.getAttribute("data-lang") === state.lang ? "true" : "false");
    });
    $$("[data-version]").forEach(function (node) {
      node.textContent = "v" + state.version;
    });
  }

  /* ---------------- Form controls ---------------- */

  function currentFieldValues() {
    var values = {};
    $$("#scenario-form select").forEach(function (select) {
      values[select.name] = select.value;
    });
    return values;
  }

  function fillSelect(select, entries, selected) {
    var wanted = selected !== undefined ? selected : select.value;
    select.innerHTML = "";
    entries.forEach(function (entry) {
      var option = document.createElement("option");
      option.value = entry.value;
      option.textContent = entry.label;
      select.appendChild(option);
    });
    if (wanted !== undefined && entries.some(function (entry) { return entry.value === String(wanted); })) {
      select.value = String(wanted);
    }
  }

  function populateSelects() {
    if (!state.options) return;
    var previous = currentFieldValues();
    var options = state.options;

    var ufEntries = options.uf.map(function (uf) {
      var name = window.ROTA_UF_NAMES[uf];
      return { value: uf, label: name ? uf + " — " + name : uf };
    });
    fillSelect($("#field-uf"), ufEntries, previous.uf);

    var brEntries = options.br.map(function (br) {
      return { value: br, label: br === "0" ? t("br.unknown") : "BR-" + br };
    });
    fillSelect($("#field-br"), brEntries, previous.br);

    var monthEntries = options.mes.map(function (mes) {
      return { value: mes, label: monthName(mes) };
    });
    fillSelect($("#field-mes"), monthEntries, previous.mes);

    var weekdayEntries = options.dia_semana.map(function (day) {
      var label = localizedValue("dia_semana", day);
      return { value: day, label: label.charAt(0).toUpperCase() + label.slice(1) };
    });
    fillSelect($("#field-dia_semana"), weekdayEntries, previous.dia_semana);

    var hourEntries = options.hora.map(function (hora) {
      return { value: hora, label: fmtHour(hora) };
    });
    fillSelect($("#field-hora"), hourEntries, previous.hora);

    ["fase_dia", "condicao_metereologica", "tipo_pista", "tracado", "uso_solo", "sentido_via"].forEach(function (field) {
      var select = $("#field-" + field);
      var entries = options[field].map(function (value) {
        return { value: value, label: localizedValue(field, value) };
      });
      fillSelect(select, entries, previous[field]);
    });

    var filter = $("#segment-uf");
    var filterEntries = [{ value: "all", label: t("priorities.filter_all") }];
    var seen = {};
    ((state.insights && state.insights.segments && state.insights.segments.rows) || []).forEach(function (row) {
      if (!seen[row.uf]) {
        seen[row.uf] = true;
        filterEntries.push({ value: row.uf, label: row.uf });
      }
    });
    filterEntries = filterEntries.slice(0, 1).concat(
      filterEntries.slice(1).sort(function (a, b) { return a.value.localeCompare(b.value); })
    );
    fillSelect(filter, filterEntries, state.segmentUf);
    state.segmentUf = filter.value || "all";
  }

  function syncPhaseFromHour() {
    if (!state.phaseByHour.length) return;
    var hour = parseInt($("#field-hora").value, 10);
    var phase = state.phaseByHour[hour];
    if (phase && state.options && state.options.fase_dia.indexOf(phase) !== -1) {
      $("#field-fase_dia").value = phase;
    }
  }

  function setSelectedExample(id) {
    state.selectedExample = id;
    $$(".example-chip").forEach(function (chip) {
      chip.setAttribute("aria-pressed", chip.getAttribute("data-example") === id ? "true" : "false");
    });
  }

  function renderExamples() {
    var container = $("#examples");
    container.innerHTML = "";
    state.examples.forEach(function (example) {
      var values = example.values;
      var button = document.createElement("button");
      button.type = "button";
      button.className = "example-chip";
      button.setAttribute("data-example", example.id);
      button.setAttribute("aria-pressed", state.selectedExample === example.id ? "true" : "false");
      var title = t("example." + example.id + ".title");
      var summary = values.uf + " · " + localizedValue("br", values.br) + " · " +
        localizedValue("fase_dia", values.fase_dia) + " · " + localizedValue("tipo_pista", values.tipo_pista);
      button.innerHTML = "<strong>" + escapeHtml(title) + "</strong><span>" + escapeHtml(summary) + "</span>";
      button.addEventListener("click", function () {
        applyExample(example.id, true);
      });
      container.appendChild(button);
    });
  }

  function applyExample(id, calculate) {
    var example = state.examples.filter(function (item) { return item.id === id; })[0];
    if (!example) return;
    Object.keys(example.values).forEach(function (name) {
      var select = $("#field-" + name);
      if (select) select.value = String(example.values[name]);
    });
    setSelectedExample(id);
    clearFormMessages();
    if (calculate) submitScenario();
  }

  function applyContextToForm(context) {
    Object.keys(context).forEach(function (name) {
      var select = $("#field-" + name);
      if (select) select.value = String(context[name]);
    });
    setSelectedExample(null);
  }

  function clearFormMessages() {
    var error = $("#form-error");
    error.hidden = true;
    error.textContent = "";
    var status = $("#form-status");
    status.textContent = "";
  }

  function showFormError(message) {
    var error = $("#form-error");
    error.textContent = message;
    error.hidden = false;
  }

  function setLoading(isLoading) {
    state.loading = isLoading;
    var button = $("#calculate-btn");
    button.disabled = isLoading || !state.options;
    button.classList.toggle("is-loading", isLoading);
    $("#calculate-label").textContent = isLoading ? t("form.submitting") : t("form.submit");
    $("#form-status").textContent = isLoading ? t("form.submitting") : "";
    var content = $("#result-content");
    content.classList.toggle("is-loading", isLoading);
    content.setAttribute("aria-busy", isLoading ? "true" : "false");
  }

  /* ---------------- Result rendering ---------------- */

  function placeholderMarkup(title, text, icon) {
    return '<div class="result-placeholder">' +
      '<span class="placeholder-icon" aria-hidden="true">' + icon + "</span>" +
      '<p class="placeholder-title">' + escapeHtml(title) + "</p>" +
      "<p class=\"muted\">" + escapeHtml(text) + "</p>" +
      "</div>";
  }

  var ICON_GAUGE = '<svg viewBox="0 0 24 24" width="26" height="26" focusable="false"><path d="M4 18a8 8 0 1 1 16 0M12 14l4-4" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  var ICON_ALERT = '<svg viewBox="0 0 24 24" width="26" height="26" focusable="false"><path d="M12 4 3 20h18L12 4Zm0 6v5m0 3v.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';

  function renderResultPlaceholder() {
    var content = $("#result-content");
    content.innerHTML = placeholderMarkup(t("result.placeholder_title"), t("result.placeholder_text"), ICON_GAUGE);
    content.classList.remove("is-loading");
    content.setAttribute("aria-busy", "false");
  }

  function renderResultLoading() {
    var content = $("#result-content");
    content.innerHTML = placeholderMarkup(t("result.loading_title"), t("result.loading_text"), ICON_GAUGE);
    content.classList.add("is-loading");
  }

  function factorItemMarkup(factor, maxAbs) {
    var up = factor.contribution >= 0;
    var width = maxAbs > 0 ? Math.max(2, (Math.abs(factor.contribution) / maxAbs) * 50) : 2;
    var weight = fmtSigned(factor.contribution, 2);
    return '<li class="factor-item">' +
      '<div class="factor-head">' +
        '<span class="factor-name">' + escapeHtml(featureLabel(factor.feature)) +
          ' <span class="factor-value">· ' + escapeHtml(localizedValue(factor.feature, factor.value)) + "</span></span>" +
        '<span class="factor-weight ' + (up ? "weight-up" : "weight-down") + '" title="' +
          escapeHtml(t(up ? "result.factor_up" : "result.factor_down")) + '">' + weight + "</span>" +
      "</div>" +
      '<div class="factor-bar-track" aria-hidden="true"><span class="factor-bar ' + (up ? "up" : "down") +
        '" style="width:' + width.toFixed(1) + '%"></span></div>' +
      "</li>";
  }

  function renderResult(result, context) {
    var content = $("#result-content");
    var probability = result.probability;
    var band = result.risk_band || bandFor(probability);
    var priority = Boolean(result.priority);
    var threshold = result.threshold;
    var bandLabel = t("band." + band);
    var factors = (result.factors || []).slice();
    var maxAbs = factors.reduce(function (max, item) {
      return Math.max(max, Math.abs(item.contribution));
    }, 0);
    var mainFactors = factors.slice(0, FACTOR_MAIN);
    var extraFactors = factors.slice(FACTOR_MAIN);
    var ratio = result.vs_base_rate || 0;
    var fillPct = Math.max(0, Math.min(100, (probability / GAUGE_MAX) * 100));
    var thresholdPct = Math.max(0, Math.min(100, (threshold / GAUGE_MAX) * 100));
    var gaugeAria = t("result.gauge_aria", {
      p: fmtPct(probability, 1),
      t: fmtPct(threshold, 0)
    });

    var html = "";
    html += '<div class="result-top">';
    html += '<div>';
    html += '<p class="result-prob-label">' + escapeHtml(t("result.prob_label")) + "</p>";
    html += '<p class="result-prob">' + escapeHtml(fmtPct(probability, 1)) + "</p>";
    html += "</div>";
    html += '<span class="band-badge band-' + escapeHtml(band) + '">' + escapeHtml(bandLabel) + "</span>";
    html += "</div>";

    html += '<p class="result-priority ' + (priority ? "is-priority" : "") + '">' +
      '<span class="priority-dot" aria-hidden="true"></span><span>' +
      escapeHtml(t(priority ? "result.priority_yes" : "result.priority_no", { threshold: fmtPct(threshold, 0) })) +
      "</span></p>";

    html += '<div class="result-gauge" role="img" aria-label="' + escapeHtml(gaugeAria) + '">';
    html += '<div class="gauge-track">';
    html += '<div class="gauge-fill" style="width:' + fillPct.toFixed(1) + '%;background:var(--risk-' +
      escapeHtml(String(band).replace("_", "-")) + ')"></div>';
    html += '<span class="gauge-threshold" style="left:' + thresholdPct.toFixed(1) + '%" aria-hidden="true"></span>';
    html += "</div>";
    html += '<div class="gauge-labels" aria-hidden="true">';
    html += "<span>0%</span>";
    html += '<span class="gauge-threshold-label" style="left:' + thresholdPct.toFixed(1) + '%">' +
      escapeHtml(t("result.gauge_threshold", { t: fmtPct(threshold, 0) })) + "</span>";
    html += "<span>" + escapeHtml(t("result.gauge_max")) + "</span>";
    html += "</div></div>";

    html += '<div class="result-compare">';
    html += '<div class="compare-item"><span class="compare-label">' + escapeHtml(t("result.base_label")) + "</span>" +
      '<span class="compare-value">' + escapeHtml(fmtPct(result.base_rate, 1)) + "</span></div>";
    html += '<div class="compare-item"><span class="compare-label">' + escapeHtml(t("result.ratio_label")) + "</span>" +
      '<span class="compare-value">' + escapeHtml(fmtNum(ratio, 1)) + "×</span></div>";
    html += "</div>";

    if (factors.length) {
      html += '<div class="result-factors">';
      html += '<h4 class="factors-title">' + escapeHtml(t("result.factors_title")) + "</h4>";
      html += '<p class="factors-note">' + escapeHtml(t("result.factors_note")) + "</p>";
      html += '<ul class="factor-list">';
      html += mainFactors.map(function (factor) { return factorItemMarkup(factor, maxAbs); }).join("");
      html += "</ul>";
      if (extraFactors.length) {
        html += '<details class="factors-more"><summary>' +
          escapeHtml(t("result.factors_more", { n: extraFactors.length })) + "</summary>" +
          '<ul class="factor-list">' +
          extraFactors.map(function (factor) { return factorItemMarkup(factor, maxAbs); }).join("") +
          "</ul></details>";
      }
      html += "</div>";
    }

    html += '<p class="result-disclaimer">' + escapeHtml(t("result.disclaimer")) + "</p>";
    content.innerHTML = html;
    content.classList.remove("is-loading");
    content.setAttribute("aria-busy", "false");
  }

  function renderResultError() {
    var content = $("#result-content");
    var retry = state.lastContext ? '<div class="result-actions"><button type="button" class="btn btn-ghost btn-small" id="retry-btn">' +
      escapeHtml(t("result.retry")) + "</button></div>" : "";
    content.innerHTML = '<div class="result-placeholder">' +
      '<span class="placeholder-icon placeholder-icon-error" aria-hidden="true">' + ICON_ALERT + "</span>" +
      '<p class="placeholder-title">' + escapeHtml(t("result.error_title")) + "</p>" +
      '<p class="muted">' + escapeHtml(t("result.error_text")) + "</p>" + retry + "</div>";
    content.classList.remove("is-loading");
    content.setAttribute("aria-busy", "false");
    var button = $("#retry-btn");
    if (button) {
      button.addEventListener("click", function () {
        if (state.lastContext) sendExplanation(state.lastContext);
      });
    }
  }

  function collectContext() {
    var selects = $$("#scenario-form select");
    var missing = selects.filter(function (select) { return !select.value; });
    if (missing.length) return null;
    var values = currentFieldValues();
    return {
      uf: values.uf,
      br: values.br,
      mes: parseInt(values.mes, 10),
      dia_semana: values.dia_semana,
      hora: parseInt(values.hora, 10),
      fase_dia: values.fase_dia,
      condicao_metereologica: values.condicao_metereologica,
      tipo_pista: values.tipo_pista,
      tracado: values.tracado,
      uso_solo: values.uso_solo,
      sentido_via: values.sentido_via
    };
  }

  function sendExplanation(context) {
    if (state.loading) return;
    state.lastContext = context;
    clearFormMessages();
    setLoading(true);
    renderResultLoading();

    fetchJSON("/explain", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(context)
    }, 30000).then(function (result) {
      state.lastResult = result;
      state.loading = false;
      setLoading(false);
      renderResult(result, context);
      announce(fmtPct(result.probability, 1) + " · " + t("band." + result.risk_band) + ". " +
        t(result.priority ? "result.priority_yes" : "result.priority_no", { threshold: fmtPct(result.threshold, 0) }));
    }).catch(function () {
      state.loading = false;
      state.lastResult = null;
      setLoading(false);
      showFormError(t("form.error"));
      renderResultError();
      announce(t("form.error"));
    });
  }

  function submitScenario() {
    if (!state.options) {
      showFormError(t("init.options_error"));
      return;
    }
    var context = collectContext();
    if (!context) {
      showFormError(t("form.invalid"));
      announce(t("form.invalid"));
      return;
    }
    sendExplanation(context);
  }

  /* ---------------- Insights panels ---------------- */

  function barRowMarkup(name, valueText, nText) {
    return '<div class="chart-row">' +
      '<div class="chart-row-head"><span class="chart-name">' + escapeHtml(name) + "</span>" +
      '<span><span class="chart-num">' + escapeHtml(valueText) + "</span>" +
      (nText ? ' <span class="chart-n">' + escapeHtml(nText) + "</span>" : "") + "</span></div>" +
      '<div class="chart-track" aria-hidden="true"><div class="chart-fill" style="width:WIDTH%"></div></div>' +
      "</div>";
  }

  function renderHistoryChart(dimension) {
    var container = $("#chart-" + dimension);
    var groups = state.insights.history.groups[dimension] || [];
    var rows = groups.slice().sort(function (a, b) { return b.rate - a.rate; });
    var max = rows.reduce(function (acc, row) { return Math.max(acc, row.rate); }, 0.0001);
    var title = t("chart." + dimension + ".title");
    var ariaParts = [];
    container.innerHTML = rows.map(function (row) {
      var label = localizedValue(dimension, row.value);
      var rateText = fmtPct(row.rate, 1);
      var nText = t("chart.n_obs", { n: fmtInt(row.n) });
      ariaParts.push(label + " " + rateText + " (" + nText + ")");
      var width = Math.max(2, (row.rate / max) * 100);
      return barRowMarkup(label, rateText, "· " + fmtInt(row.n)).replace("WIDTH", width.toFixed(1));
    }).join("");
    container.setAttribute("aria-label", t("chart.aria", { title: title, values: ariaParts.join("; ") }));
  }

  function renderCharts() {
    ["tipo_pista", "fase_dia", "uso_solo", "condicao_metereologica"].forEach(renderHistoryChart);
  }

  function renderTestMetrics() {
    var m = state.insights.test_metrics;
    $("#metric-roc").textContent = fmtNum(m.roc_auc, 3);
    $("#metric-pr").textContent = fmtNum(m.pr_auc, 3);
    $("#metric-recall").textContent = fmtPct(m.top15.recall, 1);
    $("#metric-brier").textContent = fmtNum(m.brier, 3);
    $("#metric-footnote").textContent = t("metric.footnote", {
      rows: fmtInt(m.rows),
      fatal: fmtInt(m.fatal),
      rate: fmtPct(m.base_rate, 2),
      brier_base: fmtNum(m.brier_base, 3)
    });
  }

  function renderHero() {
    var rows = state.insights.rows;
    var history = state.insights.history;
    var total = rows.train_2023 + rows.validation_2024 + rows.test_2025;
    $("#hero-stat-rows").textContent = fmtInt(total);
    $("#hero-stat-recall").textContent = fmtPct(state.insights.test_metrics.top15.recall, 1);
    $("#hero-stat-threshold").textContent = fmtPct(state.insights.threshold, 0);
  }

  function renderImportance() {
    var container = $("#importance-list");
    var items = (state.insights.global_importance || []).slice();
    var max = items.reduce(function (acc, item) { return Math.max(acc, item.importance); }, 0.0001);
    container.innerHTML = items.map(function (item) {
      var label = featureLabel(item.feature);
      var valueText = fmtPct(item.importance, 1);
      return barRowMarkup(label, valueText, "").replace("WIDTH", Math.max(2, (item.importance / max) * 100).toFixed(1));
    }).join("");
    container.setAttribute("aria-label", t("model.importance.title") + ": " + items.map(function (item) {
      return featureLabel(item.feature) + " " + fmtPct(item.importance, 1);
    }).join("; "));
  }

  function renderModelInfo() {
    var params = state.insights.model_params || {};
    var threshold = state.insights.threshold;
    $("#model-tree-count").textContent = fmtInt(params.n_estimators || 0);
    $("#model-depth").textContent = fmtInt(params.max_depth || 0);
    $("#model-lr").textContent = fmtNum(params.learning_rate || 0, 2);
    $("#model-threshold").textContent = fmtPct(threshold, 0);

    var features = state.insights.features || [];
    $("#features-list").innerHTML = features.map(function (feature) {
      return "<li>" + escapeHtml(featureLabel(feature)) + "</li>";
    }).join("");

    var excluded = state.insights.excluded_post_outcome || [];
    var labels = window.ROTA_EXCLUDED[state.lang] || {};
    $("#excluded-list").innerHTML = excluded.map(function (name) {
      return "<li>" + escapeHtml(labels[name] || name) + "</li>";
    }).join("");

    var rows = state.insights.rows;
    var rates = state.insights.fatal_rates;
    var stages = [
      { key: "train", years: "2023", rows: rows.train_2023, rate: rates.train_2023 },
      { key: "validation", years: "2024", rows: rows.validation_2024, rate: rates.validation_2024 },
      { key: "final", years: "2023 + 2024", rows: rows.final_train_2023_2024, rate: rates.final_train_2023_2024 },
      { key: "test", years: "2025", rows: rows.test_2025, rate: rates.test_2025 }
    ];
    $("#validation-body").innerHTML = stages.map(function (stage) {
      return "<tr><td>" + escapeHtml(t("stage." + stage.key)) + "</td><td>" + escapeHtml(stage.years) +
        '</td><td class="num">' + escapeHtml(fmtInt(stage.rows)) + '</td><td class="num">' +
        escapeHtml(fmtPct(stage.rate, 2)) + "</td></tr>";
    }).join("");
  }

  function segmentRows() {
    var all = (state.insights.segments && state.insights.segments.rows) || [];
    if (state.segmentUf === "all") return all;
    return all.filter(function (row) { return row.uf === state.segmentUf; });
  }

  function segmentRowMarkup(row) {
    var band = bandFor(row.pred_risk);
    var ci = state.lang === "pt"
      ? "IC 95%: " + fmtPct(row.ci_low, 1) + "–" + fmtPct(row.ci_high, 1)
      : "95% CI: " + fmtPct(row.ci_low, 1) + "–" + fmtPct(row.ci_high, 1);
    return "<tr>" +
      '<td><span class="rank-badge' + (row.rank <= 3 ? " top-3" : "") + '">' + row.rank + "</span></td>" +
      '<td class="segment-state"><strong>' + escapeHtml(row.uf) + "</strong></td>" +
      '<td class="segment-highway">BR-' + escapeHtml(row.br) + "</td>" +
      '<td class="num">' + escapeHtml(fmtInt(row.n)) + "</td>" +
      '<td class="num">' + escapeHtml(fmtInt(row.fatal)) + "</td>" +
      '<td class="num">' + escapeHtml(fmtPct(row.observed_rate, 1)) +
        '<span class="ci-small">' + escapeHtml(ci) + "</span></td>" +
      '<td class="num"><span class="risk-value" title="' + escapeHtml(t("band." + band)) + '">' +
        '<span class="risk-dot band-' + escapeHtml(band) + '" aria-hidden="true"></span>' +
        escapeHtml(fmtPct(row.pred_risk, 1)) + "</span></td>" +
      '<td><button type="button" class="btn btn-ghost btn-small segment-use" data-uf="' + escapeHtml(row.uf) +
        '" data-br="' + escapeHtml(row.br) + '" aria-label="' +
        escapeHtml(t("priorities.use_aria", { uf: row.uf, br: row.br })) + '">' +
        escapeHtml(t("priorities.use")) + "</button></td>" +
      "</tr>";
  }

  function renderSegments() {
    if (!state.insights) return;
    var rows = segmentRows();
    var shown = state.segmentsExpanded ? rows : rows.slice(0, 10);
    var body = $("#segments-body");
    if (!shown.length) {
      body.innerHTML = '<tr><td colspan="8" class="muted">' + escapeHtml(t("priorities.empty")) + "</td></tr>";
    } else {
      body.innerHTML = shown.map(segmentRowMarkup).join("");
    }
    $("#segments-count").textContent = t("priorities.count", {
      shown: fmtInt(shown.length),
      total: fmtInt(rows.length)
    });
    var toggle = $("#segments-toggle");
    if (rows.length > 10) {
      toggle.hidden = false;
      toggle.textContent = state.segmentsExpanded
        ? t("priorities.show_less")
        : t("priorities.show_all", { n: fmtInt(rows.length) });
    } else {
      toggle.hidden = true;
      toggle.textContent = "";
    }
  }

  function useSegment(uf, br) {
    if (!state.options) return;
    var ufSelect = $("#field-uf");
    var brSelect = $("#field-br");
    if (ufSelect && $$("option", ufSelect).some(function (opt) { return opt.value === uf; })) {
      ufSelect.value = uf;
    }
    if (brSelect && $$("option", brSelect).some(function (opt) { return opt.value === br; })) {
      brSelect.value = br;
    }
    setSelectedExample(null);
    clearFormMessages();
    state.lastResult = null;
    renderResultPlaceholder();
    $("#form-status").textContent = t("priorities.filled", { uf: uf, br: br });
    $("#analisar").scrollIntoView({ behavior: "smooth", block: "start" });
    window.setTimeout(function () {
      if (ufSelect) ufSelect.focus({ preventScroll: true });
    }, 350);
    announce(t("priorities.filled", { uf: uf, br: br }));
  }

  function renderInsights() {
    if (!state.insights) return;
    renderHero();
    renderCharts();
    renderTestMetrics();
    renderModelInfo();
    renderImportance();
    renderSegments();
  }

  function renderLoadingPanels() {
    ["tipo_pista", "fase_dia", "uso_solo", "condicao_metereologica"].forEach(function (dimension) {
      var node = $("#chart-" + dimension);
      if (node) node.innerHTML = '<p class="muted small">' + escapeHtml(t("common.loading")) + "</p>";
    });
    var importance = $("#importance-list");
    if (importance) importance.innerHTML = '<p class="muted small">' + escapeHtml(t("common.loading")) + "</p>";
    var count = $("#segments-count");
    if (count) count.textContent = t("priorities.loading");
    var metricIds = ["#metric-roc", "#metric-pr", "#metric-recall", "#metric-brier"];
    metricIds.forEach(function (id) { $(id).textContent = "—"; });
  }

  function renderPanelsError() {
    ["tipo_pista", "fase_dia", "uso_solo", "condicao_metereologica"].forEach(function (dimension) {
      var node = $("#chart-" + dimension);
      if (node) node.innerHTML = '<p class="muted small">' + escapeHtml(t("common.load_error")) + "</p>";
    });
    var count = $("#segments-count");
    if (count) count.textContent = t("common.load_error");
    var body = $("#segments-body");
    if (body) body.innerHTML = '<tr><td colspan="8" class="muted">' + escapeHtml(t("common.load_error")) + "</td></tr>";
  }

  function renderAll() {
    applyStaticTranslations();
    if (state.options) {
      populateSelects();
      renderExamples();
    }
    if (state.insights) {
      renderInsights();
    } else if (state.insightsError) {
      renderPanelsError();
    } else {
      renderLoadingPanels();
    }
    if (state.lastResult) {
      renderResult(state.lastResult);
    } else {
      renderResultPlaceholder();
    }
    if (state.lastContext) {
      applyContextToForm(state.lastContext);
    }
    setLoading(state.loading);
  }

  /* ---------------- Events ---------------- */

  function bindEvents() {
    $$("#lang-pt, #lang-en").forEach(function (button) {
      button.addEventListener("click", function () {
        var lang = button.getAttribute("data-lang");
        if (lang === state.lang) return;
        var formValues = state.options ? currentFieldValues() : null;
        var lastContext = state.lastContext;
        var lastResult = state.lastResult;
        var selected = state.selectedExample;
        state.lang = lang;
        try {
          window.localStorage.setItem(STORAGE_KEY, state.lang);
        } catch (error) { /* ignore */ }
        applyStaticTranslations();
        if (state.options) {
          populateSelects();
          renderExamples();
          if (formValues) {
            Object.keys(formValues).forEach(function (name) {
              var select = $("#field-" + name);
              if (select) select.value = formValues[name];
            });
          }
          if (lastContext) applyContextToForm(lastContext);
          setSelectedExample(selected);
          if (lastResult) {
            state.lastResult = lastResult;
            renderResult(lastResult, lastContext);
          } else {
            renderResultPlaceholder();
          }
        }
        if (state.insights) renderInsights();
        if (state.insightsError) renderPanelsError();
        setLoading(state.loading);
      });
    });

    $("#scenario-form").addEventListener("submit", function (event) {
      event.preventDefault();
      submitScenario();
    });

    $("#scenario-form").addEventListener("change", function (event) {
      var target = event.target;
      if (!target || target.tagName !== "SELECT") return;
      if (state.selectedExample !== null) setSelectedExample(null);
      clearFormMessages();
      if (target.name === "hora") syncPhaseFromHour();
      if (!state.loading) {
        state.lastResult = null;
        renderResultPlaceholder();
      }
    });

    $("#segments-toggle").addEventListener("click", function () {
      state.segmentsExpanded = !state.segmentsExpanded;
      renderSegments();
    });

    $("#segment-uf").addEventListener("change", function (event) {
      state.segmentUf = event.target.value || "all";
      state.segmentsExpanded = false;
      renderSegments();
    });

    $("#segments-body").addEventListener("click", function (event) {
      var button = event.target.closest ? event.target.closest(".segment-use") : null;
      if (!button) return;
      useSegment(button.getAttribute("data-uf"), button.getAttribute("data-br"));
    });
  }

  /* ---------------- Initialisation ---------------- */

  function storedLanguage() {
    try {
      var saved = window.localStorage.getItem(STORAGE_KEY);
      if (saved === "pt" || saved === "en") return saved;
    } catch (error) { /* ignore */ }
    return "pt";
  }

  function init() {
    state.lang = storedLanguage();
    bindEvents();
    applyStaticTranslations();
    renderLoadingPanels();
    renderResultPlaceholder();
    setLoading(true);

    Promise.allSettled([
      fetchJSON("/ui/options", null, 30000),
      fetchJSON("/ui/insights", null, 30000)
    ]).then(function (results) {
      var optionsResult = results[0];
      var insightsResult = results[1];

      if (optionsResult.status === "rejected") {
        state.loading = false;
        setLoading(false);
        showFormError(t("init.options_error"));
        renderResultError();
        return;
      }

      var options = optionsResult.value;
      state.options = options.options;
      state.phaseByHour = options.phase_by_hour || [];
      state.examples = options.examples || [];
      state.defaultExample = options.default_example || (state.examples[0] && state.examples[0].id);
      state.threshold = options.threshold;
      state.bands = options.bands || [];
      state.version = options.version || state.version;

      if (insightsResult.status === "fulfilled") {
        state.insights = insightsResult.value;
        if (state.insights.version) state.version = state.insights.version;
        state.insightsError = false;
      } else {
        state.insightsError = true;
      }

      state.loading = false;
      state.selectedExample = null;
      populateSelects();
      renderExamples();
      renderHeroIfAvailable();
      if (state.defaultExample) {
        applyExample(state.defaultExample, false);
      }
      renderAll();
      $("#calculate-btn").disabled = false;
    });
  }

  function renderHeroIfAvailable() {
    if (state.insights) {
      renderHero();
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
