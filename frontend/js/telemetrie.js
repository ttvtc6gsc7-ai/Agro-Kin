// Les instantanés de la carte n'ont ni zone ni mission associée.
let directESP = null;

function etatSonde(donnees) {
  if (donnees.humidite_brute === 4095) return "Signal saturé";
  if (donnees.capteur_connecte) return "Connectée";
  if (donnees.etat_humidite === "Hors plage d'etalonnage") return "Hors étalonnage";
  return "Signal à vérifier";
}

function synchroniserRobotESP() {
  const dernier = directESP?.releves[0];
  if (page === "robot") {
    $("telemetrie").hidden = Boolean(robotSelectionne && dernier && String(dernier.robot_id) !== robotSelectionne);
  }
  if (!dernier || !["index", "robot"].includes(page) || String(dernier.robot_id) !== robotSelectionne) return;
  const connexion = directESP.en_ligne ? "connecte" : "deconnecte";
  $("etat").innerHTML = badgeEtatRobot(connexion);
  if (page === "robot") {
    $("com").textContent = dateHeure(dernier.date_heure);
    $("robotSensors").textContent = directESP.en_ligne
      ? etatSonde(dernier.donnees)
      : "État actuel inconnu";
  } else {
    $("derniereCom").textContent = "Dernière communication : " + dateHeure(dernier.date_heure);
    $("robotSummary").querySelector(".etat")?.replaceWith($("etat").firstElementChild.cloneNode(true));
  }
}

