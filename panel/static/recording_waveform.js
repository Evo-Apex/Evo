/* 录像播放页时间轴与快速剪辑的统一音轨波形渲染器（recordings_watch.html / _recordings_watch_edit*.html）。
   仅负责纯 Canvas 渲染与视口采样，不持有原始 PCM、不发网络请求：
   - 同一套引擎驱动主时间轴（无选段中性波形）、全片综合剪辑轨（多选段高亮）与局部放大微调条（单选段精修）
   - 同轨垂直分层：顶部导引带留给事件图标与未来 top-down 音频模型热区，底部基线向上画离散柱波形，互不遮挡
   - 离散柱 + 间隙（4px 步距 / 2px 柱宽）+ 5 点对称平滑 + 幂次幅度压缩（pow(peak, 0.56) * 0.92）
   - 严格区分语义：已解码静音画 1px 细底线，超出音轨时长或未就绪严格留空（绝不伪造静音）
   - 预留可选的 overlays（帧级音频模型分数热区，支持 top/bottom 锚点）与 candidates（候选区间建议层），不传即零开销跳过 */
(function (root, factory) {
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.EvoRecordingWaveform = api;
})(typeof window !== "undefined" ? window : globalThis, function () {
  "use strict";

  var DEFAULT_CSS_STRIDE = 4;
  var DEFAULT_CSS_BAR_WIDTH = 2;
  var DEFAULT_MIN_BARS = 60;
  var DEFAULT_TOP_ZONE_CSS = 4;
  var SMOOTH_KERNEL = [
    { offset: -2, weight: 0.14 },
    { offset: -1, weight: 0.22 },
    { offset: 0, weight: 0.28 },
    { offset: 1, weight: 0.22 },
    { offset: 2, weight: 0.14 }
  ];

  function decodePeaksBase64(text) {
    if (typeof text !== "string" || !text) return null;
    try {
      if (typeof atob === "function") {
        var bin = atob(text);
        var out = new Uint8Array(bin.length);
        for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
        return out.length ? out : null;
      }
      if (typeof Buffer !== "undefined") {
        var buf = Buffer.from(text, "base64");
        return buf.length ? new Uint8Array(buf.buffer, buf.byteOffset, buf.byteLength) : null;
      }
    } catch (e) {
      return null;
    }
    return null;
  }

  function resolveWaveBarLayout(pixelWidth, dpr, opts) {
    opts = opts || {};
    var cssStride = opts.cssStride || DEFAULT_CSS_STRIDE;
    var cssBarWidth = opts.cssBarWidth || DEFAULT_CSS_BAR_WIDTH;
    var minBars = opts.minBars || DEFAULT_MIN_BARS;
    var safeWidth = Math.max(1, Math.round(pixelWidth || 1));
    var safeDpr = Math.max(1, dpr || 1);
    var stride = Math.max(1, Math.round(cssStride * safeDpr));
    if (stride <= 1 || safeWidth < minBars * stride) {
      return { barCount: safeWidth, barStride: 1, barWidth: 1 };
    }
    var barWidth = Math.max(1, Math.min(stride - 1, Math.round(cssBarWidth * safeDpr)));
    var barCount = Math.max(1, Math.ceil(safeWidth / stride));
    return { barCount: barCount, barStride: stride, barWidth: barWidth };
  }

  function sampleSeriesColumns(values, step, audioDuration, lo, hi, barCount, scale) {
    var count = Math.max(0, Math.floor(barCount || 0));
    var cols = new Array(count);
    for (var k = 0; k < count; k++) cols[k] = null;
    if (!values || !values.length || !(step > 0) || !(hi > lo) || !count) return cols;

    var invScale = (typeof scale === "number" && scale > 0) ? (1 / scale) : 1;
    var maxAudio = values.length * step;
    var limit = (typeof audioDuration === "number" && isFinite(audioDuration) && audioDuration > 0)
      ? Math.min(audioDuration, maxAudio)
      : maxAudio;
    var span = hi - lo;

    for (var x = 0; x < count; x++) {
      var colStart = lo + (x / count) * span;
      var colEnd = lo + ((x + 1) / count) * span;
      if (colEnd <= 0 || colStart >= limit) continue;
      var cStart = Math.max(0, colStart);
      var cEnd = Math.min(limit, colEnd);
      if (!(cEnd > cStart)) continue;

      var low = Math.max(0, Math.floor(cStart / step + 1e-9));
      var high = Math.min(values.length, Math.ceil(cEnd / step - 1e-9));
      if (high <= low) {
        var idx = Math.min(values.length - 1, Math.max(0, Math.floor(((cStart + cEnd) * 0.5) / step)));
        cols[x] = Math.max(0, Math.min(1, values[idx] * invScale));
        continue;
      }
      var peak = 0;
      for (var b = low; b < high; b++) {
        var v = values[b];
        if (v > peak) peak = v;
      }
      cols[x] = Math.max(0, Math.min(1, peak * invScale));
    }
    return cols;
  }

  function sampleViewportColumns(peaks, step, audioDuration, lo, hi, barCount) {
    return sampleSeriesColumns(peaks, step, audioDuration, lo, hi, barCount, 255);
  }

  function sampleOverlayColumns(overlay, lo, hi, barCount) {
    if (!overlay || !overlay.scores || !overlay.scores.length || !(overlay.step > 0)) {
      var empty = new Array(Math.max(0, Math.floor(barCount || 0)));
      for (var i = 0; i < empty.length; i++) empty[i] = null;
      return empty;
    }
    var scale = (typeof overlay.scale === "number" && overlay.scale > 0)
      ? overlay.scale
      : (overlay.scores instanceof Uint8Array ? 255 : 1);
    var raw = sampleSeriesColumns(overlay.scores, overlay.step, overlay.duration, lo, hi, barCount, scale);
    var threshold = (typeof overlay.threshold === "number" && isFinite(overlay.threshold)) ? overlay.threshold : 0.2;
    for (var c = 0; c < raw.length; c++) {
      if (raw[c] !== null && raw[c] < threshold) raw[c] = 0;
    }
    return raw;
  }

  function smoothWavePeaks(columns) {
    if (!Array.isArray(columns) || !columns.length) return [];
    var len = columns.length;
    var out = new Array(len);
    for (var i = 0; i < len; i++) {
      var center = columns[i];
      if (center === null || center === undefined) {
        out[i] = null;
        continue;
      }
      var weighted = 0;
      var weightSum = 0;
      for (var k = 0; k < SMOOTH_KERNEL.length; k++) {
        var idx = i + SMOOTH_KERNEL[k].offset;
        if (idx < 0 || idx >= len) continue;
        var neighbor = columns[idx];
        if (neighbor === null || neighbor === undefined) continue;
        weighted += neighbor * SMOOTH_KERNEL[k].weight;
        weightSum += SMOOTH_KERNEL[k].weight;
      }
      out[i] = weightSum > 0 ? weighted / weightSum : center;
    }
    return out;
  }

  function barHeightPx(peak, usableHeight, minBar) {
    if (peak === null || peak === undefined) return 0;
    var clamped = Math.max(0, Math.min(1, peak));
    var amplitude = Math.pow(clamped, 0.56) * 0.92;
    return Math.max(minBar, Math.round(amplitude * usableHeight));
  }

  function normalizeSegments(segments) {
    if (!Array.isArray(segments) || !segments.length) return [];
    var out = [];
    for (var i = 0; i < segments.length; i++) {
      var s = segments[i];
      if (Array.isArray(s) && s.length >= 2 && isFinite(s[0]) && isFinite(s[1]) && s[1] > s[0]) {
        out.push([s[0], s[1]]);
      }
    }
    return out;
  }

  function timeInSegments(t, segs) {
    for (var i = 0; i < segs.length; i++) {
      if (t >= segs[i][0] && t <= segs[i][1]) return true;
    }
    return false;
  }

  function resolveThemeColors() {
    var root = typeof document !== "undefined" ? document.documentElement : null;
    var isLight = root && root.dataset && root.dataset.theme === "light";
    var style = (root && typeof getComputedStyle === "function") ? getComputedStyle(root) : null;
    var inColor = (style && style.getPropertyValue("--p3-bg").trim()) || (isLight ? "#2266CC" : "#4C9AFF");
    var outColor = (style && style.getPropertyValue("--muted").trim()) || (isLight ? "#5F6670" : "#9AA3B2");
    var overlayColor = (style && style.getPropertyValue("--accent").trim()) || (isLight ? "#D93838" : "#FF5A5A");
    var candColor = (style && style.getPropertyValue("--warn-text").trim()) || (isLight ? "#B7791F" : "#F4D68A");
    return {
      inColor: inColor,
      inAlpha: isLight ? 0.62 : 0.72,
      outColor: outColor,
      outAlpha: isLight ? 0.28 : 0.36,
      neutralColor: outColor,
      neutralAlpha: isLight ? 0.42 : 0.48,
      overlayColor: overlayColor,
      candColor: candColor
    };
  }

  function ensureCanvasSize(canvas) {
    var dpr = Math.max(1, Math.min((typeof window !== "undefined" ? window.devicePixelRatio : 1) || 1, 3));
    var cssW = Math.round(canvas.clientWidth || (canvas.parentElement ? canvas.parentElement.clientWidth : 0));
    var cssH = Math.round(canvas.clientHeight || (canvas.parentElement ? canvas.parentElement.clientHeight : 0));
    if (cssW <= 0 || cssH <= 0) return null;
    var pxW = Math.max(1, Math.round(cssW * dpr));
    var pxH = Math.max(1, Math.round(cssH * dpr));
    if (canvas.width !== pxW) canvas.width = pxW;
    if (canvas.height !== pxH) canvas.height = pxH;
    return { dpr: dpr, width: pxW, height: pxH };
  }

  function clearWaveform(canvas) {
    if (!canvas || !canvas.getContext) return;
    var ctx = canvas.getContext("2d");
    if (ctx) ctx.clearRect(0, 0, canvas.width, canvas.height);
  }

  function paintCandidates(ctx, candidates, lo, hi, width, topPx, heightPx, colors) {
    if (!Array.isArray(candidates) || !candidates.length || !(hi > lo)) return;
    var span = hi - lo;
    for (var i = 0; i < candidates.length; i++) {
      var c = candidates[i];
      if (!c || !(c.end > c.start) || c.end <= lo || c.start >= hi) continue;
      var a = Math.max(lo, c.start);
      var b = Math.min(hi, c.end);
      var x = Math.round(((a - lo) / span) * width);
      var w = Math.max(2, Math.round(((b - a) / span) * width));
      ctx.fillStyle = c.color || colors.candColor;
      ctx.globalAlpha = (typeof c.alpha === "number") ? c.alpha : 0.16;
      ctx.fillRect(x, topPx, Math.min(w, width - x), heightPx);
    }
    ctx.globalAlpha = 1;
  }

  function paintOverlays(ctx, overlays, lo, hi, layout, size, topZonePx, usableHeight, colors) {
    if (!Array.isArray(overlays) || !overlays.length) return;
    var dpr = size.dpr;
    for (var k = 0; k < overlays.length; k++) {
      var ov = overlays[k];
      if (!ov || !ov.scores || !ov.scores.length) continue;
      var cols = sampleOverlayColumns(ov, lo, hi, layout.barCount);
      var anchor = ov.anchor === "bottom" ? "bottom" : "top";
      var topOffset = Math.round(((typeof ov.topOffsetCss === "number") ? ov.topOffsetCss : 0) * dpr);
      var maxH = (typeof ov.maxHeightCss === "number" && ov.maxHeightCss > 0)
        ? Math.round(ov.maxHeightCss * dpr)
        : (anchor === "top" ? Math.max(Math.round(8 * dpr), Math.round(topZonePx * 0.45)) : usableHeight);
      var minH = Math.max(1, Math.round(((typeof ov.minHeightCss === "number") ? ov.minHeightCss : (anchor === "top" ? 3.5 : 1.5)) * dpr));

      ctx.fillStyle = ov.color || colors.overlayColor;
      ctx.globalAlpha = (typeof ov.alpha === "number") ? ov.alpha : (anchor === "top" ? 0.88 : 0.62);
      for (var i = 0; i < cols.length; i++) {
        var score = cols[i];
        if (!score || score <= 0) continue;
        var x = i * layout.barStride;
        var w = Math.min(layout.barWidth, size.width - x);
        if (w <= 0) continue;
        var h = Math.min(maxH, Math.max(minH, Math.round(score * maxH)));
        var y = anchor === "top" ? topOffset : (size.height - h);
        ctx.fillRect(x, y, w, h);
      }
    }
    ctx.globalAlpha = 1;
  }

  function paintTimelineTrack(canvas, opts) {
    if (!canvas || !canvas.getContext || !opts) return false;
    var size = ensureCanvasSize(canvas);
    if (!size) return false;
    var ctx = canvas.getContext("2d");
    if (!ctx) return false;
    ctx.clearRect(0, 0, size.width, size.height);

    var wave = opts.wave;
    var view = opts.view;
    if (!wave || !wave.peaks || !wave.peaks.length || !view || !(view.hi > view.lo)) return false;

    var dpr = size.dpr;
    var topZoneCss = (typeof opts.topZoneCss === "number" && opts.topZoneCss >= 0) ? opts.topZoneCss : DEFAULT_TOP_ZONE_CSS;
    var bottomPadCss = (typeof opts.bottomPadCss === "number" && opts.bottomPadCss >= 0) ? opts.bottomPadCss : 0;
    var topZonePx = Math.round(topZoneCss * dpr);
    var bottomPadPx = Math.round(bottomPadCss * dpr);
    var waveTopPad = topZonePx + Math.round(3 * dpr);
    var usableHeight = Math.max(1, size.height - waveTopPad - bottomPadPx);
    var baselineY = size.height - bottomPadPx;
    var minBar = Math.max(1, Math.round(dpr));
    var layout = resolveWaveBarLayout(size.width, dpr, opts.barLayout);

    var rawCols = sampleViewportColumns(wave.peaks, wave.step, wave.duration, view.lo, view.hi, layout.barCount);
    var cols = layout.barStride > 1 ? smoothWavePeaks(rawCols) : rawCols;
    var colors = resolveThemeColors();

    // 可选：未来模型推荐的候选区间底色（仅在 waveform 带内绘制，不覆盖顶带图标）
    if (opts.candidates && opts.candidates.length) {
      paintCandidates(ctx, opts.candidates, view.lo, view.hi, size.width, topZonePx, Math.max(1, baselineY - topZonePx), colors);
    }

    var segs = normalizeSegments(opts.segments);
    var span = view.hi - view.lo;

    if (!segs.length) {
      ctx.fillStyle = colors.neutralColor;
      ctx.globalAlpha = colors.neutralAlpha;
      for (var n = 0; n < cols.length; n++) {
        var np = cols[n];
        if (np === null || np === undefined) continue;
        var nx = n * layout.barStride;
        var nw = Math.min(layout.barWidth, size.width - nx);
        if (nw <= 0) continue;
        var nh = barHeightPx(np, usableHeight, minBar);
        if (nh > 0) ctx.fillRect(nx, baselineY - nh, nw, nh);
      }
    } else {
      // 分两趟绘制（选段外 / 选段内），避免每根柱子反复切换 fillStyle / globalAlpha
      for (var pass = 0; pass < 2; pass++) {
        var wantIn = pass === 1;
        ctx.fillStyle = wantIn ? colors.inColor : colors.outColor;
        ctx.globalAlpha = wantIn ? colors.inAlpha : colors.outAlpha;
        for (var i = 0; i < cols.length; i++) {
          var peak = cols[i];
          if (peak === null || peak === undefined) continue;
          var tMid = view.lo + ((i + 0.5) / cols.length) * span;
          if (timeInSegments(tMid, segs) !== wantIn) continue;
          var x = i * layout.barStride;
          var w = Math.min(layout.barWidth, size.width - x);
          if (w <= 0) continue;
          var h = barHeightPx(peak, usableHeight, minBar);
          if (h > 0) ctx.fillRect(x, baselineY - h, w, h);
        }
      }
    }
    ctx.globalAlpha = 1;

    // 可选：未来音频识别模型叠加层（如顶部倒挂开枪置信度热区）
    if (opts.overlays && opts.overlays.length) {
      paintOverlays(ctx, opts.overlays, view.lo, view.hi, layout, size, topZonePx, usableHeight, colors);
    }
    return true;
  }

  function paintWaveform(canvas, wave, view, segment) {
    return paintTimelineTrack(canvas, {
      wave: wave,
      view: view,
      segments: segment ? [segment] : [],
      topZoneCss: DEFAULT_TOP_ZONE_CSS
    });
  }

  return {
    decodePeaksBase64: decodePeaksBase64,
    resolveWaveBarLayout: resolveWaveBarLayout,
    sampleViewportColumns: sampleViewportColumns,
    sampleOverlayColumns: sampleOverlayColumns,
    smoothWavePeaks: smoothWavePeaks,
    barHeightPx: barHeightPx,
    clearWaveform: clearWaveform,
    paintTimelineTrack: paintTimelineTrack,
    paintWaveform: paintWaveform
  };
});
