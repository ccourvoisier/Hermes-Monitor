# Hermes Monitor v0.5.2

Widget Windows de supervision Hermes, local et distant, en Python. Aucun installateur EXE, aucune inférence IA.

Prérequis : Git et Python 3.11–3.13.
 
```bat
git clone https://github.com/ccourvoisier/Hermes-Monitor.git
cd Hermes-Monitor
install.bat
launch.bat
```

- Trois modes, dimensions mini, transparence, position et notifications.
- Découverte des profils, gateway, crons, contrôle HTTP local optionnel, CPU/RAM.
- Collecteur distant HTTPS avec token et empreinte TLS.
- Mise à jour Git depuis le widget, avec redémarrage après confirmation.
- Option de démarrage automatique : autostart.bat.

[Documentation complète](INSTALL.md). Les anciennes releases EXE éventuelles sont historiques et ne sont plus le canal de mise à jour.

## Interface v0.5.2 (PySide6)
Trois modes : hyperréduit (150 × 24 px par défaut, quatre compteurs colorés), bandeau texte et panneau permanent avec cartes filtrables. Les zéros sont grisés ; le point indique l'état des hôtes/collecte. Une activité non observable et les agents d'un hôte hors ligne sont classés Attention. Les dernières données sont conservées en mémoire pendant la session du widget, signalées obsolètes. Les paramètres graphiques sont configurables. Survol optionnel, clic pour filtrer, retour automatique optionnel. L'historique persistant et la détection de durée d'exécution ne sont pas inclus dans cette version.

## Diagnostic de démarrage
Si le widget ne s'affiche pas, exécuter `debug.bat` dans le dossier du dépôt. La console affiche les erreurs Python, contrairement à `launch.bat` qui lance pythonw.exe.

## États de supervision
Un gateway vivant mais dégradé est signalé en Attention, sauf si un cron est en échec ou en retard (Erreur). Les cartes détaillent les états et codes techniques des plateformes, sans messages d'erreur bruts ni secrets. Un profil nommé sans trace de gateway ni cron est Non supervisé, et non présumé opérationnel. Ce statut est visible dans le panneau détaillé ; les quatre compteurs hyperréduits restent inchangés. Pour obtenir les nouveaux détails sur une VM, mettre aussi à jour son collecteur. Les dates de cron sont affichées dans le fuseau local du widget.

## Ancrage automatique
Par défaut, le widget s'ancre en haut de l'écran choisi (position précédente ou écran principal). Sous Windows, il recherche les fenêtres visibles de type widget/topmost ou bandeau fin près du bord supérieur, y compris les applications lancées après lui. Il se place à côté, avec un espacement de 6 pixels logiques, à droite si possible, à gauche sinon ; si aucun emplacement horizontal ne convient, une rangée inférieure est recherchée. Les applications maximisées ordinaires sont ignorées. Aucune fenêtre tierce n'est déplacée. L'ancrage s'adapte aux trois modes, sans déplacer périodiquement le widget pendant son survol ni un dialogue. Un déplacement manuel désactive l'ancrage ; le réactiver dans Paramètres ou depuis le menu de notification « Ancrer en haut automatiquement ». La détection repose sur les fenêtres accessibles au bureau Windows courant, et reste une heuristique (notamment pour les overlays atypiques).

## Mise à jour distante du collecteur (optionnelle)
Une seule intervention initiale sur chaque VM : arrêter HermesMonitorCollector, exécuter update.bat, relancer la tâche, puis enable-remote-update.bat sous le même compte Windows. Le script crée une seconde tâche limitée, HermesMonitorCollectorUpdate, et génère un token d'administration distinct du token de lecture. Ne jamais communiquer ce token. Dans le panneau détaillé du PC, la ligne de chaque collecteur affiche sa version et, si activé, Mettre à jour. Confirmer puis saisir le token de mise à jour (non enregistré dans le widget). La VM récupère exclusivement origin/main du dépôt officiel via fast-forward, refuse les modifications locales et redémarre le collecteur via sa tâche existante. Aucune commande ni URL arbitraire n'est acceptée, et aucun agent Hermes n'est redémarré. L'accès GitHub et pip depuis la VM est requis. La mise à jour peut interrompre temporairement le monitoring. En cas d'échec, consulter %LOCALAPPDATA%\\HermesMonitor\\collector-update.log sur la VM ; pas de rollback automatique. Pour désactiver, supprimer la tâche HermesMonitorCollectorUpdate, retirer update_token de collector.json et redémarrer le collecteur. Le token et le certificat de lecture existants sont conservés.

## Surveillance de la console Windows
Mettre à jour le widget ET le collecteur en v0.5.2 ou ultérieure. Dans Paramètres, sélectionner le collecteur distant puis Console Windows et activer l'exigence de console. Le compte attendu est le compte qui exécute le collecteur. Le PC local dispose également d'une option distincte, désactivée par défaut. Les API WTS vérifient la session console active, le compte et le verrouillage (Windows 10/11 et versions serveur modernes). Aucun nom d'utilisateur, mot de passe ni capture du bureau n'est transmis. Les états non vérifiés restent Attention ; console verrouillée, absente, inactive ou mauvais utilisateur déclenchent une erreur. Les anomalies console s'ajoutent aux compteurs rouge/orange sans compter les consoles saines comme agents. L'heure affichée correspond à la première observation de l'état par le widget depuis son démarrage, non à l'heure exacte de l'événement. Notifications configurables par machine. La tâche collecteur actuelle nécessite une ouverture de session : après fermeture de session ou avant connexion au démarrage, le PC détectera un hôte inaccessible, sans pouvoir distinguer ces causes d'une panne réseau. Aucun déverrouillage ou changement de politique Windows n'est effectué. Une console prête ne garantit pas la réussite d'une action Computer Use.
