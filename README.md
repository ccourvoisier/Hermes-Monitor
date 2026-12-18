# Hermes Monitor v0.6.0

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

## Supervision sans session en 0.6.0

Le [mode autonome](INSTALL.md#mode-autonome) ajoute deux services Windows facultatifs. Le PC assure les contrôles, le journal et les envois Slack même avant connexion. Le collecteur de la VM répond dès le démarrage de Windows et contrôle la console sans déverrouiller la session. Le widget conserve l’affichage, les notifications Windows, la configuration, les simulations et l’administration distante.

Mettre à jour les deux installations puis activer chaque service une fois avec Windows PowerShell 5.1 en administrateur. Pour Hyper-V, les deux opérations peuvent s’effectuer depuis l’hôte. La mise à jour seule conserve le mode classique. Le PC doit rester allumé et hors veille.

## Simuler un incident en 0.5.7

Mettre à jour uniquement le widget du PC. Dans **Incidents → Simuler un incident**, choisir une machine, un scénario et une durée. Le widget propose huit scénarios et affiche le compte à rebours. La simulation reste locale par défaut. Les notifications facultatives Windows et Slack portent la mention `[TEST]`.

Le test laisse la VM, le pare-feu, les incidents réels et les statistiques de disponibilité intacts. [Tester une alerte et le retour à la normale](INSTALL.md#simuler-un-incident).

## Incidents et disponibilité en 0.5.6

Dans le panneau permanent, **Incidents** donne accès à l’historique, à la durée des incidents, aux acquittements, à la maintenance par machine, aux envois Slack et à la disponibilité mesurée sur 24 h et 7 jours. Les rappels Slack sont facultatifs.

Le journal fonctionne avec les anciens collecteurs. Pour distinguer un échec DNS d’un problème de connectivité TCP, mettre à jour le collecteur puis activer les deux contrôles depuis le PC. [Procédure et interprétation des résultats](INSTALL.md#incidents-et-disponibilité-en-056).

## Notifications Slack

Depuis le widget Windows, ouvrir **Paramètres → Notifications Slack**. Un webhook entrant suffit pour envoyer les alertes du PC et des collecteurs sélectionnés dans un canal. Les envois sont désactivés par défaut. Le collecteur 0.5.4 reste compatible et la plateforme Slack du Gateway Hermes peut rester désactivée.

En mode classique, garder le widget ouvert. Le service PC prend le relais en mode autonome. Le PC doit rester éveillé et connecté pour envoyer les alertes. [Configurer le canal et tester les alertes sur le téléphone](INSTALL.md#notifications-slack).

## Interface v0.6.0 (PySide6)
Trois modes : hyperréduit (150 × 24 px par défaut, quatre compteurs colorés), bandeau texte et panneau permanent avec cartes filtrables. Les zéros sont grisés ; le point indique l'état des hôtes/collecte. Une activité non observable et les agents d'un hôte hors ligne sont classés Attention. Les dernières données sont conservées en mémoire pendant la session du widget, signalées obsolètes. Les paramètres graphiques sont configurables. Survol optionnel, clic pour filtrer, retour automatique optionnel. Le bouton **Incidents** ouvre le journal local. Le point de santé passe au rouge si un contrôle réseau échoue. Les compteurs restent dédiés aux agents et aux anomalies de console.

## Diagnostic de démarrage
Si le widget ne s'affiche pas, exécuter `debug.bat` dans le dossier du dépôt. La console affiche les erreurs Python, contrairement à `launch.bat` qui lance pythonw.exe.

## États de supervision
Un gateway vivant mais dégradé est signalé en Attention, sauf si un cron est en échec ou en retard (Erreur). Les cartes détaillent les états et codes techniques des plateformes, sans messages d'erreur bruts ni secrets. Un profil nommé sans trace de gateway ni cron est Non supervisé, et non présumé opérationnel. Ce statut est visible dans le panneau détaillé ; les quatre compteurs hyperréduits restent inchangés. Pour obtenir les nouveaux détails sur une VM, mettre aussi à jour son collecteur. Les dates de cron sont affichées dans le fuseau local du widget.

## Ancrage automatique
Par défaut, le widget s'ancre en haut de l'écran choisi, à 75 % de sa largeur (à droite du centre). Le centre horizontal est mémorisé et reste identique lors des changements de mode, dans les limites de l'écran. Glisser le widget pour choisir sa position horizontale ou un autre écran : au relâchement, il revient sur le bord supérieur et mémorise cet emplacement. La détection automatique des autres fenêtres et le repositionnement périodique sont supprimés ; il faut placer les deux widgets côte à côte manuellement si nécessaire. Pour déplacer librement le widget en dehors du bord supérieur, désactiver l'ancrage dans Paramètres. Le réactiver depuis le menu de notification « Ancrer en haut automatiquement » ou les paramètres. Les anciennes préférences auto_dock sont conservées.

## Mise à jour distante du collecteur (optionnelle)
Une seule intervention initiale sur chaque VM : arrêter HermesMonitorCollector, exécuter update.bat, relancer la tâche, puis enable-remote-update.bat sous le même compte Windows. Le script crée une seconde tâche limitée, HermesMonitorCollectorUpdate, et génère un token d'administration distinct du token de lecture. Ne jamais communiquer ce token. Dans le panneau détaillé du PC, la ligne de chaque collecteur affiche sa version et, si activé, Mettre à jour. Confirmer puis saisir le token de mise à jour si le widget le demande. La VM récupère exclusivement origin/main du dépôt officiel via fast-forward, refuse les modifications locales et redémarre le collecteur via sa tâche existante. Aucune commande ni URL arbitraire n'est acceptée, et aucun agent Hermes n'est redémarré. L'accès GitHub et pip depuis la VM est requis. La mise à jour peut interrompre temporairement le monitoring. En cas d'échec, consulter %LOCALAPPDATA%\\HermesMonitor\\collector-update.log sur la VM ; pas de rollback automatique. Pour désactiver les mises à jour et l’administration, supprimer la tâche HermesMonitorCollectorUpdate, retirer update_token de collector.json et redémarrer le collecteur. Le token et le certificat de lecture existants sont conservés.

## Surveillance de la console Windows
Mettre à jour le widget ET le collecteur en v0.5.2 ou ultérieure. Dans Paramètres, sélectionner le collecteur distant puis Console Windows et activer l'exigence de console. Le compte attendu est le compte qui exécute le collecteur. Le PC local dispose également d'une option distincte, désactivée par défaut. Les API WTS vérifient la session console active, le compte et le verrouillage (Windows 10/11 et versions serveur modernes). Le statut de lecture ne transmet aucun nom d’utilisateur, mot de passe ni capture du bureau. Les états non vérifiés restent Attention ; console verrouillée, absente, inactive ou mauvais utilisateur déclenchent une erreur. Les anomalies console s'ajoutent aux compteurs rouge/orange sans compter les consoles saines comme agents. L'heure affichée correspond à la première observation de l'état par le widget depuis son démarrage, non à l'heure exacte de l'événement. Notifications configurables par machine. En mode classique, la tâche du collecteur nécessite une ouverture de session. Après fermeture de session ou avant connexion au démarrage, le PC détectera un hôte inaccessible, sans pouvoir distinguer ces causes d'une panne réseau. Aucun déverrouillage ou changement de politique Windows n'est effectué. Une console prête ne garantit pas la réussite d'une action Computer Use.

## Accès administrateur simplifié en 0.5.4.1

Sur le PC, **Administrer** et **Mettre à jour** partagent le même accès par collecteur. Une seule saisie suffit jusqu’à la fermeture du widget. Cocher **Mémoriser sur ce PC** pour retrouver l’accès après un redémarrage. Le collecteur 0.5.4 reste compatible. Voir [la gestion du token](INSTALL.md#accès-administrateur-sur-le-pc).

## Administration distante en 0.5.4

Mettre à jour le widget puis le collecteur. Dans le panneau permanent, choisir **Infrastructure → Administrer** sur la ligne de la VM. Le token de mise à jour donne désormais accès aux réglages, au journal du collecteur, au contrôle immédiat, à la restauration de la configuration précédente et au redémarrage du collecteur. Le token de lecture reste limité à la supervision. Les tokens persistés sont convertis au format DPAPI du compte Windows courant. [Procédure et limites de migration](INSTALL.md#administrer-une-vm-depuis-le-pc-en-054).
