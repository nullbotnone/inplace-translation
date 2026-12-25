// Shared by the operator console and the independent projector page.
// Only presentation preferences live here. They never enter a translation request.
const CaptionStyle = (() => {
  const key = "slashai.captionStyle";
  const defaults = {size: 100, weight: 700, align: "center", text: "#ffffff",
                    original: "#bbbbbb", background: "#000000", opacity: 100};
  const labels = {
    en: {size:"Font size", weight:"Weight", regular:"Regular", medium:"Medium", bold:"Bold",
         align:"Alignment", left:"Left", center:"Center", right:"Right",
         text:"Translation", original:"Original", background:"Background", opacity:"Background opacity",
         reset:"Reset appearance", preview:"Preview"},
    zh: {size:"字号", weight:"字重", regular:"常规", medium:"中等", bold:"粗体",
         align:"对齐方式", left:"左对齐", center:"居中", right:"右对齐",
         text:"译文颜色", original:"原文颜色", background:"背景颜色", opacity:"背景不透明度",
         reset:"恢复默认样式", preview:"预览"},
    tw: {size:"字級", weight:"字重", regular:"一般", medium:"中等", bold:"粗體",
         align:"對齊方式", left:"靠左", center:"置中", right:"靠右",
         text:"譯文顏色", original:"原文顏色", background:"背景顏色", opacity:"背景不透明度",
         reset:"還原預設樣式", preview:"預覽"},
  };

  function read() {
    const result = {...defaults};
    try {
      const saved = JSON.parse(localStorage.getItem(key));
      if (Number.isFinite(saved?.size) && saved.size >= 60 && saved.size <= 140) result.size = saved.size;
      if (Number.isFinite(saved?.opacity) && saved.opacity >= 0 && saved.opacity <= 100) result.opacity = saved.opacity;
      if ([400, 500, 700].includes(saved?.weight)) result.weight = saved.weight;
      if (["left", "center", "right"].includes(saved?.align)) result.align = saved.align;
      for (const name of ["text", "original", "background"]) {
        if (/^#[a-f0-9]{6}$/i.test(saved?.[name])) result[name] = saved[name];
      }
    } catch {}
    return result;
  }

  function apply(box, original, style) {
    const alpha = Math.round(style.opacity * 255 / 100).toString(16).padStart(2, "0");
    box.style.backgroundColor = style.background + alpha;
    box.style.textAlign = style.align;
    box.style.color = style.text;
    box.style.fontWeight = style.weight;
    original.style.color = style.original;
  }

  // Keep the same controls while streaming so status updates never interrupt a drag.
  function editor(host, lang, changed) {
    const t = labels[lang] || labels.en;
    const range = (name, min, max) => `<label>${t[name]} <output data-for="${name}"></output>
      <input name="${name}" type="range" min="${min}" max="${max}" step="5"></label>`;
    const select = (name, values) => `<label>${t[name]}<select name="${name}">${Object.entries(values)
      .map(([value, label]) => `<option value="${value}">${label}</option>`).join("")}</select></label>`;
    const color = name => `<label>${t[name]}<input name="${name}" type="color"></label>`;
    host.innerHTML = `<div class="appearance-grid">
      <div class="appearance-controls">
        <div>${range("size",60,140)}${range("opacity",0,100)}</div>
        <div>${select("weight",{400:t.regular,500:t.medium,700:t.bold})}
             ${select("align",{left:t.left,center:t.center,right:t.right})}</div>
        <div>${color("text")}${color("original")}${color("background")}</div>
      </div>
      <div class="appearance-preview">
        <div><span>${t.preview}</span><button type="button" class="compact">${t.reset}</button></div>
        <div class="sample-surface"><div class="sample-text"><div></div><div></div></div></div>
      </div>
    </div>`;
    const preview = host.querySelector(".sample-text");
    const original = preview.firstElementChild;
    let style = read();
    function refresh() {
      for (const field of host.querySelectorAll("[name]")) field.value = style[field.name];
      for (const output of host.querySelectorAll("output")) output.textContent = style[output.dataset.for] + "%";
      apply(preview, original, style);
      preview.style.fontSize = (style.size / 100 * 1.35) + "rem";
    }
    function commit() {
      refresh();
      try { localStorage.setItem(key, JSON.stringify(style)); } catch {}
      changed(style);
    }
    host.oninput = ({target}) => {
      if (!Object.hasOwn(defaults, target.name)) return;
      style[target.name] = typeof defaults[target.name] === "number" ? Number(target.value) : target.value;
      commit();
    };
    host.querySelector("button").onclick = () => { style = {...defaults}; commit(); };
    refresh();
    return {
      sync() { style = read(); refresh(); },
      sample(show, target) {
        const english = "Welcome, everyone.";
        const chinese = lang === "tw" ? "歡迎大家。" : "欢迎大家。";
        original.textContent = show ? (target === "zh" ? english : chinese) : "";
        preview.lastElementChild.textContent = target === "zh" ? chinese : english;
      }
    };
  }
  return {key, read, apply, editor};
})();
