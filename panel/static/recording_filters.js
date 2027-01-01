// 只渲染正在看的月份。沿用原表单和日期参数，导出、收藏及批量删除仍由服务端确定范围。
(function () {
  "use strict";
  const form = document.getElementById("rec-filters");
  if (!form) return;
  const extra = form.querySelector("#rec-extra");
  const more = form.querySelector("#rec-more");
  const from = form.elements.namedItem("from");
  const to = form.elements.namedItem("to");
  const calendar = form.querySelector("#rec-calendar");
  const counts = JSON.parse(calendar.dataset.counts);
  const months = [...new Set(Object.keys(counts).map(day => day.slice(0, 7)))].sort();
  const [year, month] = calendar.querySelectorAll("select");
  const [prev, next] = calendar.querySelectorAll(".rec-month button");
  const days = calendar.querySelector("#rec-days");
  let index = months.indexOf(from.value.slice(0, 7));

  function expand(open) {
    const n = [...extra.querySelectorAll("select, input[type=number]")].filter(el => el.value).length;
    extra.hidden = !open;
    more.setAttribute("aria-expanded", String(open));
    more.textContent = "详细筛选" + (n ? " (" + n + ")" : "") + (open ? " ▴" : " ▾");
  }
  more.addEventListener("click", () => expand(extra.hidden));
  expand(false);

  function draw(i) {
    index = i;
    const ym = months[i];
    const [y, m] = ym.split("-").map(Number);
    prev.disabled = i === 0;
    next.disabled = i === months.length - 1;
    year.value = String(y);
    month.replaceChildren();
    months.forEach((key, j) => {
      if (key.startsWith(y + "-")) month.add(new Option(Number(key.slice(-2)) + " 月", j));
    });
    month.value = String(i);
    days.replaceChildren();
    const offset = (new Date(y, m - 1, 1).getDay() + 6) % 7;
    const last = new Date(y, m, 0).getDate();
    for (let d = 1; d <= last; d++) {
      const iso = ym + "-" + String(d).padStart(2, "0");
      const button = document.createElement("button");
      if (d === 1) button.style.gridColumnStart = String(offset + 1);
      button.type = "button";
      button.dataset.day = iso;
      button.textContent = String(d);
      button.disabled = !counts[iso];
      if (counts[iso]) {
        const count = document.createElement("small");
        count.textContent = counts[iso] + " 条";
        button.append(count);
        button.setAttribute("aria-pressed", String(iso === from.value && iso === to.value));
      }
      days.append(button);
    }
  }

  if (months.length) {
    for (const y of new Set(months.map(key => key.slice(0, 4)))) year.add(new Option(y + " 年", y));
    prev.addEventListener("click", () => draw(index - 1));
    next.addEventListener("click", () => draw(index + 1));
    year.addEventListener("change", () => draw(months.findIndex(key => key.startsWith(year.value + "-"))));
    month.addEventListener("change", () => draw(Number(month.value)));
    draw(index < 0 ? months.length - 1 : index);
  } else {
    calendar.querySelector(".rec-month").hidden = true;
    calendar.querySelectorAll(".rec-dates").forEach(el => el.hidden = true);
    calendar.querySelector("p").hidden = false;
  }

  form.querySelectorAll(".rec-days [data-day]").forEach(button => {
    button.setAttribute("aria-pressed", String(from.value === to.value && from.value === button.dataset.day));
  });
  form.addEventListener("click", event => {
    const button = event.target.closest("button[data-day]");
    if (!button || button.disabled) return;
    from.value = to.value = button.dataset.day;
    form.requestSubmit();
  });
})();
