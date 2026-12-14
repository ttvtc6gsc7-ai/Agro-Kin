// RoboAgri V5 | ESP32 Dev Module, brochage V4. Demarrage a l'arret.
// Maintenir Avancer dans Pilotage. En serie, renouveler A (< 1,5 s), S = arret.
// L'ultrason est frontal. Les orientations sont estimees par duree de pivot.
#include <Arduino.h>
#include <esp_arduino_version.h>
#include <WiFi.h>
#include <WebServer.h>

const char* nomWiFi = "RoboAgri-Kin";
const char* motDePasse = "AgriKin2026";
WebServer serveur(80);
const char* entetes[] = {"X-RoboAgri-Client"};

const char* VERSION_ROBOT = "RoboAgri-V5";
SemaphoreHandle_t verrou;
uint32_t demarrage = 0;
long missionRecue = 0, etapeRecue = 0, zoneRecue = 0, parcelleRecue = 0, cultureRecue = 0;
long seuilZone = -1;  // Centiemes de pourcent, -1 si aucun seuil de zone.
unsigned long obstaclesMission = 0, reprises = 0, blocages = 0, arretsSecurite = 0;

// 1. Broches et reglages
const int ENA = 25, IN1 = 27, IN2 = 14;
const int ENB = 26, IN3 = 32, IN4 = 33;
const int TRIG = 18, ECHO = 19, BUZZER = 23, HUMIDITE_PIN = 34;
const float distanceLimite = 20.0f;
const float distanceReprise = 32.0f;
const unsigned long intervalleMesure = 70, delaiEcho = 25000;

const unsigned long dureePas = 180, stabilisation = 120;
const unsigned long delaiSecurite = 1500, dureeBip = 250;
const int VITESSE_STANDARD = 65, VITESSE_LENTE = 50, VITESSE_PIVOT = 75;
// Inverser uniquement le moteur qui tourne dans le mauvais sens.
const bool INVERSER_A = false, INVERSER_B = false;
const int PWM_FREQ = 1000, PWM_RESOLUTION = 8;  // 8 bits : 0 a 255

// Capteur d'humidite
// Conserver les deux references de la sonde tant que les essais ne montrent
// pas deux lectures stables, distinctes et non saturees.
const int valeurSolSec = 3000, valeurSolHumide = 1300;
static_assert(valeurSolSec > valeurSolHumide, "Etalonnage humide/sec inverse");
const int SEUIL_SEC = 30, SEUIL_SURVEILLANCE = 50;
const int SEUIL_BON = 70, SEUIL_TRES_HUMIDE = 86, SEUIL_IRRIGATION = 30;
// Une broche flottante ne prouve pas la presence d une sonde.
const int SEUIL_BAS = 150;
const int ADC_MAXIMUM = 4095;
const unsigned long intervalleAffichage = 2000;


enum Phase { CONDUITE, FREINAGE, PIVOT, OBSERVATION, VERIFICATION, BLOQUE };
Phase phase = CONDUITE;
char consigne = 'S', mouvement = 'S', sourceOrdre = '-';
const char* raison = "demarrage";
const char* dernierArret = "aucun";
bool pilotAuto = false;
int puissance = 0;
unsigned long dernierPalier = 0, dernierOrdre = 0, debutPhase = 0;
unsigned long dureeRotation = 0, debutReprise = 0;
int coteInitial = -1, positionPas = 0, choix = 0, amplitude = 1;
int confirmations = 0, echosAbsents = 0, obstaclesRapproches = 0;
float gauche = -1, droite = -1, premierEcho = -1;
bool retourChoix = false, repriseEnCours = false;
float distanceAvant = -1;
unsigned long derniereMesure = 0;
unsigned long debutBip = 0, derniereLectureHumidite = 0;
unsigned long dernierAffichageHumidite = 0;
bool buzzerActif = false;
int humiditeBrute = 0, humiditePourcentage = 0;
bool humiditeValide = false;
int minimumBrut = 0, maximumBrut = 0;
const char* diagnosticSol = "En attente";

