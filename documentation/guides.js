const localFile = location.protocol === "file:";
const icons = document.createElement("link");
icons.rel = "stylesheet";
icons.href = localFile ? new URL("../frontend/vendor/bootstrap-icons.css", document.currentScript.src) : "/vendor/bootstrap-icons.css";
document.head.append(icons);

const $ = id => document.getElementById(id);
if (localFile) document.querySelector(".app").hidden = true;
else document.querySelectorAll(".backend").forEach(link => link.href = "./" + link.hash);
document.querySelectorAll("i.bi").forEach(icon => icon.setAttribute("aria-hidden", "true"));

const sections = [...document.querySelectorAll("main section")];
const nav = $("chapitres");
const chapters = sections.map(section => {
  const link = document.createElement("a");
  link.href = "#" + section.id;
  link.textContent = section.querySelector("h2").textContent;
  nav.append(link);
  return link;
});

function updateChapter() {
  const end = window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 2;
  const index = end ? chapters.length - 1 : Math.max(0, sections.findLastIndex(s => s.getBoundingClientRect().top <= 140));
  chapters.forEach((link, i) => {
    if (i === index) link.setAttribute("aria-current", "location");
    else link.removeAttribute("aria-current");
  });
}
window.addEventListener("scroll", updateChapter, { passive: true });
window.addEventListener("resize", updateChapter);
updateChapter();

function reveal() {
  const target = $(location.hash.slice(1));
  const detail = target?.closest("details");
  if (detail) {
    detail.open = true;
    target.scrollIntoView({ block: "start" });
  }
}
window.addEventListener("hashchange", reveal);
reveal();

const menu = $("menu");
const search = $("search");
const results = $("results");
const shade = document.querySelector(".shade");
const narrow = matchMedia("(max-width: 900px)");
function showMenu(open) {
  const visible = open && narrow.matches;
  menu.setAttribute("aria-expanded", visible);
  menu.setAttribute("aria-label", visible ? "Fermer le sommaire" : "Ouvrir le sommaire");
  document.body.classList.toggle("menu-open", visible);
  shade.hidden = !visible;
  $("contenu").inert = visible;
  if (visible) search.focus();
}
narrow.addEventListener("change", () => showMenu(false));
menu.onclick = () => showMenu(shade.hidden);
shade.onclick = () => showMenu(false);
document.addEventListener("keydown", event => {
  if (event.key === "Escape") {
    if (!results.hidden) {
      search.value = "";
      results.hidden = true;
      search.focus();
    } else if (!shade.hidden) {
      showMenu(false);
      menu.focus();
    }
  }
  if (event.key === "/" && !event.ctrlKey && !event.altKey && !event.metaKey &&
      !event.target.matches("input, select, textarea")) {
    event.preventDefault();
    showMenu(true);
    search.focus();
  }
});

const normalize = value => value.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const entries = [...document.querySelectorAll("main section, main details")].map(el => {
  const label = el.querySelector("h2, summary").cloneNode(true);
  label.querySelectorAll("i, small").forEach(item => item.remove());
  const title = label.textContent.trim();
  // Les fiches ont leur propre résultat, y compris les fichiers du backend.
  const text = [...el.children].filter(child => !child.matches(".dictionary, details"))
    .map(child => child.textContent).join(" ");
  return { el, title, text: normalize(text) };
});
search.oninput = () => {
  const query = normalize(search.value.trim());
  results.hidden = !query;
  results.replaceChildren();
  if (!query) return;
  const matches = entries.filter(entry => entry.text.includes(query));
  matches.sort((a, b) => Number(normalize(b.title).includes(query)) - Number(normalize(a.title).includes(query)));
  if (!matches.length) results.textContent = "Aucun résultat dans ce guide.";
  for (const entry of matches) {
    const link = document.createElement("a");
    link.textContent = entry.title;
    link.href = "#" + entry.el.id;
    results.append(link);
  }
};
search.onkeydown = event => {
  if (event.key === "Enter") results.querySelector("a")?.click();
};
document.addEventListener("click", event => {
  const link = event.target.closest("a");
  if (link || !event.target.closest(".search-box")) {
    results.hidden = true;
    search.value = "";
  }
  if (link) {
    showMenu(false);
    if (link.hash && location.href === link.href) reveal();
  }
});

let expanded = [];
$("print").onclick = () => window.print();
window.addEventListener("beforeprint", () => {
  expanded = [...document.querySelectorAll("details:not([open])")];
  expanded.forEach(item => item.open = true);
});
window.addEventListener("afterprint", () => expanded.forEach(item => item.open = false));

