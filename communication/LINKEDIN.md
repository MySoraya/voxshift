# Kit LinkedIn — VoxShift

Fichiers : `banniere_linkedin.png` (1200×627, format recommandé), `capture_tableau_de_bord.png`,
`capture_bibliotheque_vocale.png`, `capture_studio.png` (captures réelles de l'application).

## Post (à copier)

J'ai passé un appel WhatsApp avec une voix qui n'était pas la mienne… et tout tournait sur mon petit portable, sans carte graphique. 🎙️

Je vous présente VoxShift, une application que j'ai développée pour Linux : elle transforme la voix en temps réel grâce à l'intelligence artificielle et l'envoie dans un micro virtuel. WhatsApp Web, Google Meet ou Discord l'utilisent comme un micro normal.

Ce que je voulais prouver : on peut faire de l'IA vocale en temps réel avec le matériel qu'on a vraiment chez nous, pas seulement avec des cartes graphiques à plusieurs centaines de milliers de francs CFA.

🔹 IA en temps réel sur le processeur d'un portable : 38 ms de calcul pour 80 ms de son (mesuré)
🔹 Mode appel en un clic : le micro virtuel se crée et se règle tout seul
🔹 100 % local : pas de cloud, pas de compte, aucune conversation enregistrée
🔹 Réduction de bruit intégrée
🔹 Clonage de voix uniquement avec le consentement écrit de la personne, imposé par l'application

Sous le capot : Python, PyTorch, PipeWire et des modèles open source (LLVC, RVC, OpenVoice) que j'ai adaptés pour tourner sans GPU, avec 58 tests automatisés.

Ce projet m'a appris énormément : traitement du signal, IA, audio sous Linux… et surtout l'importance de mesurer plutôt que de promettre.

👉 Je cherche des testeurs sous Linux et des retours de développeurs. Lien en commentaire.

#Niger #IntelligenceArtificielle #Linux #OpenSource #TechAfrique #Python #Innovation

## Avant de publier
1. **Mettre le code en ligne** (GitHub) avec une licence, sinon ne pas écrire « open source ». Joindre à la
   *release* le fichier `dist/VoxShift-0.2.0-installer.run` et son `.sha256`. Mettre le lien en premier commentaire.
2. **Vidéo de 30 à 45 s** (les vidéos touchent plus de monde) — enregistrement d'écran GNOME : Ctrl+Alt+Maj+R.
   - 0-5 s : « Écoutez ma vraie voix… » (voix originale)
   - 5-20 s : clic sur une voix, même phrase transformée, la carte « Hauteur de voix » change à l'écran
   - 20-35 s : Mode appel → WhatsApp Web → appel
   - 35-45 s : « Sans carte graphique, 100 % local. Lien en commentaire. »
   Utiliser **votre propre voix** ; la voix de votre frère seulement s'il accepte aussi qu'elle soit publiée.
3. **Publier** du mardi au jeudi en matinée, répondre aux commentaires dans la première heure.
4. **Partager** dans les communautés tech et incubateurs du Niger, et les réseaux des concours auxquels vous avez
   participé ; écrire ensuite un article technique (« de l'IA vocale sans GPU : ce que j'ai mesuré »).