// 2. Moteurs (PWM) et buzzer
// Compatible avec les cartes ESP32 version 2.x et 3.x
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
void initialiserPWM() {
  ledcAttach(ENA, PWM_FREQ, PWM_RESOLUTION);
  ledcAttach(ENB, PWM_FREQ, PWM_RESOLUTION);
}
void ecrireVitesse(int vitesse) {
  ledcWrite(ENA, vitesse);
  ledcWrite(ENB, vitesse);
}
#else
const int CANAL_A = 0, CANAL_B = 1;
void initialiserPWM() {
  ledcSetup(CANAL_A, PWM_FREQ, PWM_RESOLUTION);
  ledcSetup(CANAL_B, PWM_FREQ, PWM_RESOLUTION);
  ledcAttachPin(ENA, CANAL_A);
  ledcAttachPin(ENB, CANAL_B);
}
void ecrireVitesse(int vitesse) {
  ledcWrite(CANAL_A, vitesse);
  ledcWrite(CANAL_B, vitesse);
}
#endif


void arreter() {
  puissance = 0;
  ecrireVitesse(0);
  digitalWrite(IN1, LOW);
  digitalWrite(IN2, LOW);
  digitalWrite(IN3, LOW);
  digitalWrite(IN4, LOW);
  mouvement = 'S';
}

void commanderMoteurs(char ordre) {
  if (ordre == 'S') { arreter(); return; }
  bool rotation = ordre == 'L' || ordre == 'R';
  int cible = rotation ? VITESSE_PIVOT : VITESSE_STANDARD;
  if (ordre == 'F' && distanceAvant < 45) cible = VITESSE_LENTE;
  if (ordre != mouvement) {
    arreter();
    bool avantA = (ordre == 'F' || ordre == 'R') != INVERSER_A;
    bool avantB = (ordre == 'F' || ordre == 'L') != INVERSER_B;
    digitalWrite(IN1, avantA);
    digitalWrite(IN2, !avantA);
    digitalWrite(IN3, avantB);
    digitalWrite(IN4, !avantB);
    mouvement = ordre;
    puissance = rotation ? VITESSE_PIVOT : VITESSE_LENTE;
    dernierPalier = millis();
  } else if (millis() - dernierPalier >= 60) {
    puissance = min(cible, puissance + 5);
    dernierPalier = millis();
  }
  ecrireVitesse(puissance);
}

void annulerConduite(const char* motif) {
  arreter();
  consigne = 'S';
  pilotAuto = false;
  sourceOrdre = '-';
  phase = CONDUITE;
  raison = motif;
  repriseEnCours = false;
  obstaclesRapproches = 0;
  confirmations = 0;
  echosAbsents = 0;
}

void verrouiller(const char* motif) {
  annulerConduite(motif);
  dernierArret = motif;
  phase = BLOQUE;  // Requiert S, y compris si le bouton reste maintenu.
  ++arretsSecurite;
}

void declencherBip() {
  digitalWrite(BUZZER, HIGH);
  debutBip = millis();
  buzzerActif = true;
}

// 3. Mesures
bool actualiserDistance() {
  if (millis() - derniereMesure < intervalleMesure) return false;
  derniereMesure = millis();
  digitalWrite(TRIG, LOW);
  delayMicroseconds(2);
  digitalWrite(TRIG, HIGH);
  delayMicroseconds(10);
  digitalWrite(TRIG, LOW);
  unsigned long duree = pulseIn(ECHO, HIGH, delaiEcho);
  distanceAvant = duree ? duree * 0.0343f / 2.0f : -1.0f;
  return true;
}

