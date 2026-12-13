// RoboAgri Esquive - ESP32 classique, brochage et protocole de la V4.
// Depuis l'application : maintenir Avancer. En autonome local : envoyer A
// au moniteur serie (115200 bauds), puis S pour arreter. Demarrage a l'arret.
// Moniteur serie 115200 bauds. /status reste compatible avec RoboAgri-Kin.
#include <Arduino.h>
#include <esp_arduino_version.h>
#include <WiFi.h>
#include <WebServer.h>

const char* nomWiFi = "RoboAgri-Kin";
const char* motDePasse = "AgriKin2026";
WebServer serveur(80);

const char* VERSION_ROBOT = "RoboAgri-V4";
long missionRecue = 0;
unsigned long obstaclesMission = 0;
uint32_t demarrage = 0;
// 1. Broches et reglages
const int ENA = 25, IN1 = 27, IN2 = 14;
const int ENB = 26, IN3 = 32, IN4 = 33;
const int TRIG = 18, ECHO = 19, BUZZER = 23, HUMIDITE_PIN = 34;
const float distanceLimite = 20.0f;
const float distanceReprise = 32.0f;
const unsigned long intervalleMesure = 70, delaiEcho = 25000;
// Un pas est une duree, pas un angle mesure. A regler sur le sol utilise.
const unsigned long dureePas = 180, stabilisation = 120, pauseRecherche = 1500;
const unsigned long delaiSecurite = 1500, dureeBip = 250;
// Positions relatives a la direction initiale, de chaque cote de l'obstacle.
const int positions[] = {1, -1, 2, -2, 3, -3};
const int nombrePositions = sizeof(positions) / sizeof(positions[0]);

// Vitesse PWM faible pour les premiers essais (0 a 255).
const int VITESSE_STANDARD = 65;
const int VITESSE_PIVOT = 75;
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

enum Phase { CONDUITE, FREINAGE, PIVOT, OBSERVATION, BLOQUE };
Phase phase = CONDUITE;
char consigne = 'S', mouvement = 'S';
bool pilotAuto = false;
bool autonomeSerie = false;
int orientationInitiale = -1, prochainePosition = 0;
int mesuresLibres = 0, echosAbsents = 0;
unsigned long dureeRotation = 0;
float distanceAvant = -1;
unsigned long dernierOrdre = 0, derniereMesure = 0, debutPhase = 0;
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
  ecrireVitesse(0);
  digitalWrite(IN1, LOW);
  digitalWrite(IN2, LOW);
  digitalWrite(IN3, LOW);
  digitalWrite(IN4, LOW);
  mouvement = 'S';
}

void commanderMoteurs(char ordre) {
  if (ordre == mouvement) return;
  arreter();
  if (ordre == 'S') return;
  bool avantA = (ordre == 'F' || ordre == 'R');
  bool avantB = (ordre == 'F' || ordre == 'L');
  avantA = avantA != INVERSER_A;
  avantB = avantB != INVERSER_B;
  digitalWrite(IN1, avantA);
  digitalWrite(IN2, !avantA);
  digitalWrite(IN3, avantB);
  digitalWrite(IN4, !avantB);
  bool rotation = (ordre == 'L' || ordre == 'R');
  ecrireVitesse(rotation ? VITESSE_PIVOT : VITESSE_STANDARD);
  mouvement = ordre;
}

void annulerConduite() {
  arreter();
  consigne = 'S';
  phase = CONDUITE;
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
  return humiditePourcentage < SEUIL_IRRIGATION
           ? "Irrigation recommandee"
           : "Pas d'irrigation necessaire";
}

void afficherHumidite() {
  if (millis() - dernierAffichageHumidite < intervalleAffichage) return;
  dernierAffichageHumidite = millis();
  Serial.printf("GPIO34 brut=%d min=%d max=%d | %s", humiditeBrute,
                minimumBrut, maximumBrut, obtenirEtatHumidite());
  if (humiditeValide) Serial.printf(" | %d %%", humiditePourcentage);
  Serial.println();
}

// 4. Balayer avec les roues et le capteur fixe.
void commencerRecherche() {
  arreter();
  orientationInitiale = -orientationInitiale;
  prochainePosition = 0;
  mesuresLibres = 0;
  phase = FREINAGE;
  debutPhase = millis();
}

void tournerVersPositionSuivante() {
  if (prochainePosition == nombrePositions) {
    phase = BLOQUE;
    debutPhase = millis();
    mesuresLibres = 0;
    return;
  }
  int ancienne = prochainePosition == 0 ? 0 : positions[prochainePosition - 1];
  int ecart = orientationInitiale * (positions[prochainePosition] - ancienne);
  ++prochainePosition;
  dureeRotation = abs(ecart) * dureePas;
  commanderMoteurs(ecart > 0 ? 'R' : 'L');
  phase = PIVOT;
  debutPhase = millis();
}