function demarrerTelemetrie() {
  const section = $("telemetrie");
  const avecJournal = page === "mesures" || page === "historique";
  const mouvements = { F: "Avance", B: "Recul", L: "Gauche", R: "Droite", S: "Arrêt" };
  const phases = { conduite: "Conduite", pivot: "Pivot", observation: "Observation", bloque: "Bloqué", recul: "Recul" };
  const nombre = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 1 });
  const valeur = (n, unite) => n == null ? "—" : nombre.format(n) + " " + unite;
  let dernierePeriode;
  let pageArchive = false;
  let chargement = false;
  let minuterie;

  section.innerHTML = `
    <div class="card-heading">
      <h2>ESP32 · 192.168.4.1</h2>
      <span id="etatDirect" role="status" class="etat etat-off">Recherche du robot…</span>
    </div>
    <p id="heureDirect" class="small text-muted mb-2"></p>
    <dl id="champsDirect" class="releves-direct mb-0"></dl>
    ${page === "mesures" ? '<div class="chart mt-3" id="graphESP" hidden></div>' : ""}
    ${avecJournal ? `
      <div class="card-heading mt-4">
        <h2>Relevés enregistrés</h2>
        <button id="retourDirect" type="button" class="btn btn-sm btn-outline-success" hidden>Revenir au direct</button>
      </div>
      <div id="journalESP"></div>
      <button id="plusAnciens" type="button" class="btn btn-sm btn-outline-success mt-3" hidden>Relevés précédents</button>
    ` : '<a class="subtle-link d-inline-block mt-3" href="mesures.html">Historique des relevés <i class="bi bi-arrow-right" aria-hidden="true"></i></a>'}
  `;

  function afficherEtat(texte, actif) {
    const etat = $("etatDirect");
    if (etat.textContent !== texte) etat.textContent = texte;
    etat.className = actif ? "etat etat-ok" : "etat etat-off";
  }

  function champs(d) {
    return {
      "Humidité du sol": valeur(d.humidite_sol, "%"),
      "Distance avant": valeur(d.distance_cm, "cm"),
      "Sonde d’humidité": etatSonde(d),
      "Valeur brute": d.humidite_brute,
      "État du sol": d.etat_humidite,
      "Recommandation": d.recommandation,
      "Déplacement": mouvements[d.mouvement] ?? d.mouvement,
      "Pilotage": d.pilote_auto ? "Automatique" : "Manuel",
      "Consigne moteur": d.vitesse + " / 255",
      "Phase": phases[d.evitement] ?? d.evitement,
      "État transmis": d.etat
    };
  }

  function afficherJournal(resultat) {
    const lignes = resultat.releves;
    const titres = lignes.length ? Object.keys(champs(lignes[0].donnees)) : [];
    const defilement = $("journalESP").firstElementChild;
    renderTable("journalESP", ["Date et heure", ...titres], lignes.map(r => [
      dateHeure(r.date_heure), ...Object.values(champs(r.donnees)).map(escapeHTML)
    ]), "Aucun relevé enregistré.");
    if (defilement) {
      $("journalESP").firstElementChild.scrollLeft = defilement.scrollLeft;
      $("journalESP").firstElementChild.scrollTop = defilement.scrollTop;
    }
    $("plusAnciens").hidden = resultat.avant == null;
    $("plusAnciens").onclick = () => chargerJournal(resultat.avant);
    $("retourDirect").hidden = !pageArchive;
  }

  async function chargerJournal(avant) {
    $("plusAnciens").disabled = true;
    $("retourDirect").disabled = true;
    try {
      const resultat = await apiFetch("/telemetrie/?avant=" + avant, { signal: AbortSignal.timeout(5000) });
      pageArchive = true;
      afficherJournal(resultat);
      $("journalESP").scrollIntoView({ block: "nearest" });
    } catch (erreur) {
      $("journalESP").textContent = erreur.message;
    } finally {
      $("plusAnciens").disabled = false;
      $("retourDirect").disabled = false;
    }
  }

  function afficherDirect(resultat) {
    const r = resultat.releves[0];
    directESP = resultat;
    synchroniserRobotESP();
    if (!r) {
      afficherEtat("En attente de l’ESP32", false);
      $("heureDirect").textContent = "Connectez le poste serveur au Wi-Fi RoboAgri-Kin pour recevoir les mesures.";
      $("champsDirect").replaceChildren();
    } else {
      afficherEtat(resultat.en_ligne ? "En direct" : "Hors ligne · Dernier relevé", resultat.en_ligne);
      $("heureDirect").textContent = "Dernière réception · " + dateHeure(r.date_heure);
      $("champsDirect").innerHTML = Object.entries(champs(r.donnees)).map(([titre, contenu]) =>
        `<div><dt>${titre}</dt><dd>${escapeHTML(contenu)}</dd></div>`
      ).join("");
    }
    if (dernierePeriode !== (r?.periode ?? null)) {
      if (avecJournal && !pageArchive) afficherJournal(resultat);
      if ($("graphESP") && r) {
        $("graphESP").hidden = false;
        const serie = [...resultat.releves].reverse();
        renderChart("graphESP", [{
          x: serie.map(ligne => new Date(ligne.date_heure)),
          y: serie.map(ligne => ligne.donnees.humidite_sol),
          type: "scatter", mode: "lines+markers", line: { color: "#32664c" },
          hovertemplate: "%{x|%H:%M:%S}<br>%{y} %<extra></extra>"
        }], {
          yaxis: { title: { text: "Humidité du sol (%)" }, range: [0, 100] },
          xaxis: { type: "date", nticks: 4, tickformat: "%H:%M:%S" },
          uirevision: "esp32"
        });
      }
      dernierePeriode = r?.periode ?? null;
    }
  }

  async function actualiser() {
    clearTimeout(minuterie);
    if (chargement || document.hidden || window.deconnexionEnCours) return;
    chargement = true;
    try {
      const url = avecJournal ? "/telemetrie/" : "/telemetrie/?dernier=1";
      const resultat = await apiFetch(url, { cache: "no-store", signal: AbortSignal.timeout(4500) });
      afficherDirect(resultat);
    } catch (erreur) {
      afficherEtat(erreur.statut === 403 ? erreur.message : "Actualisation interrompue · Données à vérifier", false);
      directESP = null;
    } finally {
      chargement = false;
      if (!document.hidden && !window.deconnexionEnCours) minuterie = setTimeout(actualiser, 2000);
    }
  }

  $("retourDirect")?.addEventListener("click", () => {
    pageArchive = false;
    dernierePeriode = undefined;
    actualiser();
  });
  document.addEventListener("visibilitychange", actualiser);
  actualiser();
}