void lireHumidite() {
  derniereLectureHumidite = millis();
  // Mediane de 9 lectures : une pointe isolee ne change pas le diagnostic.
  int echantillons[9];
  for (int i = 0; i < 9; ++i) {
    int brut = analogRead(HUMIDITE_PIN);
    int j = i;
    while (j > 0 && echantillons[j - 1] > brut) {
      echantillons[j] = echantillons[j - 1];
      --j;
    }
    echantillons[j] = brut;
  }
  minimumBrut = echantillons[0];
  maximumBrut = echantillons[8];
  humiditeBrute = echantillons[4];
  humiditeValide = false;
  if (humiditeBrute >= ADC_MAXIMUM) {
    diagnosticSol = "Signal sature (4095)";
  } else if (humiditeBrute <= SEUIL_BAS) {
    diagnosticSol = "Signal trop bas ou sonde absente";
  } else if (humiditeBrute > valeurSolSec || humiditeBrute < valeurSolHumide) {
    diagnosticSol = "Hors plage d'etalonnage";
  } else {
    const long plage = valeurSolSec - valeurSolHumide;
    humiditePourcentage = ((valeurSolSec - humiditeBrute) * 100L + plage / 2) / plage;
    humiditeValide = true;
    diagnosticSol = "OK";
  }
}

const char* obtenirEtatHumidite() {
  if (!humiditeValide) return diagnosticSol;
  if (humiditePourcentage < SEUIL_SEC) return "Sol sec";
  if (humiditePourcentage < SEUIL_SURVEILLANCE) return "Sol peu humide";
  if (humiditePourcentage < SEUIL_BON) return "Humidite moderee";
  if (humiditePourcentage < SEUIL_TRES_HUMIDE) return "Sol bien humide";
  return "Sol tres humide";
}


const char* obtenirRecommandation() {
  if (!humiditeValide) return "Mesure a verifier";
  if (missionRecue && seuilZone < 0) return "Seuil de zone absent";
  long seuil = missionRecue ? seuilZone : SEUIL_IRRIGATION * 100L;
  return humiditePourcentage * 100L < seuil
    ? "Irrigation recommandee" : "Pas d'irrigation necessaire";
}

void afficherHumidite() {
  if (millis() - dernierAffichageHumidite < intervalleAffichage) return;
  dernierAffichageHumidite = millis();
  Serial.printf("GPIO34 brut=%d min=%d max=%d | %s", humiditeBrute,
                minimumBrut, maximumBrut, obtenirEtatHumidite());
  if (humiditeValide) Serial.printf(" | %d %%", humiditePourcentage);
  Serial.println();
}

// 4. Deux vues par amplitude. Chaque vue utilise le plus court de deux echos.
void viser(int position, bool verifier) {
  int ecart = position - positionPas;
  positionPas = position;
  retourChoix = verifier;
  debutPhase = millis();
  confirmations = 0;
  if (ecart == 0) {
    phase = VERIFICATION;
    return;
  }
  dureeRotation = abs(ecart) * dureePas;
  distanceAvant = -1; // L'echo de la direction precedente n'est plus pertinent.
  commanderMoteurs(ecart > 0 ? 'R' : 'L');
  phase = PIVOT;
}

void comparer(float distance) {
  if (positionPas > 0) droite = distance;
  else gauche = distance;
  if (positionPas == coteInitial * amplitude) {
    viser(-positionPas, false);
    return;
  }
  if (max(gauche, droite) >= distanceReprise) {
    choix = gauche == droite ? coteInitial : (gauche > droite ? -1 : 1);
    viser(choix * amplitude, true);
  } else if (amplitude < 3) {
    ++amplitude;
    gauche = droite = -1;
    viser(coteInitial * amplitude, false);
  } else {
    ++blocages;
    verrouiller("aucun_passage");
  }
}

void obstacle() {
  arreter();
  ++obstaclesMission;
  declencherBip();
  if (repriseEnCours && millis() - debutReprise < 1800) {
    ++obstaclesRapproches;
  } else {
    obstaclesRapproches = 0;
  }
  repriseEnCours = false;
  if (obstaclesRapproches >= 2) {
    ++blocages;
    verrouiller("obstacles_repetes");
    return;
  }
  coteInitial = -coteInitial;
  amplitude = 1;
  positionPas = choix = 0;
  gauche = droite = -1;
  phase = FREINAGE;
  raison = "obstacle";
  debutPhase = millis();
}