void gererConduite(bool nouvelleMesure) {
  if (!autonomeSerie && consigne != 'S' &&
      (millis() - dernierOrdre >= delaiSecurite ||
       (pilotAuto && WiFi.softAPgetStationNum() == 0))) {
    pilotAuto = false;
    annulerConduite();
    return;
  }
  if (consigne != 'F') return;

  if (phase == FREINAGE) {
    if (millis() - debutPhase >= stabilisation) tournerVersPositionSuivante();
    return;
  }
  if (phase == PIVOT) {
    if (millis() - debutPhase >= dureeRotation) {
      arreter();
      phase = OBSERVATION;
      debutPhase = millis();
      mesuresLibres = 0;
      echosAbsents = 0;
    }
    return;
  }
  if (!nouvelleMesure) return;

  if (phase == CONDUITE) {
    if (distanceAvant < 0) {
      arreter();
    } else if (distanceAvant <= distanceLimite) {
      ++obstaclesMission;
      declencherBip();
      commencerRecherche();
    } else {
      commanderMoteurs('F');
    }
    return;
  }

  // Ne lire que les echos declenches apres l'arret et la stabilisation.
  if (millis() - debutPhase < stabilisation ||
      derniereMesure - debutPhase < stabilisation) return;

  if (distanceAvant >= distanceReprise) {
    if (++mesuresLibres >= 2) {
      phase = CONDUITE;
      commanderMoteurs('F');
    }
    return;
  }
  mesuresLibres = 0;
  if (phase == BLOQUE) {
    // Si la sonde ne repond plus, rester immobile. Sinon relancer un balayage.
    if (distanceAvant >= 0 && millis() - debutPhase >= pauseRecherche) commencerRecherche();
    return;
  }
  if (distanceAvant < 0 && ++echosAbsents < 3) return;
  tournerVersPositionSuivante();
}

// 5. Serveur web
void ajouterEntetesCORS() {
  serveur.sendHeader("Access-Control-Allow-Origin", "*");
  serveur.sendHeader("Access-Control-Allow-Methods", "GET, OPTIONS");
  serveur.sendHeader("Access-Control-Allow-Headers", "Content-Type");
  serveur.sendHeader("Access-Control-Allow-Private-Network", "true");
  serveur.sendHeader("Cache-Control", "no-store");
}

void gererOptions() {
  ajouterEntetesCORS();
  serveur.send(204, "text/plain", "");
}

void envoyerEtat(long etape) {
  ajouterEntetesCORS();
  String json = "{\"etat\":\"ESP32 connecte\",\"distance_cm\":";
  json += distanceAvant < 0 ? String("null") : String(distanceAvant, 1);
  json += ",\"capteur_connecte\":";
  // Contrat Django : un pourcentage absent exige capteur_connecte=false.
  // etat_humidite precise la cause, y compris une saturation.
  json += humiditeValide ? "true" : "false";
  json += ",\"humidite_sol\":";
  json += humiditeValide ? String(humiditePourcentage) : String("null");
  json += ",\"humidite_brute\":";
  json += String(humiditeBrute);
  json += ",\"etat_humidite\":\"";
  json += obtenirEtatHumidite();
  json += "\",\"recommandation\":\"";
  json += obtenirRecommandation();
  json += "\",\"mouvement\":\"";
  json += mouvement;
  json += "\",\"pilote_auto\":";
  json += pilotAuto ? "true" : "false";
  json += ",\"vitesse\":";
  json += String(mouvement == 'S' ? 0 :
                 (mouvement == 'L' || mouvement == 'R') ? VITESSE_PIVOT : VITESSE_STANDARD);
  json += ",\"evitement\":\"";
  const char* phases[] = {"conduite", "freinage", "pivot", "observation", "bloque"};
  json += phases[phase];
  json += "\",\"version\":\"";
  json += VERSION_ROBOT;
  json += "\",\"variante\":\"Esquive";
  json += "\",\"brut_min\":" + String(minimumBrut);
  json += ",\"brut_max\":" + String(maximumBrut);
  json += ",\"adc_sec\":" + String(valeurSolSec);
  json += ",\"adc_humide\":" + String(valeurSolHumide);
  json += ",\"mission\":" + String(missionRecue);
  json += ",\"obstacles\":" + String(obstaclesMission);
  json += ",\"demarrage\":" + String(demarrage);
  json += ",\"etape\":" + String(etape);
  json += "}";
  serveur.send(200, "application/json", json);
}

// Les identifiants sont des entiers Django positifs, transmis en decimal.
long identifiant(const char* nom) {
  String texte = serveur.arg(nom);
  if (!texte.length() || texte.length() > 10) return 0;
  long valeur = 0;
  for (size_t i = 0; i < texte.length(); ++i) {
    int chiffre = texte[i] - '0';
    if (chiffre < 0 || chiffre > 9 || valeur > (2147483647L - chiffre) / 10) return 0;
    valeur = valeur * 10 + chiffre;
  }
  return valeur;
}

