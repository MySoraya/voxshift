# Kit LinkedIn — VoxShift

Fichiers : `anonymisation_linkedin.png`, `banniere_linkedin.png` et `technologies_linkedin.png` (1200×627, à publier ensemble), `capture_tableau_de_bord.png`,
`capture_bibliotheque_vocale.png`, `capture_studio.png` (captures réelles de l'application).

## Post principal (organisations et entrepreneurs) — à copier

Images, dans cet ordre : `anonymisation_linkedin.png`, `banniere_linkedin.png`, `technologies_linkedin.png`.

Combien de témoins se taisent par peur d'être reconnus à leur voix ? 🎙️

J'ai voulu répondre à ce problème avec la technologie.

Je vous présente VoxShift : une application qui transforme la voix en temps réel grâce à l'intelligence artificielle, directement sur un ordinateur portable ordinaire, sans carte graphique.

🕶️ Sa fonction phare : l'anonymisation protégée.
Une ONG, une radio ou une ligne d'écoute peut donner la parole à une victime, une source ou un témoin, sans que l'on puisse reconnaître sa voix. Les mots, le rythme et l'émotion restent ; l'identité disparaît.

Ce que j'ai mesuré (et pas seulement promis) :
🔹 La voix anonymisée ressemble moins à la voix d'origine qu'une autre personne (0,37 contre 0,64 sur une échelle de ressemblance)
🔹 Deux personnes différentes deviennent presque impossibles à distinguer (0,95)
🔹 Temps réel sur un simple processeur : 46 ms de calcul pour 80 ms de son
🔹 Chaque fichier produit porte une marque invisible qui prouve qu'il a été transformé, et elle résiste à la compression de WhatsApp
🔹 Un registre d'audit où toute modification est détectée, pour rendre des comptes aux partenaires et à l'autorité de protection des données

Et pour les appels : un micro virtuel en un clic, utilisable avec WhatsApp Web, Google Meet ou Discord. Le traitement est 100 % local : la voix n'est jamais envoyée à un serveur pour être transformée.

🧠 Construit sur des modèles open source (LLVC, RVC, OpenVoice, AudioSeal de Meta), avec Python, PyTorch et Qt, et vérifié par 69 tests automatisés.

👉 Je cherche une organisation partenaire pour un pilote gratuit d'un mois : ONG, radio, ligne d'écoute ou centre d'appels. Écrivez-moi en message privé.

Lien du projet en commentaire.

#Niger #IntelligenceArtificielle #ProtectionDesDonnées #Innovation #ONG #Médias #OpenSource #TechAfrique

## Premier commentaire (à publier juste après)

Le code et l'installateur : https://github.com/MySoraya/voxshift
Disponible sous Linux, version Windows en préparation.

## Ancien post (version grand public)

J'ai passé un appel WhatsApp avec une voix qui n'était pas la mienne… et tout tournait sur mon petit portable, sans carte graphique. 🎙️

Je vous présente VoxShift, une application que j'ai développée pour Linux : elle transforme la voix en temps réel grâce à l'intelligence artificielle et l'envoie dans un micro virtuel. WhatsApp Web, Google Meet ou Discord l'utilisent comme un micro normal.

Ce que je voulais prouver : on peut faire de l'IA vocale en temps réel avec le matériel qu'on a vraiment chez nous, pas seulement avec des cartes graphiques à plusieurs centaines de milliers de francs CFA.

🔹 IA en temps réel sur le processeur d'un portable : 38 ms de calcul pour 80 ms de son (mesuré)
🔹 Mode appel en un clic : le micro virtuel se crée et se règle tout seul
🔹 100 % local : pas de cloud, pas de compte, aucune conversation enregistrée
🔹 Réduction de bruit intégrée
🔹 Clonage de voix uniquement avec le consentement écrit de la personne, imposé par l'application

🧠 Les modèles open source qui rendent ça possible (merci à leurs auteurs !) :
• LLVC (Koe AI) : conversion de voix en temps réel sur processeur
• RVC v2 : conversion haute fidélité
• HuBERT et RMVPE : compréhension de la parole et de l'intonation
• OpenVoice V2 (MyShell) : clonage de timbre à partir de 30 secondes de voix
• Applio : entraînement de nouvelles voix sur GPU
Tous sous licence MIT.

⚙️ Ma stack : Python, PyTorch, PySide6 (Qt), PipeWire, NumPy/SciPy, ONNX Runtime, pytest.
Mon travail : faire tourner ces modèles ensemble en temps réel sur un portable sans GPU, créer le micro virtuel automatiquement, ajouter la réduction de bruit, le chargement sécurisé des modèles et le consentement obligatoire pour le clonage, le tout vérifié par 62 tests automatisés.

Disponible sous Linux, version Windows en préparation.

Ce projet m'a appris énormément : traitement du signal, IA, audio sous Linux… et surtout l'importance de mesurer plutôt que de promettre.

👉 Je cherche des testeurs sous Linux et des retours de développeurs. Lien en commentaire.

#Niger #IntelligenceArtificielle #OpenSource #PyTorch #Python #Linux #TechAfrique #MachineLearning

## Avant de publier
- **Passer le dépôt GitHub en public** (sinon le lien du commentaire affiche une erreur 404).
0. **Windows** : n'écrire « disponible sous Windows » qu'après un essai réel sur un PC Windows (voir docs/WINDOWS.md).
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