void surveillerLiaison() {
  if (consigne == 'S') return;
  if (millis() - dernierOrdre >= delaiSecurite) verrouiller("commande_expiree");
  else if (sourceOrdre == 'W' && WiFi.softAPgetStationNum() == 0) verrouiller("wifi_perdu");
}

void gererConduite(bool nouvelleMesure) {
  surveillerLiaison();
  if (consigne == 'S') return;
  if (consigne != 'F') {
    commanderMoteurs(consigne);
    return;
  }
  if (phase == FREINAGE) {
    if (millis() - debutPhase >= stabilisation) viser(coteInitial, false);
    return;
  }
  if (phase == PIVOT) {
    if (millis() - debutPhase >= dureeRotation) {
      arreter();
      phase = retourChoix ? VERIFICATION : OBSERVATION;
      debutPhase = millis();
    }
    return;
  }
  if (!nouvelleMesure) return;
  if (phase != CONDUITE && derniereMesure - debutPhase < stabilisation) return;
  if (distanceAvant < 0) {
    arreter();
    confirmations = 0;
    raison = "echo_absent";
    if (++echosAbsents >= 3) verrouiller("ultrason_indisponible");
    return;
  }
  echosAbsents = 0;
  if (phase == CONDUITE) {
    if (distanceAvant <= distanceLimite) {
      obstacle();
    } else if (mouvement == 'F' || ++confirmations >= 2) {
      raison = "avance";
      commanderMoteurs('F');
    }
    return;
  }
  if (++confirmations == 1) {
    premierEcho = distanceAvant;
    return;
  }
  float libre = min(distanceAvant, premierEcho);
  if (phase == OBSERVATION) {
    comparer(libre);
  } else if (libre >= distanceReprise) {
    phase = CONDUITE;
    raison = "passage_confirme";
    repriseEnCours = true;
    debutReprise = millis();
    ++reprises;
    commanderMoteurs('F');
  } else {
    ++blocages;
    verrouiller("passage_referme");
  }
}

bool appliquerOrdre(char ordre, char origine) {
  surveillerLiaison();
  if (ordre == 'S') {
    annulerConduite("arret_demande");
    return true;
  }
  if (phase == BLOQUE) return false;
  bool automatique = ordre == 'A';
  char cible = automatique ? 'F' : ordre;
  if (consigne != cible || pilotAuto != automatique || sourceOrdre != origine) {
    annulerConduite("nouvel_ordre");
    consigne = cible;
    pilotAuto = automatique;
    sourceOrdre = origine;
  }
  dernierOrdre = millis();
  return true;
}

// 5. Le serveur prend un instantane sous verrou, puis libere les moteurs
// avant toute ecriture reseau. Un client lent ne retarde pas leur arret.
String distanceJSON(float mesure) {
  return mesure < 0 ? String("null") : String(mesure, 1);
}

