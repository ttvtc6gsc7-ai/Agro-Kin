// Le fichier local est un niveau sous les guides. Django le sert à /documentation/.
const root = location.protocol === "file:" ? "../" : "./";
function initBackend() {
  const get = id => document.getElementById(id);
  if (root === "../") {
    document.querySelectorAll('a[href^="base-de-donnees.html"], a[href^="frontend.html"]').forEach(link => {
      link.href = root + link.getAttribute("href");
    });
  }

  const flows = {
    status: {
      steps: [["rover", "Lecture de la sonde"], ["server", "Validation du relevé"], ["storage", "ReleveESP32"]],
      note: "Django interroge la carte toutes les deux secondes et conserve au plus un relevé par période."
    },
    mission: {
      steps: [["screen", "Envoi du parcours"], ["server", "Vérification des étapes"], ["rover", "Confirmation de la zone"]],
      note: "Après la demande d’envoi, la V5 doit confirmer les identifiants et le seuil transmis par Django."
    },
    measure: {
      steps: [["rover", "Mesure à l’arrêt"], ["server", "Contrôle de la zone"], ["storage", "Mesure de mission"]],
      note: "Une lecture invalide reste enregistrée avec son motif. Seule une lecture valide termine l’étape."
    },
    drive: {
      steps: [["screen", "Direction choisie"], ["server", "Contrôle de l’accès"], ["rover", "Commande des roues"]],
      note: "Django relaie la direction à la carte. Quand l’opérateur relâche la commande, l’application demande l’arrêt."
    }
  };
  function showFlow() {
    const flow = flows[get("flow").value];
    const panel = get("pipeline");
    const arrows = panel.querySelectorAll("i");
    panel.querySelectorAll("div").forEach(item => item.hidden = true);
    flow.steps.forEach(([id, label], index) => {
      const step = get(id);
      step.hidden = false;
      step.querySelector("span").textContent = label;
      panel.append(step);
      if (arrows[index]) panel.append(arrows[index]);
    });
    get("flowNote").textContent = flow.note;
  }
  get("flow").onchange = showFlow;
  showFlow();

  const fields = ["min", "max", "value", "threshold"].map(name => get("sim-" + name));
  function calculate() {
    const [min, max, value, threshold] = fields.map(el => el.valueAsNumber);
    const result = get("sim-result");
    if (fields.some(el => !Number.isFinite(el.valueAsNumber) || !el.validity.valid) || max <= min) {
      result.textContent = "Vérifiez les quatre nombres, le maximum supérieur au minimum et le seuil de 0 à 100 %.";
    } else if (value < min || value > max) {
      result.textContent = "Mesure invalide, hors de la plage d’étalonnage.";
    } else {
      const humidity = Math.round((value - min) * 10000 / (max - min)) / 100;
      result.textContent = humidity.toLocaleString("fr-FR") + " % · " +
        (humidity < threshold ? "Irrigation recommandée si le seuil est actif" : "Seuil minimal atteint");
    }
  }
  fields.forEach(field => field.oninput = calculate);
  calculate();

  const sharedScript = document.createElement("script");
  sharedScript.src = root + "guides.js";
  document.head.append(sharedScript);
}
initBackend();
