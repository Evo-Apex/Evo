// 换算识别框的截图坐标，约束拖动范围并记录撤销历史。

function clamp(value, min, max) {
  return Math.max(min, Math.min(max, value));
}

function clampSpan(first, last, limit, minSize) {
  const minimum = Math.min(limit, Math.max(1, Math.ceil(minSize)));
  const start = clamp(Math.round(Math.min(first, last)), 0, limit - minimum);
  const end = clamp(Math.round(Math.max(first, last)), start + minimum, limit);
  return [start, end - start];
}

export function clampRect([x, y, w, h], imgW, imgH, minSize = 4) {
  const [left, width] = clampSpan(x, x + w, imgW, minSize);
  const [top, height] = clampSpan(y, y + h, imgH, minSize);
  return [left, top, width, height];
}

export function clientToImagePoint(clientX, clientY, svgRect, imgW, imgH) {
  return [
    (clientX - svgRect.left) * imgW / svgRect.width,
    (clientY - svgRect.top) * imgH / svgRect.height,
  ];
}

function resizeSpan(start, length, delta, fromStart, limit, minSize) {
  const anchor = fromStart ? start + length : start;
  const moving = Math.round((fromStart ? start : start + length) + delta);
  const minimum = Math.min(limit, Math.max(1, Math.ceil(minSize)));
  const before = moving < anchor || (moving === anchor && fromStart);
  // 跨过对边时翻转。紧贴边界的一侧放不下时，仍从对边向有空间的一侧画。
  if (anchor >= minimum && (before || limit - anchor < minimum)) {
    const edge = clamp(moving, 0, anchor - minimum);
    return [edge, anchor - edge];
  }
  if (limit - anchor >= minimum) {
    return [anchor, clamp(moving, anchor + minimum, limit) - anchor];
  }
  return clampSpan(anchor, moving, limit, minimum);
}

export function applyHandleResize(startRect, handle, dx, dy, imgW, imgH, minSize = 4) {
  const [x, y, w, h] = clampRect(startRect, imgW, imgH, minSize);
  const [left, width] = /[we]/.test(handle)
    ? resizeSpan(x, w, dx, handle.includes("w"), imgW, minSize) : [x, w];
  const [top, height] = /[ns]/.test(handle)
    ? resizeSpan(y, h, dy, handle.includes("n"), imgH, minSize) : [y, h];
  return [left, top, width, height];
}

export function applyMove(startRect, dx, dy, imgW, imgH) {
  const [x, y, w, h] = clampRect(startRect, imgW, imgH, 1);
  return [clamp(Math.round(x + dx), 0, imgW - w), clamp(Math.round(y + dy), 0, imgH - h), w, h];
}

export function rectToNormalized([x, y, w, h], imgW, imgH) {
  return [x / imgW, y / imgH, w / imgW, h / imgH];
}

export function normalizedToRect([x, y, w, h], imgW, imgH) {
  return clampRect([x * imgW, y * imgH, w * imgW, h * imgH], imgW, imgH, 1);
}

export function editCalibrationBox(box, rect, name = box.name) {
  if (name === box.name && box.rect.every((edge, index) => edge === rect[index])) return box;
  const saved = name === box.name && box.saved ? {
    ...box.saved, base_roi: null, confidence: null, verified: false,
    anchor_offset: box.saved.anchor_offset?.map((offset, index) => offset + rect[index] - box.rect[index]) ?? null,
  } : null;
  return { ...box, name, rect, saved, source: "manual", confirmed: true, unlocked: false, uncertain: false };
}

export function calibrationConfirmation(box, confirmed) {
  return { ...box, confirmed, unlocked: !confirmed };
}

export function confirmationParams(fields, isStandard) {
  const standard = fields.filter(({ name }) => isStandard(name));
  return {
    confirmed_fields: JSON.stringify(Object.fromEntries(standard.filter(({ confirmed }) => confirmed)
      .map(({ name, rect }) => [name, rect]))),
    unconfirmed_fields: JSON.stringify(standard.filter(({ unlocked }) => unlocked).map(({ name }) => name)),
  };
}

export function mergeCalibratedFields(fields, generated, isStandard) {
  const custom = new Map(generated.filter(({ name }) => !isStandard(name)).map((box) => [box.name, box]));
  const unlocked = new Set(fields.filter((box) => box.unlocked).map(({ name }) => name));
  for (const box of fields) {
    if (!isStandard(box.name)) custom.set(box.name, box);
  }
  const standard = generated.filter(({ name }) => isStandard(name))
    .map((box) => unlocked.has(box.name) && !box.confirmed ? { ...box, unlocked: true } : box);
  return [...standard, ...custom.values()];
}

export function replaceRecalibratedField(fields, result) {
  if (!result.pixel_roi) return fields;
  return fields.map((box) => box.name === result.field_name ? {
    ...box, rect: result.pixel_roi, source: result.verified ? "auto" : "assisted", uncertain: !result.verified,
    saved: { base_roi: result.base_roi, anchor: result.anchor, anchor_offset: result.anchor_offset,
      verified: result.verified, confidence: result.reading?.score },
  } : box);
}

export function calibrationSource(entries) {
  const generated = entries.filter((entry) => !entry.user_confirmed && ["auto", "assisted"].includes(entry.source));
  if (!generated.length) return "manual";
  return generated.length === entries.length && entries.every(({ source, verified }) => source === "auto" && verified)
    ? "auto" : "assisted";
}

export class HistoryStack {
  #snapshots = [];
  #index = -1;
  #savedIndex = -1;

  push(snapshot) {
    if (this.#savedIndex > this.#index) this.#savedIndex = -1;
    this.#snapshots.splice(this.#index + 1);
    this.#snapshots.push(structuredClone(snapshot));
    // 第一份是初始状态，另留最近 50 步可撤销的改动。
    if (this.#snapshots.length > 51) {
      this.#snapshots.shift();
      if (this.#savedIndex >= 0) this.#savedIndex -= 1;
    }
    this.#index = this.#snapshots.length - 1;
  }

  replace(snapshot) {
    if (this.#index < 0) return;
    this.#snapshots[this.#index] = structuredClone(snapshot);
  }

  markSaved() {
    this.#savedIndex = this.#index;
  }

  isDirty() {
    return this.#index >= 0 && this.#index !== this.#savedIndex;
  }

  undo() {
    if (!this.canUndo()) return undefined;
    return structuredClone(this.#snapshots[--this.#index]);
  }

  redo() {
    if (!this.canRedo()) return undefined;
    return structuredClone(this.#snapshots[++this.#index]);
  }

  canUndo() {
    return this.#index > 0;
  }

  canRedo() {
    return this.#index + 1 < this.#snapshots.length;
  }
}