String etatJSON() {
  const char* phases[] = {"conduite", "freinage", "pivot", "observation", "verification", "bloque"};
  String json;
  json.reserve(1200);
  json = "{\"etat\":\"ESP32 connecte\",\"version\":\"";
  json += VERSION_ROBOT;
  json += "\"";
  json += ",\"distance_cm\":" + distanceJSON(distanceAvant);
  json += ",\"capteur_connecte\":";
  json += humiditeValide ? "true" : "false";
  json += ",\"humidite_sol\":";
  json += humiditeValide ? String(humiditePourcentage) : String("null");
  json += ",\"humidite_brute\":" + String(humiditeBrute);
  json += ",\"etat_humidite\":\"";
  json += obtenirEtatHumidite();
  json += "\",\"recommandation\":\"";
  json += obtenirRecommandation();
  json += "\",\"mouvement\":\"";
  json += mouvement;
  json += "\",\"pilote_auto\":";
  json += pilotAuto ? "true" : "false";
  json += ",\"vitesse\":" + String(puissance);
  json += ",\"evitement\":\"";
  json += phases[phase];
  json += "\",\"motif\":\"";
  json += raison;
  json += "\",\"dernier_arret\":\"";
  json += dernierArret;
  json += "\",\"source\":\"";
  json += sourceOrdre;
  json += "\",\"consigne\":\"";
  json += consigne;
  json += "\",\"brut_min\":" + String(minimumBrut);
  json += ",\"brut_max\":" + String(maximumBrut);
  json += ",\"adc_sec\":" + String(valeurSolSec);
  json += ",\"adc_humide\":" + String(valeurSolHumide);
  json += ",\"mission\":" + String(missionRecue);
  json += ",\"etape\":" + String(etapeRecue);
  json += ",\"zone\":" + String(zoneRecue);
  json += ",\"parcelle\":" + String(parcelleRecue);
  json += ",\"culture\":" + String(cultureRecue);
  json += ",\"seuil_x100\":" + String(seuilZone);
  json += ",\"obstacles\":" + String(obstaclesMission);
  json += ",\"reprises\":" + String(reprises);
  json += ",\"blocages\":" + String(blocages);
  json += ",\"arrets_securite\":" + String(arretsSecurite);
  json += ",\"gauche_cm\":" + distanceJSON(gauche);
  json += ",\"droite_cm\":" + distanceJSON(droite);
  json += ",\"choix\":" + String(choix);
  json += ",\"amplitude\":" + String(amplitude);
  json += ",\"demarrage\":" + String(demarrage);
  json += ",\"uptime_ms\":" + String(millis());
  json += ",\"stations_wifi\":" + String(WiFi.softAPgetStationNum());
  json += ",\"memoire_libre\":" + String(ESP.getFreeHeap());
  json += ",\"batterie_pct\":null,\"temperature_c\":null,\"gps\":null,\"pompe\":false}";
  return json;
}

void envoyerEtat() {
  String json = etatJSON();
  xSemaphoreGive(verrou);
  serveur.sendHeader("Cache-Control", "no-store");
  serveur.send(200, "application/json", json);
}

void statut() {
  xSemaphoreTake(verrou, portMAX_DELAY);
  envoyerEtat();
}

long entier(const char* nom) {
  String texte = serveur.arg(nom);
  if (!texte.length() || texte.length() > 10) return -1;
  long valeur = 0;
  for (size_t i = 0; i < texte.length(); ++i) {
    int chiffre = texte[i] - '0';
    if (chiffre < 0 || chiffre > 9 || valeur > (2147483647L - chiffre) / 10) return -1;
    valeur = valeur * 10 + chiffre;
  }
  return valeur;
}

// Evite qu'un simple lien ou une image dans un navigateur lance une action.
// Cette marque de protocole est publique et ne remplace pas l'authentification.
bool requeteApplication() {
  if (serveur.header("X-RoboAgri-Client") == "Django") return true;
  serveur.send(403, "text/plain", "Utiliser le relais Django");
  return false;
}

void recevoirMission() {
  if (!requeteApplication()) return;
  long id = entier("mission"), etape = entier("etape"), zone = entier("zone");
  long parcelle = entier("parcelle"), culture = entier("culture"), seuil = entier("seuil_x100");
  bool fin = id == 0 && etape == 0 && zone == 0 && parcelle == 0 && culture == 0;
  if ((!fin && (id <= 0 || etape <= 0 || zone <= 0 || parcelle <= 0 || culture <= 0)) ||
      seuil > 10000 || (seuil < 0 && serveur.arg("seuil_x100") != "-1") || (fin && seuil != -1)) {
    serveur.send(400, "text/plain", "Contexte invalide");
    return;
  }
  xSemaphoreTake(verrou, portMAX_DELAY);
  if (consigne != 'S') {
    xSemaphoreGive(verrou);
    serveur.send(409, "text/plain", "Arreter le robot avant de changer de zone");
    return;
  }
  if (id != missionRecue) obstaclesMission = reprises = blocages = 0;
  missionRecue = id;
  etapeRecue = etape;
  zoneRecue = zone;
  parcelleRecue = parcelle;
  cultureRecue = culture;
  seuilZone = seuil;
  envoyerEtat();
}

