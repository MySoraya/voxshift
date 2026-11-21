# Utilisation avec WhatsApp Web

## Principe (et ce que VoxShift ne fait pas)
VoxShift **ne contrôle pas WhatsApp** et ne modifie ni son protocole ni ses mécanismes de sécurité. Il crée un
périphérique audio standard, « VoxShift Microphone », que Chrome utilise comme n'importe quel micro. Tout le reste
(chiffrement, appel) est géré par WhatsApp Web, inchangé.

## Étapes
1. VoxShift : **Activer la transformation** (le micro virtuel apparaît dans le système).
2. Chrome → `web.whatsapp.com` → icône à gauche de l'adresse → **Paramètres du site** → Microphone :
   **VoxShift Microphone**. Alternative globale : `chrome://settings/content/microphone`.
3. Rechargez l'onglet WhatsApp si le micro n'apparaît pas (Chrome rafraîchit la liste à l'ouverture d'un flux).
4. Passez l'appel. Le bouton **Voix originale** de VoxShift rebascule sans couper l'appel.
5. Après l'appel : fermez VoxShift (ou `./scripts/stop.sh`) ; le micro virtuel disparaît, vos réglages audio
   d'origine sont restaurés.

## Limites connues sous Linux
* **Appels sur WhatsApp Web** : selon le compte et la version, WhatsApp peut limiter les appels dans le navigateur.
  Si l'option d'appel n'apparaît pas, VoxShift ne peut pas l'ajouter. Le micro reste utilisable par toute autre
  application (Google Meet, Jitsi, Discord web, enregistreur…).
* **Traitements WebRTC** : Chrome applique annulation d'écho, réduction de bruit et contrôle de gain au micro choisi.
  Ils peuvent légèrement modifier la voix transformée ; c'est le comportement normal du navigateur.
* **Latence** : l'interlocuteur entend la voix avec le retard de VoxShift (≈ 175 ms en DSP, ≈ 240 ms avec l'IA LLVC
  sur ce portable) en plus de celui du réseau.
* **Casque conseillé** : si vous vous écoutez (Studio) sur haut-parleurs, le micro capte la sortie (Larsen).
* **Flatpak/Snap** : une version de Chrome en bac à sable voit les micros via le portail PipeWire ; s'il manque,
  utilisez le Chrome `.deb` (c'est le cas sur cet ordinateur).
* **Redémarrage de PipeWire** : le micro virtuel disparaît ; VoxShift le signale et le recrée au prochain démarrage
  du traitement.
* **Bluetooth** : un casque Bluetooth en mode « mains libres » (HFP) dégrade la qualité ; préférez un micro filaire.
