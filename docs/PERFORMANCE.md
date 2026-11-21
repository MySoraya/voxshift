# Performances mesurées

Machine : AMD Ryzen 5 7520U (4 cœurs / 8 threads, Zen 2, AVX2), 13 Go RAM, sans GPU, Ubuntu 24.04,
PipeWire 1.0.5, PyTorch 2.15 CPU. VS Code et Chrome ouverts pendant les mesures (≈ 1 cœur occupé).
Commande : `voxshift-cli bench --voice <id> --seconds 20 --input assets/samples/demo_voices_sp0307.wav`
(résultats bruts JSON dans `docs/bench/`).

| Voix | Moteur | Bloc | Calcul p50 | Calcul p95 | RTF p95 | Temps réel | Latence estimée* | CPU machine | RAM |
|---|---|---|---|---|---|---|---|---|---|
| naturel-feminin | LLVC (IA) | 80 ms | 29,7 ms | 37,7 ms | 0,47 | oui | ≈ 243 ms | 37 % | 443 Mo |
| dsp-feminin | DSP | 40 ms | 2,8 ms | 3,4 ms | 0,09 | oui | ≈ 176 ms | 13 % | 339 Mo |
| robotique | DSP | 40 ms | 0,8 ms | 1,1 ms | 0,03 | oui | ≈ 174 ms | 13 % | 338 Mo |
| feminin-haute-fidelite | RVC v2 32k affiné (IA) | 250 ms | 689 ms | 745 ms | 2,98 | **non** | — | 37 % | 1,4 Go |

\* Latence estimée = retard algorithmique + calcul p50 + marge anti-coupure (60 ms) + tampons serveur (~30 ms).
Test réel sur PipeWire 1.0.5 (2026-11-21, `voxshift-cli test-route --voice naturel-feminin`) : la voix IA ressort
de « VoxShift Microphone » avec une corrélation d'enveloppe de 0,968 avec la sortie attendue, niveau −20 dBFS,
calcul p50 31 ms / p95 41 ms, 1 micro-coupure au démarrage. Décalage brut mesuré 480 ms dont 300 ms d'avance
volontaire de l'enregistreur de test : latence de la chaîne ≈ 0,2 s (mesure approximative, hors micro physique
et hors réseau WhatsApp).

Autres mesures :
* LLVC selon les threads (bloc 100 ms) : 4 threads p95 60,9 ms ; 3 threads 34,6 ms ; 2 threads 38,0 ms → 3 par défaut.
* RVC 40k : HuBERT 182 ms, RMVPE 136 ms, synthèse 329 ms pour un bloc de 250 ms (contexte 1 s).
* OpenVoice V2 : 3,4 s d'audio converties en 2,2-2,35 s ; similarité d'empreinte avec la cible 0,65 → 0,83.
* Conversion vérifiée objectivement : LLVC fait passer une voix masculine de 139 Hz à 274 Hz (RMVPE).

Non encore mesuré : qualité perceptive (MOS), stabilité sur plusieurs minutes avec un appel Chrome actif,
utilisation GPU (aucun GPU disponible).