void mesurerEtape() {
  if (!requeteApplication()) return;
  long id = entier("mission"), etape = entier("etape");
  xSemaphoreTake(verrou, portMAX_DELAY);
  if (id <= 0 || id != missionRecue || etape != etapeRecue || consigne != 'S' || mouvement != 'S') {
    xSemaphoreGive(verrou);
    serveur.send(409, "text/plain", "Etape non confirmee ou robot en conduite");
    return;
  }
  lireHumidite();
  envoyerEtat();
}

void recevoirCommande() {
  String commande = serveur.arg("move");
  if (commande != "S" && !requeteApplication()) return;
  if (commande.length() != 1 || !strchr("FBLRSA", commande[0]) || !commande[0]) {
    serveur.send(400, "text/plain", "Commande inconnue");
    return;
  }
  xSemaphoreTake(verrou, portMAX_DELAY);
  bool ok = appliquerOrdre(commande[0], 'W');
  xSemaphoreGive(verrou);
  serveur.sendHeader("Cache-Control", "no-store");
  serveur.send(ok ? 200 : 409, "text/plain", ok ? "OK" : "Envoyer S pour rearmer");
}

void servirHTTP(void*) {
  for (;;) {
    serveur.handleClient();
    delay(1);
  }
}

void setup() {
  Serial.begin(115200);
  Serial.println(VERSION_ROBOT);
  const int sorties[] = {IN1, IN2, IN3, IN4, TRIG, BUZZER};
  for (int broche : sorties) pinMode(broche, OUTPUT);
  initialiserPWM();
  arreter();
  digitalWrite(TRIG, LOW);
  digitalWrite(BUZZER, LOW);
  pinMode(ECHO, INPUT);
  pinMode(HUMIDITE_PIN, INPUT);
  analogReadResolution(12);
  analogSetPinAttenuation(HUMIDITE_PIN, ADC_11db);
  lireHumidite();
  verrou = xSemaphoreCreateMutex();
  if (!verrou) return;
  WiFi.mode(WIFI_AP);
  demarrage = esp_random();
  if (!WiFi.softAP(nomWiFi, motDePasse)) {
    Serial.println("Wi-Fi indisponible");
    return;
  }
  serveur.collectHeaders(entetes, 1);
  serveur.on("/status", HTTP_GET, statut);
  serveur.on("/mission", HTTP_POST, recevoirMission);
  serveur.on("/mesure", HTTP_POST, mesurerEtape);
  serveur.on("/cmd", HTTP_GET, recevoirCommande);
  serveur.begin();
  Serial.println(WiFi.softAPIP());
  xTaskCreate(servirHTTP, "HTTP", 8192, nullptr, 1, nullptr);
}

void loop() {
  if (!verrou) { delay(100); return; }
  xSemaphoreTake(verrou, portMAX_DELAY);
  if (Serial.available()) {
    int ordre = Serial.read();
    if (ordre == 'S' || ordre == 's') appliquerOrdre('S', 'U');
    if (ordre == 'A' || ordre == 'a') appliquerOrdre('A', 'U');
  }
  gererConduite(false);
  bool nouvelleMesure = phase != PIVOT && actualiserDistance();
  if (nouvelleMesure) gererConduite(true);
  if (millis() - derniereLectureHumidite >= 500) lireHumidite();
  afficherHumidite();
  if (buzzerActif && millis() - debutBip >= dureeBip) {
    digitalWrite(BUZZER, LOW);
    buzzerActif = false;
  }
  xSemaphoreGive(verrou);
  delay(1);
}
