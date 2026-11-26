# Anonymisation protégée

Pour protéger l'identité d'une personne qui parle : témoin, source d'un journaliste, victime appelant une
ligne d'écoute, interview à la radio. Les paroles, le rythme et l'intonation restent compréhensibles,
la voix ne permet plus de reconnaître la personne.

## Les trois protections

| Protection | Ce qu'elle fait |
|---|---|
| **Voix d'anonymisation** | « Anonyme — IA » : toute voix est convertie vers une même voix neutre (LLVC), puis légèrement modifiée au hasard. « Anonyme — léger » : méthode de référence de la recherche (coefficient de McAdams, VoicePrivacy Challenge) avec hauteur et timbre aléatoires. Les paramètres aléatoires sont tirés à chaque session et **jamais enregistrés**. |
| **Tatouage AudioSeal** | Une marque inaudible est ajoutée à chaque fichier produit (conversion, clonage). `voxshift-cli watermark detect fichier.wav` (ou Diagnostic → « Vérifier un fichier ») prouve qu'un audio a été transformé. |
| **Registre d'audit** | Démarrages et arrêts, voix utilisées, exports, voix ajoutées avec leur consentement. Chaque entrée est chaînée à la précédente (SHA-256) : une modification ou une suppression est détectée (`voxshift-cli audit verify`). Aucune donnée audio n'y figure. Export CSV pour un partenaire ou l'autorité de protection des données. |

## Mesures (Ryzen 5 7520U, sans GPU)

Similarité d'empreinte vocale (encodeur de timbre OpenVoice, 1 = même voix), sur deux personnes réelles A et B :

| | Sans anonymisation | Anonyme — IA | Anonyme — léger |
|---|---|---|---|
| A comparé à A anonymisé | — | **0,37** | 0,47 |
| Deux personnes différentes (A et B) | 0,64 | **0,95** une fois anonymisées | 0,76 une fois anonymisées |

Lecture : avec la version IA, la voix anonymisée ressemble moins à l'originale qu'une autre personne,
et deux personnes différentes deviennent presque indiscernables.

| Voix | Calcul p50 / p95 | Bloc | Temps réel | Latence estimée |
|---|---|---|---|---|
| Anonyme — IA | 34 / 46 ms | 80 ms | oui | ≈ 290 ms |
| Anonyme — léger | 4 / 5 ms | 40 ms | oui | ≈ 200 ms |

Tatouage : marque à 30,6 dB sous la voix ; détection 1,000 sur un fichier tatoué, 0,000 sur l'original ;
**1,000 après compression Opus 32 kbit/s** (type WhatsApp), 0,945 à 16 kbit/s.

## Limites
- La mesure utilise un encodeur de timbre, pas un système de reconnaissance du locuteur professionnel :
  elle montre une tendance forte, pas une garantie absolue. Le contenu des paroles (nom cité, lieu) n'est pas
  anonymisé : à la personne d'y veiller.
- Le tatouage s'applique aux **fichiers** produits ; le flux en direct d'un appel n'est pas tatoué.
- Le registre détecte une modification ou une suppression au milieu ; une troncature des dernières entrées
  se repère en conservant le dernier numéro d'entrée exporté.