const diagrams = {
  Zone: {
    center: ["Zone", "map", "id", "parcelle_id", "culture_id"],
    left: [["Parcelle", "geo-alt", "nom"], ["Culture", "flower1", "type_culture"]],
    right: [["Seuil", "sliders", "zone_id"], ["EtapeMission", "flag", "zone_id"]],
    note: "Une zone appartient à une parcelle et à une culture. Sélectionnez une table pour voir ses champs."
  },
  Mission: {
    center: ["Mission", "flag", "id", "robot_id", "createur_id"],
    left: [["Robot", "robot", "identifiant"], ["Utilisateur", "person", "username"]],
    right: [["EtapeMission", "signpost-split", "mission_id"], ["Mesure", "droplet", "mission_id"]],
    note: "Une mission associe un robot à un créateur. Les étapes et les mesures référencent cette mission."
  },
  Mesure: {
    center: ["Mesure", "droplet", "id", "zone_id", "mission_id"],
    left: [["Zone", "map", "nom"], ["Mission", "flag", "statut"]],
    right: [["Incident", "exclamation-triangle", "mesure_id"], ["RecommandationIrrigation", "water", "mesure_source_id"]],
    note: "Une mesure relie la zone à la mission. Elle peut être la source d’un incident ou d’une recommandation."
  }
};

function node([name, icon, ...fields], central = false) {
  const short = name === "RecommandationIrrigation" ? "Recommandation" : name;
  const rows = fields.map(field => {
    const key = field === "id" ? "PK" : field.endsWith("_id") ? "FK" : "";
    return '<span class="field">' + field + (key ? '<small>' + key + '</small>' : '') + '</span>';
  }).join("");
  const href = name === "Utilisateur" ? "#comptes" : "#table-" + name;
  return `<a class="entity${central ? " central" : ""}" href="${href}">
    <strong><i class="bi bi-${icon}"></i>${short}</strong>${rows}</a>`;
}
if ($("diagram")) {
  function draw() {
    const {center, left, right, note} = diagrams[$("diagram").value];
    $("map").innerHTML = `
      <div class="pair">${left.map(item => node(item)).join("")}</div>
      <div class="lines" aria-hidden="true"></div>
      ${node(center, true)}
      <div class="lines reverse" aria-hidden="true"></div>
      <div class="pair">${right.map(item => node(item)).join("")}</div>`;
    $("relation").textContent = note;
  }
  $("diagram").onchange = draw;
  draw();

  function simulate() {
    const adc = $("adc").valueAsNumber;
    const threshold = $("threshold").valueAsNumber;
    let result;
    if (![adc, threshold].every(Number.isFinite) || !$("adc").validity.valid || !$("threshold").validity.valid) {
      result = "Saisissez un entier de 0 à 4 095 et un seuil de 0 à 100 %.";
    } else if (adc < 1300 || adc > 3000) {
      result = (adc === 4095 ? "Signal saturé" : "Lecture hors étalonnage") + " · Mesure invalide, à reprendre.";
    } else {
      const humidity = Math.round((3000 - adc) * 100 / 1700);
      result = humidity + " % · " + (humidity < threshold ? "Irrigation recommandée" : "Seuil minimal atteint");
    }
    $("decision").textContent = result;
  }
  document.querySelector(".experiment").oninput = simulate;
  simulate();
}

if ($("scenario")) {
  const examples = {
    normal: [2150, 50, "Le relevé de la V5 fournit le pourcentage affiché et la valeur brute."],
    zero: [3000, 0, "Une humidité de 0 % est une mesure valide à la borne sèche."],
    erreur: [4095, null, "Le signal est saturé. Le tiret indique un pourcentage indisponible."],
    offline: [2150, 50, "Le dernier relevé reste visible, avec l’indication que la carte est hors ligne."]
  };
  function preview() {
    const key = $("scenario").value;
    const [raw, humidity, note] = examples[key];
    const online = key !== "offline";
    const data = { humidite_brute: raw, humidite_sol: humidity, capteur_connecte: humidity !== null };
    $("json").textContent = JSON.stringify({en_ligne: online, releves: [{donnees: data}]}, null, 2);
    $("percent").textContent = humidity === null ? "—" : humidity + " %";
    document.querySelector(".bar div").style.width = (humidity ?? 0) + "%";
    $("diagnostic").textContent = (humidity === null ? "Signal saturé" : "Sonde connectée") + " · Brut " + raw;
    $("connection").textContent = online ? "En direct" : "Hors ligne · Dernier relevé";
    $("connection").classList.toggle("offline", !online);
    $("explain").textContent = note;
  }
  $("scenario").onchange = preview;
  preview();
}
