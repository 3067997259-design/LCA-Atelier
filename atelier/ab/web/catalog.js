(() => {
  "use strict";
  const element = name => document.getElementById(name);
  const query = element("q");
  const layer = element("layered");
  const groups = Array.from(document.querySelectorAll("#groups a"), tab => {
    const section = document.querySelector(tab.hash);
    const title = section.querySelector("h2").textContent;
    const items = Array.from(section.querySelectorAll("figure"), figure => {
      const file = figure.querySelector("figcaption span").textContent;
      return {figure, layered: figure.dataset.layer === "1",
        key: [title, file, figure.dataset.key].join(" ").toLowerCase()};
    });
    return {section, tab, items, count: tab.querySelector("span")};
  });
  function update() {
    const words = query.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    let total = 0, oras = 0;
    for (const {section,tab,items,count} of groups) {
      let matched = 0;
      for (const {figure,key,layered} of items) {
        const show = (!layer.checked || layered) && words.every(w => key.includes(w));
        if (figure.hidden === show) figure.hidden = !show;
        if (show) {
          matched++;
          if (layered) oras++;
        }
      }
      section.hidden = tab.hidden = !matched;
      count.textContent = matched.toString();
      total += matched;
    }
    element("matches").textContent = total + " 图 · " + oras + " ORA";
    element("empty").hidden = total !== 0;
  }
  let pending;
  function next() {
    cancelAnimationFrame(pending);
    pending = requestAnimationFrame(() => {
      update();
      if (scrollY > element("groups").offsetTop) element("groups").scrollIntoView();
    });
  }
  query.addEventListener("input",next);
  layer.addEventListener("change",next);
  element("clear").addEventListener("click",() => {
    query.value = "";
    layer.checked = false;
    next();
    query.focus({preventScroll:true});
  });
  update();
  element("finder").hidden = false;
})();
