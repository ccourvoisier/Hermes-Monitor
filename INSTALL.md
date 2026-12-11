# Installation Windows

## PC principal
Télécharger HermesMonitor-Setup.exe depuis Releases si disponible. Installer sous son compte Windows, sans Python ni droits administrateur. Choisir le démarrage automatique du widget si souhaité. Ouvrir Hermes Monitor depuis le menu Démarrer. Dans Paramètres, activer la surveillance locale et vérifier le répertoire Hermes (par défaut %USERPROFILE%\.hermes, ou HERMES_HOME). Port COSMA 8000 par défaut ; 0 si inutilisé.

## VM
1. Installer le même logiciel sous le compte Windows qui exécute Hermes.
2. Menu Démarrer > Configure Hermes Collector. Saisir l'adresse IP privée de la VM, le port (8765), le répertoire Hermes et le port COSMA.
3. Le script affiche URL HTTPS, token aléatoire et empreinte TLS SHA256. Il crée une tâche Windows au logon sous ce compte et la démarre immédiatement.
4. Si nécessaire, depuis PowerShell administrateur sur la VM, ouvrir uniquement pour l'IP du PC monitor :
   ~~~powershell
   New-NetFirewallRule -DisplayName "Hermes Monitor Collector" -Direction Inbound -Protocol TCP -LocalPort 8765 -RemoteAddress "IP_DU_PC_MONITOR" -Action Allow -Profile Private
   ~~~
   Adapter le profil réseau à celui de la VM. Vérifier Test-NetConnection IP_VM -Port 8765. Ne pas exposer sur Internet.
5. Sur le PC principal : Paramètres > Ajouter un collecteur ; saisir nom, URL, token et empreinte TLS. Les données arrivent après le premier cycle.
6. La tâche redémarre le collecteur à la prochaine ouverture de session. Elle n'assure pas un service avant logon ; conserver la session ouverte.

## Installation alternative (Python 3.11–3.13)
Télécharger et extraire le ZIP des sources depuis GitHub, puis depuis PowerShell dans le dossier extrait :
~~~powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install.ps1
~~~
L'installation crée un environnement virtuel et installe les dépendances dans %LOCALAPPDATA%\Programs\HermesMonitorSource. Python doit déjà être installé. Option -AutoStart. Pour une VM, lancer Configure Hermes Collector depuis Démarrer. Ne pas lancer simultanément les versions source et binaire. Le script est inspectable et la stratégie Bypass est limitée à ce processus.

## Mise à jour
Le widget affiche sa version et vérifie GitHub Releases au démarrage puis toutes les six heures. Lorsqu'une version supérieure est publiée, le bouton Télécharger ouvre sa page GitHub. Quitter le widget puis lancer le nouvel installateur. Aucun exécutable téléchargé n'est lancé automatiquement. Les paramètres et certificats sont préservés dans %LOCALAPPDATA%\HermesMonitor.
Pour une VM, arrêter la tâche HermesMonitorCollector avant mise à jour si les fichiers sont verrouillés, puis la relancer. Le collecteur se met à jour via le même installateur, indépendamment du PC.
Les binaires initiaux ne sont pas signés Authenticode. Vérifier la provenance et le SHA256 publié avant exécution.

## Sécurité et limites
- Loopback par défaut. Pour accès distant, utiliser une IP privée. TLS avec certificat auto-signé épinglé, authentification par token ; transférer l'empreinte par canal de confiance. Jamais de clé COSMA/Hermes requise.
- Le token et la clé TLS sont des fichiers du profil Windows dans %LOCALAPPDATA%\HermesMonitor : protéger ce compte et ne jamais partager ces fichiers. Les noms de profils et crons peuvent être sensibles.
- Aucun accès aux prompts, fichiers de sortie, logs détaillés, bases de sessions, clés API, ou commandes distantes.
- La santé du gateway est estimée via fichiers runtime et processus locaux ; certaines versions produiront des statuts inconnus. Le statut partagé dépend de served_profiles. L'activité inconnue reste inconnue ; un gateway vivant ne garantit pas la disponibilité du modèle.
- Les crons dépassant de 3 min leur prochaine date sont signalés, hors crons en pause, terminés ou marqués en cours. Les versions qui mettent à jour le prochain run avant exécution peuvent masquer certaines erreurs. Dates Hermes souvent UTC.
- Le nombre de sessions est celui de psutil et ne distingue pas une session RDP déconnectée. Pas de monitoring des approbations ni des tokens dans cette version.
- Le widget doit être actif pour notifier. Notifications soumises aux réglages Windows.

## Désinstallation
Quitter le widget via l'icône de notification. Supprimer la tâche collecteur si installée :
~~~powershell
Unregister-ScheduledTask -TaskName HermesMonitorCollector -Confirm:$false
~~~
Puis désinstaller l'application Windows (ou supprimer raccourcis et dossier HermesMonitorSource). Les paramètres restent conservés.

## Références Hermes
- https://github.com/NousResearch/hermes-agent/blob/main/gateway/status.py
- https://github.com/NousResearch/hermes-agent/blob/main/website/docs/developer-guide/cron-internals.md
- https://github.com/NousResearch/hermes-agent/blob/main/website/docs/user-guide/multi-profile-gateways.md