void recevoirMission() {
  long id = identifiant("mission");
  if (!id) { serveur.send(400, "text/plain", "Mission invalide"); return; }
  if (id != missionRecue) obstaclesMission = 0;
  missionRecue = id;
  envoyerEtat(0);
}

void mesurerEtape() {
  long id = identifiant("mission"), etape = identifiant("etape");
  if (!id || !etape || id != missionRecue || consigne != 'S' || mouvement != 'S') {
    serveur.send(409, "text/plain", "Mission non recue ou robot en conduite");
    return;
  }
  lireHumidite();
  envoyerEtat(etape);
}

void recevoirCommande() {
  ajouterEntetesCORS();
  String commande = serveur.arg("move");
  if (commande != "F" && commande != "B" && commande != "L" &&
      commande != "R" && commande != "S" && commande != "A") {
    serveur.send(400, "text/plain", "Commande absente ou inconnue");
    return;
  }

  char ordre = commande.charAt(0);
  Serial.print("Commande recue : ");
  Serial.println(ordre);
  autonomeSerie = false;  // Une commande Wi-Fi valide reprend la main.
  dernierOrdre = millis();

  // A = pilote automatique : le robot avance et evite les obstacles seul,
  // tant que la commande A est renouvelee dans le delai de securite.
  if (ordre == 'A') {
    if (!pilotAuto) {
      annulerConduite();
      pilotAuto = true;
      consigne = 'F';
      Serial.println("Pilote automatique active");
    }
    serveur.send(200, "text/plain", "Pilote automatique active");
    return;
  }

  // Tout ordre manuel reprend la main et coupe le pilote automatique.
  if (pilotAuto) {
    pilotAuto = false;
    annulerConduite();
    Serial.println("Pilote automatique desactive");
  }

  if (ordre == 'S') {
    annulerConduite();
  } else if (ordre != consigne) {
    // Le rappel de la touche maintenue ne doit pas relancer un robot bloque.
    annulerConduite();
    consigne = ordre;
    // L'avance attend une nouvelle mesure dans la boucle principale.
    if (ordre != 'F') commanderMoteurs(ordre);
    else {
      // Forcer une mesure fraiche pour repondre rapidement a F.
      derniereMesure = millis() - intervalleMesure;
    }
  }
  serveur.send(200, "text/plain", "Commande recue");
}

void setup() {
  Serial.begin(115200);
  Serial.println("RoboAgri Esquive - protocole V4 | serie : A = demarrer, S = arreter");
  const int sorties[] = {IN1, IN2, IN3, IN4, TRIG, BUZZER};
  for (int broche : sorties) pinMode(broche, OUTPUT);
  initialiserPWM();  // ENA et ENB sont pilotees en PWM
  arreter();
  digitalWrite(TRIG, LOW);
  digitalWrite(BUZZER, LOW);
  pinMode(ECHO, INPUT);
  pinMode(HUMIDITE_PIN, INPUT);
  analogReadResolution(12);
  analogSetPinAttenuation(HUMIDITE_PIN, ADC_11db);
  lireHumidite();

  WiFi.mode(WIFI_AP);
  demarrage = esp_random();
  if (!WiFi.softAP(nomWiFi, motDePasse)) {
    Serial.println("Impossible de creer le reseau Wi-Fi.");
    return;
  }
  serveur.on("/status", HTTP_OPTIONS, gererOptions);
  serveur.on("/status", HTTP_GET, []() { envoyerEtat(0); });
  serveur.on("/mission", HTTP_POST, recevoirMission);
  serveur.on("/mesure", HTTP_POST, mesurerEtape);
  serveur.on("/cmd", HTTP_OPTIONS, gererOptions);
  serveur.on("/cmd", HTTP_GET, recevoirCommande);
  serveur.begin();
  Serial.println(WiFi.softAPIP());
}

void lireCommandeSerie() {
  while (Serial.available()) {
    int ordre = Serial.read();
    if (ordre == 'S' || ordre == 's') {
      autonomeSerie = false;
      pilotAuto = false;
      annulerConduite();
    } else if ((ordre == 'A' || ordre == 'a') && !autonomeSerie) {
      annulerConduite();
      autonomeSerie = true;
      pilotAuto = true;
      consigne = 'F';
      derniereMesure = millis() - intervalleMesure;
    }
  }
}

void loop() {
  lireCommandeSerie();
  gererConduite(false);  // Verifier les delais avant de traiter la requete.
  serveur.handleClient();
  bool nouvelleMesure = actualiserDistance();
  gererConduite(nouvelleMesure);
  if (millis() - derniereLectureHumidite >= 500) lireHumidite();
  afficherHumidite();
  if (buzzerActif && millis() - debutBip >= dureeBip) {
    digitalWrite(BUZZER, LOW);
    buzzerActif = false;
  }
  delay(1);
}
