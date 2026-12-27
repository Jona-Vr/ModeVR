# ModeVR · 1.0 bêta 1 / beta 1

**Half-Life: Alyx · Quest 3 · Windows 11 x64**  
Français ci-dessous. [English guide](#english-guide).

Un profil temporaire pour les personnes dont le jeu devient soudainement saccadé ou se fige après quelques minutes. Il réduit la charge de rendu, prépare la liaison au casque et restaure les paramètres à la sortie. C’est une initiative communautaire indépendante de Valve, Meta, NVIDIA et MSI. Aucun fichier du jeu, pilote ou logiciel MSI n’est fourni.

## Avant de lancer

- **Prévoir** un PC sous Windows 11 x64, [Python pour Windows](https://www.python.org/downloads/windows/) 3.11 ou supérieur en 64 bits avec `py.exe`, `pythonw.exe` et Tk, Steam, SteamVR, Half-Life: Alyx et un Quest 3. Aucun paquet Python supplémentaire. Versions essayées sur le PC de référence avec Python 3.14.3.
- **Initialiser** SteamVR et Alyx au moins une fois, puis les fermer. Utiliser une bibliothèque Steam sur un disque local et un compte Windows standard, sans lancer les scripts comme administrateur.
- **Quest Link USB** est le mode de référence. Installer et configurer le logiciel Meta sur le PC, vérifier le câble et régler le casque à 72 Hz pour reproduire l’essai. La fréquence reste un réglage manuel. Le lanceur attend le client Meta à son emplacement habituel dans Program Files.
- **Steam Link Wi-Fi** est une variante expérimentale. Utiliser l’application Steam Link du casque sur le même réseau que Steam. Garder Quest Link déconnecté. Cette variante laisse les réglages Meta intacts. Le contrôle des fichiers a été testé, la partie Wi-Fi reste à valider.
- **Préparer le PC** sur secteur, sur une surface dure et ventilée. Sauvegarder le travail et copier les fichiers de configuration si nécessaire. Si le PC chauffe anormalement hors jeu, s’éteint ou émet un bruit mécanique, arrêter les essais et contrôler le refroidissement. Voir [les recommandations de MSI](https://www.msi.com/support/technical_details/NB_Overheating).

## Premier essai en quatre étapes

1. Extraire **tout** le ZIP dans un dossier local court et accessible en écriture. Conserver les fichiers ensemble. Lire le code avant exécution. Ne jamais désactiver les protections de Windows pour lancer ce programme.
2. Fermer Alyx et SteamVR. Déconnecter Quest Link. Lancer **Verifier-Check.cmd**. Le contrôle USB ne lance aucun jeu et ne modifie aucun réglage. Une ligne « MSI Cooler Boost N/A » indique seulement que cette option est indisponible. Pour le Wi-Fi, utiliser le contrôle intégré du menu.
3. Ouvrir **ModeVR.cmd**, choisir la liaison et cliquer sur **Activer**. Pour un premier essai, laisser les options décochées. Le menu se ferme pendant la préparation. Attendre l’invite avant de connecter le casque. En USB, activer Quest Link, garder le casque sur la tête et attendre SteamVR. En Wi-Fi, ouvrir Steam Link dans le casque. Lancer Alyx soi-même une fois SteamVR prêt.
4. Quitter Alyx **puis SteamVR**. Le retour automatique intervient après environ 90 s sans processus VR. Pour annuler, utiliser **Retour-Restore.cmd** ou **Restaurer** dans le menu. Le profil attend la fermeture d’Alyx pour rétablir son fichier vidéo. Ne pas déplacer ni supprimer le dossier pendant la session.

## Modifications et limites

| Fonction | Effet attendu | Contrepartie possible |
|---|---|---|
| Profil de base | Plafond de 75 % pour la résolution SteamVR du jeu. SteamVR Home désactivé pendant la session. | Netteté réduite. Une résolution déjà inférieure est conservée. |
| Vidéo d’Alyx | Jusqu’à 15 options existantes allégées, dont textures plafonnées à 2 048 px, ombres, particules, effets et brouillard. | Textures et effets moins détaillés. Le nombre de modifications dépend du fichier initial. |
| Quest Link USB | Demande une largeur d’encodage maximale de 3 456 px avant connexion. | La valeur effective dépend du logiciel Meta. Elle peut nécessiter une nouvelle connexion. |
| Alimentation, facultatif | Copie temporaire du profil Haute performance, minimum processeur de 5 % et plafond de 3,6 GHz sur secteur. | Consommation, chaleur ou performances différentes. Certains PC ne proposent pas ce profil ou ignorent les limites. |
| Notifications, facultatif | Demande le mode silencieux et la coupure globale des notifications Windows. | Des alertes peuvent être manquées. Un refus de Windows n’annule pas la préparation VR. |
| Captures, facultatif | Active le mode Jeu Windows et réduit les captures. Si disponible, demande aussi la pause des temps forts, du replay et des statistiques NVIDIA hors enregistrement. | Clips automatiques indisponibles. L’intégration dépend de la version de NVIDIA App. |
| OneDrive et Overwolf, facultatifs | Demande une fermeture normale et réagit aux nouvelles fenêtres reconnues. Tente de relancer les applications initialement présentes. | Terminer la synchronisation manuellement avant de cocher OneDrive. Une application sans fenêtre peut rester active. |
| Android Studio, facultatif | Tente de bloquer les nouveaux lancements depuis le chemin standard pendant la session. | L’application peut temporairement refuser de démarrer. Les fenêtres déjà ouvertes sont préservées. |
| Cooler Boost, facultatif | Voir ci-dessous. | Ventilation nettement plus bruyante. |

La version communautaire laisse les navigateurs, les émulateurs et les outils de compilation ouverts. Elle ne modifie ni le BIOS, ni les pilotes, ni les protections thermiques, ni l’antivirus. Elle n’installe aucun service ni tâche planifiée. Les choix facultatifs sont remis à zéro à chaque ouverture.

### Cas particulier de Cooler Boost

L’option automatique cible uniquement le **MSI Sword 16 HX B14VGKG** et les cinq modules MSI Center dont les empreintes correspondent au code. Version de référence de MSI Center 2.0.77.0. Si l’option est grisée, ne pas forcer son activation ou remplacer les empreintes. Utiliser les commandes du fabricant si elles sont prises en charge.

Le bouton **Test ventilation** effectue un essai hors VR. Le compilateur .NET Framework x86 de Windows doit être présent. Le programme construit localement `ModeVR.CoolerBoost.exe` à partir de `CoolerBoost.cs` dans un dossier temporaire sous `%LOCALAPPDATA%\ModeVR-Community`. Cet auxiliaire non signé utilise une interface interne de MSI et nécessite une confirmation Windows. Aucun programme MSI n’est redistribué. Ne donner l’autorisation que si l’on a vérifié la source et le programme demandé. Le refus laisse le profil VR continuer sans cette commande.

Si Cooler Boost était actif, il reste actif. S’il a été activé par le profil, l’auxiliaire demande sa désactivation au retour. En cas d’arrêt brutal ou de message d’erreur, vérifier l’état dans MSI Center. Ne pas changer de scénario MSI pendant l’essai. Un réglage manuel reste à rétablir manuellement.

## Retour, diagnostic et confidentialité

- Les valeurs précédentes sont consignées localement avant modification. Le profil écrit une entrée de reprise unique `ModeVRCommunity_Retour` dans le dossier RunOnce du registre de l’utilisateur. Elle est retirée au retour normal. En cas d’interruption, conserver le dossier et lancer **Retour-Restore.cmd** après avoir fermé la VR. Si nécessaire, refaire cette opération après reconnexion à Windows. Vérifier la ventilation séparément.
- Les données sont dans `%LOCALAPPDATA%\ModeVR-Community`. `session.json` indique une session ou une restauration en attente. En cas d’échec, conserver ce fichier et consulter `mode-vr.log`. Les copies `steamvr-avant.vrsettings` et `alyx-video-avant.txt`, lorsqu’elles existent, concernent la préparation la plus récente. Vérifier les dates avant toute restauration manuelle pour ne pas effacer d’autres changements.
- Aucune mesure périodique du matériel pendant la partie. Le profil attend les événements Windows. Il lit les compteurs NVIDIA avant et après si disponibles, puis les journaux locaux de SteamVR et éventuellement de Meta. Après un retour automatique, consulter `Derniere-session-VR.txt` si la session a duré assez longtemps. Le retour manuel ne crée pas ce bilan. Les journaux du profil sont en français.
- Le programme n’envoie pas de rapport au développeur. Steam, Meta et les autres applications gardent leurs propres connexions. Ne pas publier de journal brut, nom de compte, chemin personnel, numéro de série ou sauvegarde. Partager uniquement des mesures anonymisées.
- Pour retirer le profil, fermer la VR, restaurer, vérifier que `session.json` a disparu, puis retirer le dossier extrait et, si souhaité, les rapports locaux. Aucun désinstalleur requis.

## Ce qui a été essayé

Le profil d’origine a permis une partie déclarée fluide d’environ 26 minutes avec sortie normale sur un MSI Sword 16 HX B14VGKG, i7-14700HX, RTX 4070 Laptop, 32 Go, Windows 11 et Quest 3 en USB à 72 Hz. Meta a rapporté 3 456 px. Cooler Boost était actif et le retour au mode normal a été enregistré. Une partie antérieure avait subi un gel après environ trois minutes avec le profil inactif. Plusieurs paramètres ont changé. Ce retour individuel ne permet ni d’isoler la cause ni de garantir une stabilité durable.

La version communautaire est une adaptation bêta. Les options, le lanceur et la compilation locale de la ventilation diffèrent de l’installation d’origine. Les tests hors jeu ne remplacent pas une partie sur d’autres PC. Pour reproduire les tests dans le dossier extrait, utiliser `py -3 -B -m unittest -q test_mode_vr`. Les tests simulent les changements matériels et utilisent des fichiers temporaires.

---

# English guide

**ModeVR is an independent, reversible Windows profile for Half-Life: Alyx.** It reduces rendering load and prepares the headset connection before starting SteamVR. This community beta is unaffiliated with Valve, Meta, MSI or NVIDIA. It contains no game files, drivers or vendor libraries.

## Requirements and first run

1. Use Windows 11 x64, [64-bit Python 3.11 or newer](https://www.python.org/downloads/windows/) with `py.exe`, `pythonw.exe` and Tk, Steam, SteamVR, Half-Life: Alyx and a Quest 3. Python 3.14.3 was used on the reference PC. No third-party Python packages are needed. Start SteamVR and Alyx once so the configuration files exist. Use a local Steam library.
2. Set up Meta Quest Link on the PC in its standard location. The reference setup used USB and 72 Hz. Set refresh rate manually. For the experimental Wi-Fi path, use the Steam Link app on the headset on the same network as Steam. Leave Quest Link disconnected. Only file detection has been checked for this path.
3. Use AC power and a hard, ventilated surface. If the laptop runs unusually hot at idle, shuts down or makes mechanical noises, stop and check its cooling. See [MSI’s cooling guidance](https://www.msi.com/support/technical_details/NB_Overheating). Save your work and back up your settings. Close Alyx and SteamVR, then disconnect Quest Link.
4. Extract **all** files together to a short, writable local path. Review the source. Keep Windows protections enabled. Run as a normal user. **Verifier-Check.cmd** checks USB prerequisites without launching the game or changing settings. “MSI Cooler Boost N/A” only refers to optional fan control. Wi-Fi prerequisites are checked in the launcher.
5. Open **ModeVR.cmd**, select English, choose the connection and click **Start**. Leave optional features off for a first run. The menu closes. Wait for the prompt before enabling Quest Link and wearing the headset. SteamVR starts when the video is moving. For Wi-Fi, open Steam Link on the headset instead. Launch Alyx yourself once SteamVR is ready.
6. Close Alyx and SteamVR. Automatic restoration follows approximately 90 seconds after VR processes stop. To cancel or recover, use **Retour-Restore.cmd** or **Restore** in the menu. The video file is restored once Alyx exits. Keep the extracted folder in place until restoration finishes.

## Changes and trade-offs

| Feature | Behaviour and limits |
|---|---|
| Base profile | Caps Alyx SteamVR resolution at 75%, keeps a lower value and disables SteamVR Home during the session. Up to 15 existing video settings are reduced, including a 2,048 px texture cap, shadows, fog and particles. Image sharpness and detail may decrease. |
| USB | Requests up to 3,456 px encoding width before connection. Meta may use another width. The Steam Link path leaves Meta settings alone. |
| Optional AC power plan | Duplicates High performance, requests a 5% CPU minimum and a 3.6 GHz AC ceiling. Power draw, heat and performance may change. Some PCs ignore or lack these settings. |
| Optional notifications | Requests Do Not Disturb and turns off Windows notifications. Alerts may be missed. Failure of either control does not cancel VR setup. |
| Optional capture changes | Enables Windows Game Mode, pauses Windows game capture and tries to pause NVIDIA highlights, replay and statistics when no recording is active. Availability depends on NVIDIA App. Automatic clips may be missed. |
| Optional OneDrive and Overwolf | Requests graceful exit, responds to newly opened matching windows and attempts to relaunch previously running apps. Finish syncing manually first. Background processes without a window may remain. |
| Optional Android Studio | Tries to block new launches at the standard install path until the session ends. Open projects stay open. |

Browsers, emulators and build tools are left alone. All optional settings are unchecked on each launch. The profile does not change firmware, drivers, thermal protection or antivirus settings. It installs no service or scheduled task.

### Optional MSI fan control

Only the **MSI Sword 16 HX B14VGKG** with the five matching MSI Center module hashes is eligible. Reference MSI Center version 2.0.77.0. A grey option means unavailable. Do not bypass these checks. Use the manufacturer’s controls if supported. **Fan test** runs a brief check outside VR.

The Windows x86 .NET Framework compiler builds the unsigned `ModeVR.CoolerBoost.exe` locally from `CoolerBoost.cs` in a temporary directory under `%LOCALAPPDATA%\ModeVR-Community`. Only this helper asks for administrator approval. Review the source and verify the prompt first. This relies on an internal MSI interface. A vendor update may disable compatibility. Declining lets VR continue without automatic fan control.

Fans become louder. If boost was already enabled, it stays on. Otherwise the helper requests it off at the end. Avoid changing MSI scenarios while testing. Check MSI Center after an interruption or a failed restoration. Undo manual fan changes manually.

## Recovery, privacy and evidence

Original settings are recorded locally before changes. A per-user RunOnce entry named `ModeVRCommunity_Retour` requests recovery at next sign-in if interrupted. It is removed on normal return. After a failure, close VR, keep the files and run **Retour-Restore.cmd**. Retry after signing in again if needed. Check fans separately.

In `%LOCALAPPDATA%\ModeVR-Community`, keep `session.json` until recovery is complete. Read `mode-vr.log` if needed. When available, `steamvr-avant.vrsettings` and `alyx-video-avant.txt` are recent pre-change copies. Check dates before manual recovery to avoid overwriting later edits. After successful restoration and disappearance of `session.json`, the extracted folder and local reports can be removed.

There is no periodic hardware polling during play. The profile waits on Windows events. It reads available NVIDIA counters before and after the session and existing SteamVR and Meta logs after an automatic return. Look for `Derniere-session-VR.txt` after a sufficiently long session. Manual restoration skips this report. Logs are in French. No report is sent to the developer. Steam and Meta retain their own network connections. Share anonymised data only. Keep raw logs, personal paths, serial numbers and saves private.

**Reference experience** — The original setup completed one user-reported smooth session of approximately 26 minutes with a normal exit. The system was an MSI Sword 16 HX B14VGKG, i7-14700HX, RTX 4070 Laptop, 32 GB RAM, Windows 11 and Quest 3 over USB at 72 Hz. Meta reported a 3,456 px width. Fan boost and restoration were confirmed. An earlier session had frozen after about three minutes while the profile was inactive. Several settings changed together. This does not isolate a cause or guarantee long-term stability.

The community build has a new launcher, optional modules and local fan-helper compilation. It has been checked outside the game. A real community-build session on other hardware remains unverified. Run `py -3 -B -m unittest -q test_mode_vr` in the extracted folder to repeat the offline tests with simulated hardware changes and temporary files.

