# Sécurité

Merci de **ne pas ouvrir d'issue publique** pour une faille de sécurité : utilisez le signalement privé de GitHub
(onglet *Security* → *Report a vulnerability*). Réponse sous 7 jours.

Points sensibles du projet : chargement des modèles (`voice_engine/model_loader.py` : `weights_only` et liste blanche),
mode distant (`remote/`), voix de personnes réelles (consentement), registre d'audit.
