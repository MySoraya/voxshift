# Guide utilisateur

## Lancer et arrêter
```bash
cd ~/Projects/voxshift
./scripts/start.sh --foreground      # interface (ou ./scripts/start.sh en arrière-plan)
./scripts/stop.sh                    # arrêt propre + suppression du micro virtuel
./scripts/diagnostics.sh             # rapport complet dans logs/
```

## Tableau de bord
État général, moteur actif (IA ou DSP, affiché honnêtement), micro utilisé, voix, micro virtuel, vumètres
entrée/sortie, latence estimée (calcul p50/p95, coupures), CPU/RAM.
* **📞 Mode appel** (recommandé) : crée le micro virtuel, le choisit comme micro par défaut du système et démarre le
  traitement ; à l'arrêt, votre micro habituel est rétabli. Rechargez WhatsApp Web, c'est tout.
* **Activer la transformation** : idem sans changer le micro par défaut (choix manuel dans Chrome).
* **Hauteur de voix (avant → après)** : votre hauteur et celle envoyée, mesurées en continu.
* **Voix originale** : envoie temporairement votre vraie voix dans le micro virtuel, sans couper l'appel.

## Bibliothèque vocale
Cartes par catégorie (Féminin, Masculin, Grave, Aigu, Robotique, Naturel personnalisé, Original) avec badge
**IA** / **DSP**, préécoute et sélection.
* Sur un ordinateur sans GPU, choisissez une voix marquée *temps réel* : « Féminin naturel — IA temps réel »
  (LLVC) ou les voix DSP. Les voix RVC sont plus naturelles mais demandent un GPU pour le direct ; si vous en
  activez une quand même, VoxShift bascule automatiquement et l'indique.
* **Modèles IA** : téléchargement des modèles requis (uniquement sur clic), vérifiés par SHA-256.
* **Importer un modèle RVC** : un `.pth` (et `.index` facultatif) entraîné ailleurs. Une voix de personne réelle
  exige la fiche de consentement.

## Cloner une voix (sans entraînement)
1. Bibliothèque → **Cloner une voix…**
2. Nom, « Une autre personne » (ou « Ma propre voix »), puis **Enregistrer au micro** : la personne parle
   20 à 60 s (30 s conseillées), naturellement, dans une pièce calme. Ou choisissez un fichier WAV.
3. Remplissez la **fiche de consentement** (nom, date de son accord, usage autorisé, justificatif conseillé : capture
   de son message d'accord) et cochez la déclaration.
4. **Créer la voix** : seule l'empreinte vocale (256 nombres) est enregistrée ; l'enregistrement est oublié.
5. Sur la carte de la voix : **Convertir un enregistrement…** → enregistrez votre message (ou un fichier) →
   **Convertir** → **Écouter** → **Enregistrer sous…** (`.ogg` pour l'envoyer comme fichier audio sur WhatsApp).

En ligne de commande :
```bash
.venv/bin/voxshift-cli clone create --name "Frère" --record 30 --subject "Prénom Nom" \
    --consent-date 2026-11-21 --scope "messages avec des proches informés" --declared-by "Moi"
.venv/bin/voxshift-cli clone convert --voice frere --record 15 message.ogg
```
**Limite mesurée** : ≈ 0,7 s de calcul par seconde d'audio sur ce portable, et 1 à 1,5× trop lent en flux : une voix
clonée ne peut pas servir en appel direct sur cet ordinateur. Avec une machine à GPU, le mode distant le permettra.

## Studio vocal
* Test du micro avec vumètre ; **Enregistrer 6 s** (en mémoire) ; **Écouter l'original** / **Écouter transformé**.
* Écoute en direct au casque (voix transformée ou originale) pendant que le traitement tourne.
* Réglages en direct de la voix active : mode de hauteur (relatif en demi-tons, ou hauteur cible en Hz),
  timbre (formants), suivi d'intensité, timbre de locuteur (RVC), hauteur constante (robot).
  **Enregistrer comme voix personnalisée** crée une voix dans « Naturel personnalisé ».
* **Calibration** : mesure la hauteur moyenne de votre voix ; les voix « hauteur cible » s'y adaptent
  (sinon elle est estimée en continu).

## Paramètres
Micro physique, sortie d'écoute, gains, filtre, porte de bruit, marge anti-coupure, reconnexion ; micro virtuel
(nom affiché, création, suppression/restauration, micro par défaut) ; moteur (local/distant, générateur RVC
32/40/48 kHz, estimation de hauteur RMVPE/YIN, bloc, contexte, fondu, threads, repli automatique) ; serveur
distant (hôte, port, jeton, TLS) ; confidentialité ; thème. Enregistré dans `config/user.yaml`.

## Diagnostic
Dépendances, PipeWire/WirePlumber, micros, micro virtuel (avec test de transmission), modèles (SHA-256), moteurs,
journaux en direct, rapport matériel, mesure de la voix active, export du rapport (sans aucune donnée audio).

## Commandes utiles
```bash
.venv/bin/voxshift-cli devices | voices | models list | models download
.venv/bin/voxshift-cli vmic create|status|verify|remove
.venv/bin/voxshift-cli test-route --voice naturel-feminin     # test complet du micro virtuel
.venv/bin/voxshift-cli bench --voice naturel-feminin          # mesures réelles p50/p95, CPU, RAM
.venv/bin/voxshift-cli convert --voice feminin-haute-fidelite --input in.wav out.wav
.venv/bin/voxshift-cli run --voice naturel-feminin --monitor  # sans interface
.venv/bin/voxshift-cli calibrate
```

## Confidentialité et éthique
Aucun enregistrement automatique, aucune télémétrie, aucun envoi audio sans activation explicite du mode distant,
journaux sans données vocales. N'utilisez jamais une voix pour vous faire passer pour quelqu'un ni pour tromper un
interlocuteur ; une voix de personne réelle exige son consentement documenté.
