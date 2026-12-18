# Installation Windows — Python + Git

Déjà équipé du widget et d’un collecteur ? Voir directement [Mode autonome](#mode-autonome) pour passer à la 0.6.0.

## PC principal
Installer Git et Python 3.11–3.13. Dans PowerShell :
~~~powershell
git clone https://github.com/ccourvoisier/Hermes-Monitor.git
cd Hermes-Monitor
.\install.bat
.\launch.bat
~~~
Choisir un dossier définitif avant le clone. Le script crée un environnement virtuel .venv et installe les dépendances. Aucun droit administrateur nécessaire. Pour démarrer le widget à chaque ouverture de session, exécuter .\autostart.bat. Pour désactiver, supprimer le raccourci Hermes Monitor.lnk dans shell:startup.

Dans Paramètres, vérifier le répertoire Hermes (par défaut %USERPROFILE%\.hermes, ou HERMES_HOME) et le port du service HTTP local à surveiller (0 par défaut : désactivé ; endpoint /health).

## VM
Cloner le même dépôt sous le compte Windows qui exécute Hermes. Exécuter install.bat puis configure-collector.bat. Saisir l'adresse IP privée de la VM, le port 8765, le répertoire Hermes et, si nécessaire, le port d’un service HTTP local exposant /health (0 pour désactiver). Copier l'URL HTTPS, le token et l'empreinte TLS affichés dans les paramètres du widget sur le PC principal.
Le script crée la tâche Windows HermesMonitorCollector à l’ouverture de session de ce compte et la démarre immédiatement. Le mode autonome remplace ensuite ce démarrage à la connexion, si tu l’actives.
Si nécessaire, limiter le pare-feu depuis PowerShell administrateur sur la VM :
~~~powershell
New-NetFirewallRule -DisplayName "Hermes Monitor Collector" -Direction Inbound -Protocol TCP -LocalPort 8765 -RemoteAddress "IP_DU_PC_MONITOR" -Action Allow -Profile Private
~~~
Adapter le profil réseau à celui de la VM. Ne jamais exposer le port sur Internet.

## Mise à jour
Le widget vérifie origin/main au démarrage puis toutes les six heures. Un nouveau commit déclenche une notification même si VERSION n'a pas changé. En mode réduit/détaillé, cliquer Mettre à jour puis confirmer. Le widget quitte, un script vérifie le dépôt et la propreté de la branche, effectue un fast-forward Git, installe les dépendances et redémarre le widget. Aucun reset automatique, ni écrasement des modifications locales. Si l'installation des dépendances échoue, corriger l'erreur et relancer install.bat puis launch.bat. Les paramètres restent dans %LOCALAPPDATA%\HermesMonitor, hors du dépôt.

Mise à jour manuelle du widget : le quitter, exécuter update.bat, puis launch.bat.
Sur une VM, mettre à jour séparément le collecteur :
~~~powershell
Stop-ScheduledTask -TaskName HermesMonitorCollector
.\update.bat
if ($LASTEXITCODE -eq 0) { Start-ScheduledTask -TaskName HermesMonitorCollector }
~~~
Si le script échoue, lire l'erreur et corriger avant de relancer. Le PC n'exécute aucune commande distante.

## Sécurité et limites
- Loopback par défaut. Pour accès distant, utiliser une IP privée. TLS avec certificat auto-signé épinglé, authentification par token ; transférer l'empreinte par canal de confiance. Aucune clé API Hermes requise.
- Le token et la clé TLS sont des fichiers du profil Windows dans %LOCALAPPDATA%\HermesMonitor. Protéger ce compte et ne jamais partager ces fichiers.
- Aucun accès aux prompts, fichiers de sortie, logs détaillés, bases de sessions, clés API ou commandes distantes.
- La santé du gateway est estimée via fichiers runtime et processus locaux ; certaines versions produiront des statuts inconnus. Un gateway vivant ne garantit pas la disponibilité du modèle.
- Les crons dépassant de 3 min leur prochaine date sont signalés, hors crons en pause, terminés ou marqués en cours. Les dates Hermes sont souvent UTC.
- Le nombre de sessions est celui de psutil et ne distingue pas une session RDP déconnectée. Pas de monitoring des approbations ni des tokens dans cette version.
- Les notifications Windows requièrent un widget actif. Le service PC assure les alertes Slack sans session.

## Désinstallation
Quitter le widget via l'icône de notification. Sur la VM, arrêter puis supprimer la tâche HermesMonitorCollector. Supprimer le raccourci de démarrage automatique puis le dossier Git. Les paramètres restent conservés dans %LOCALAPPDATA%\HermesMonitor.

## Interface v0.6.0 (PySide6)
Trois modes : hyperréduit (150 × 24 px par défaut, quatre compteurs colorés), bandeau texte et panneau permanent avec cartes filtrables. Les zéros sont grisés ; le point indique l'état des hôtes/collecte. Une activité non observable et les agents d'un hôte hors ligne sont classés Attention. Les dernières données sont conservées en mémoire pendant la session du widget, signalées obsolètes. Les paramètres graphiques sont configurables. Survol optionnel, clic pour filtrer, retour automatique optionnel. Le bouton **Incidents** ouvre le journal local. Le point de santé passe au rouge si un contrôle réseau échoue. Les compteurs restent dédiés aux agents et aux anomalies de console.

## Diagnostic de démarrage
Si le widget ne s'affiche pas, exécuter `debug.bat` dans le dossier du dépôt. La console affiche les erreurs Python, contrairement à `launch.bat` qui lance pythonw.exe.

Depuis les paramètres, la vérification Git affiche sa progression, son résultat ou l'erreur dans la boîte de paramètres. Le bouton Mettre à jour et redémarrer ferme les paramètres avant la confirmation. Si le widget est lancé par une tâche planifiée Windows, privilégier la mise à jour manuelle suivie du redémarrage de la tâche : le redémarrage intégré ne garantit pas le rattachement au planificateur.

## États de supervision
Un gateway vivant mais dégradé est signalé en Attention, sauf si un cron est en échec ou en retard (Erreur). Les cartes détaillent les états et codes techniques des plateformes, sans messages d'erreur bruts ni secrets. Un profil nommé sans trace de gateway ni cron est Non supervisé, et non présumé opérationnel. Ce statut est visible dans le panneau détaillé ; les quatre compteurs hyperréduits restent inchangés. Pour obtenir les nouveaux détails sur une VM, mettre aussi à jour son collecteur. Les dates de cron sont affichées dans le fuseau local du widget.

Les confirmations, messages et saisies s'ouvrent au premier plan du widget, y compris en panneau permanent. La réduction automatique est suspendue pendant les dialogues.

Pour un profil servi par un gateway partagé vivant, l'absence de compteur d'activité individuel ne déclenche pas d'alerte si le collecteur remonte OK et que les crons sont lisibles. OK signifie ici qu'aucune anomalie n'est détectée sur les composants observés, pas que le modèle ou le profil a été testé par une requête IA. Les anomalies de plateforme, les crons en échec et les hôtes hors ligne restent signalés.

Les états de plateformes dont le PID émetteur, l'identité de démarrage ou l'horodatage prouvent qu'ils appartiennent à une exécution précédente du gateway sont ignorés. Sans preuve, les alertes sont conservées. Le fichier Hermes n'est jamais modifié.

## Ancrage automatique
Par défaut, le widget s'ancre en haut de l'écran choisi, à 75 % de sa largeur (à droite du centre). Le centre horizontal est mémorisé et reste identique lors des changements de mode, dans les limites de l'écran. Glisser le widget pour choisir sa position horizontale ou un autre écran : au relâchement, il revient sur le bord supérieur et mémorise cet emplacement. La détection automatique des autres fenêtres et le repositionnement périodique sont supprimés ; il faut placer les deux widgets côte à côte manuellement si nécessaire. Pour déplacer librement le widget en dehors du bord supérieur, désactiver l'ancrage dans Paramètres. Le réactiver depuis le menu de notification « Ancrer en haut automatiquement » ou les paramètres. Les anciennes préférences auto_dock sont conservées.

## Mise à jour distante du collecteur (optionnelle)
Une seule intervention initiale sur chaque VM : arrêter HermesMonitorCollector, exécuter update.bat, relancer la tâche, puis enable-remote-update.bat sous le même compte Windows. Le script crée une seconde tâche limitée, HermesMonitorCollectorUpdate, et génère un token d'administration distinct du token de lecture. Ne jamais communiquer ce token. Dans le panneau détaillé du PC, la ligne de chaque collecteur affiche sa version et, si activé, Mettre à jour. Confirmer puis saisir le token de mise à jour si le widget le demande. La VM récupère exclusivement origin/main du dépôt officiel via fast-forward, refuse les modifications locales et redémarre le collecteur via sa tâche existante. Aucune commande ni URL arbitraire n'est acceptée, et aucun agent Hermes n'est redémarré. L'accès GitHub et pip depuis la VM est requis. La mise à jour peut interrompre temporairement le monitoring. En cas d'échec, consulter %LOCALAPPDATA%\\HermesMonitor\\collector-update.log sur la VM ; pas de rollback automatique. Pour désactiver les mises à jour et l’administration, supprimer la tâche HermesMonitorCollectorUpdate, retirer update_token de collector.json et redémarrer le collecteur. Le token et le certificat de lecture existants sont conservés.

## Surveillance de la console Windows
Mettre à jour le widget ET le collecteur en v0.5.2 ou ultérieure. Dans Paramètres, sélectionner le collecteur distant puis Console Windows et activer l'exigence de console. Le compte attendu est le compte qui exécute le collecteur. Le PC local dispose également d'une option distincte, désactivée par défaut. Les API WTS vérifient la session console active, le compte et le verrouillage (Windows 10/11 et versions serveur modernes). Le statut de lecture ne transmet aucun nom d’utilisateur, mot de passe ni capture du bureau. Les états non vérifiés restent Attention ; console verrouillée, absente, inactive ou mauvais utilisateur déclenchent une erreur. Les anomalies console s'ajoutent aux compteurs rouge/orange sans compter les consoles saines comme agents. L'heure affichée correspond à la première observation de l'état par le widget depuis son démarrage, non à l'heure exacte de l'événement. Notifications configurables par machine. En mode classique, la tâche du collecteur nécessite une ouverture de session. Après fermeture de session ou avant connexion au démarrage, le PC détectera un hôte inaccessible, sans pouvoir distinguer ces causes d'une panne réseau. Aucun déverrouillage ou changement de politique Windows n'est effectué. Une console prête ne garantit pas la réussite d'une action Computer Use.

Si l'activation des mises à jour distantes refuse le compte courant, vérifier le principal de HermesMonitorCollector et le compte Windows courant. Depuis la v0.5.2, les noms de comptes représentés différemment sont acceptés uniquement si leurs SID correspondent. En cas de compte différent ou non résolu, utiliser le compte qui exécute le collecteur ; ne pas modifier la tâche pour contourner ce contrôle.

## Administrer une VM depuis le PC en 0.5.4

1. Mettre à jour le widget dans **Paramètres → Vérifier les mises à jour** puis confirmer le redémarrage.
2. Dans le panneau permanent, sous **Infrastructure**, utiliser **Mettre à jour** sur la ligne de la VM. Si la mise à jour distante est déjà activée, le token de mise à jour existant devient aussi le token d’administration. **Toute personne qui le détient peut désormais modifier les contrôles.** En cas de divulgation, le renouveler sur la VM avec `enable-remote-update.bat` sous le compte qui exécute la tâche. Garder le nouveau token en lieu sûr.
3. Attendre le retour du collecteur en 0.5.4, puis choisir **Administrer** et saisir ce token. Pour vérifier le fonctionnement, ouvrir **Diagnostic et maintenance → Forcer un contrôle** et vérifier la date de collecte. Le token de lecture ne donne aucun droit d’administration.
4. Si le bouton manque, vérifier la version et la connexion de la VM, puis la présence de la tâche de maintenance. Un collecteur sans mise à jour distante nécessite l’activation locale décrite ci-dessus. Les anciens collecteurs restent consultables, sans les nouvelles commandes.

### Configuration et restauration

Les réglages s'appliquent au collecteur sélectionné dès la validation. Le contrôle périodique de la VM (10 à 90 secondes, 20 par défaut) est indépendant de la fréquence de lecture du PC. La limite laisse une marge avant le rejet des données de plus de deux minutes. Le proxy est interrogé sur le port local déjà configuré, ou 8000 si aucun port n’était défini et que le contrôle est activé.

Un nouveau dossier Hermes doit exister sous le profil Windows du collecteur et contenir des éléments Hermes. Les chemins réseau, les jonctions et les changements de port, d’adresse ou d’identifiants à distance sont exclus. Un dossier personnalisé existant est conservé. La désactivation du contrôle Slack masque les alertes propres à cette plateforme. L’état dégradé global du Gateway reste visible.

Le réglage de console du collecteur et l’option **Paramètres → Console Windows** du PC s’additionnent. Si le PC exige la console alors que la mesure est désactivée sur la VM, le widget affiche un avertissement. Aucun changement de session n’est effectué.

Le collecteur effectue une collecte d’essai avant l’écriture atomique. Une erreur de validation, de collecte ou d’écriture laisse les anciens paramètres en place. Un incident détecté par une sonde (proxy arrêté, par exemple) reste un résultat de collecte valide. **Restaurer la précédente** réapplique la dernière configuration sauvegardée, sans toucher aux identifiants. Si un autre PC a modifié les réglages, recharger avant de recommencer. Cette restauration ne concerne pas le code Git.

### Maintenance et confidentialité

**Redémarrer le collecteur** utilise la tâche indépendante HermesMonitorCollectorUpdate. Elle relance uniquement HermesMonitorCollector sans lancer Git ni pip. Garder la fenêtre ouverte pour vérifier le retour d’une nouvelle instance et sa première collecte. En cas d’échec de la tâche Windows, une intervention sur la VM peut rester nécessaire.

Le journal `collector-events.json` conserve 200 événements du collecteur, dont les 50 derniers sont consultables à distance. Le niveau filtre les contrôles périodiques. Les opérations de modification et maintenance sont toujours journalisées. Le diagnostic d’administration affiche le compte Windows du processus et le dossier Hermes. Les journaux bruts de Git et Hermes restent sur la VM.

Au démarrage, les tokens enregistrés en clair par les anciennes versions sont convertis avec DPAPI sous le compte Windows courant sur chaque machine. Le widget conserve le token de lecture sur disque et peut aussi mémoriser le token administrateur sur demande. La clé TLS reste dans le profil Windows du collecteur. Les versions antérieures et les autres comptes Windows ne savent pas lire les tokens convertis. Conserver séparément le token d’administration. Pour retrouver le token de lecture et l’empreinte sur la VM, utiliser `.venv\Scripts\python.exe collector.py --info` sous le compte du collecteur.

## Accès administrateur sur le PC

Depuis la 0.5.4.1, seul le widget du PC doit être mis à jour pour bénéficier de cette option avec un collecteur 0.5.4. L’ancien widget peut présenter la version à installer sous le nom **main** suivi du numéro court du commit.

- Dans **Infrastructure**, choisir **Administrer** ou **Mettre à jour**. Entrer le token de mise à jour. Après validation, les deux actions partagent l’accès jusqu’à la fermeture complète du widget. Masquer le widget dans la zone de notification le laisse actif.
- Pour réutiliser le token après redémarrage, cocher **Mémoriser sur ce PC** lors de la saisie. Seule la copie chiffrée avec DPAPI est enregistrée dans `%LOCALAPPDATA%\HermesMonitor\admin-tokens`. L’accès dépend du compte Windows, du nom du collecteur, de son URL et de son empreinte TLS. Toute personne utilisant ta session Windows ouverte peut alors administrer ce collecteur. Chaque mise à jour demande encore confirmation.
- Pour supprimer cet accès immédiatement, dans **Paramètres**, sélectionner le collecteur et cliquer sur **Oublier le token admin**. La supervision reste active. La prochaine opération redemandera le token. Supprimer le collecteur des paramètres puis enregistrer efface également cet accès.
- Seul un refus d’authentification HTTP 401 du collecteur invalide automatiquement le token. Une panne réseau ou une erreur TLS ne l’efface pas. Une mise à jour refusée doit être relancée manuellement. Oublier le token sur le PC ne le révoque pas sur la VM.

## Notifications Slack

Cette fonction est facultative. Mettre à jour le widget du PC en 0.5.5 suffit pour un collecteur 0.5.4. Le PC envoie les alertes sur HTTPS vers `hooks.slack.com`. Le collecteur ne reçoit jamais le webhook. Le réglage « Alertes de la plateforme Slack » du collecteur surveille l’intégration Hermes et reste indépendant de cet envoi.

1. Créer ou choisir un canal de supervision autorisé par l’entreprise. Dans [Slack Apps](https://api.slack.com/apps), créer ou sélectionner une application. Activer **Incoming Webhooks**, cliquer sur **Add New Webhook to Workspace**, choisir le canal puis autoriser. Une validation de l’espace de travail peut être nécessaire. [Documentation officielle](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/).
2. Copier l’URL du webhook directement dans le champ masqué sous **Paramètres → Notifications Slack**. C’est un secret, à ne pas envoyer dans une conversation ni inclure dans une capture. Seules les URL Slack standard sont acceptées.
3. **Envoyer un test** publie immédiatement un message de test même si les alertes automatiques sont désactivées. Un succès indique que Slack a accepté le message. Vérifier la notification sur le téléphone. Si nécessaire, activer les notifications de tous les messages pour le canal, vérifier le délai mobile, les autorisations iOS et les horaires de notification. [Aide Slack](https://slack.com/intl/fr-fr/help/articles/201355156).
4. Cocher **Envoyer les alertes sur Slack depuis ce PC**, choisir les machines et les événements, puis **Enregistrer**. Pour surveiller la console, activer l’exigence de console de la VM dans **Général → Console Windows** ou **Administrer**. Le contrôle du proxy doit aussi être actif sur la machine concernée. Les notifications Windows peuvent rester désactivées.
5. Pour suspendre les alertes, décocher l’envoi et enregistrer. Pour supprimer l’URL du PC, utiliser **Effacer** puis **Enregistrer**. La révocation du webhook se fait dans Slack.

### Fonctionnement et limites des alertes

- Le délai par défaut est de 60 secondes à compter du premier constat. La confirmation a lieu lors de la première collecte qui constate encore le problème après le délai. Choisir 0 pour envoyer dès le premier constat. La dégradation du Gateway est décochée par défaut.
- Les messages regroupent les changements par machine et catégorie. Ils indiquent le nom défini dans le widget et le type de problème, sans noms de profils ou de tâches, journaux, chemins, adresses de connexion ni identifiants. Utiliser des noms de machines non confidentiels.
- Une alerte acceptée par Slack reste mémorisée jusqu’au rétablissement observé. Les autres contrôles d’une VM hors ligne ne sont pas déclarés rétablis. La notification de résolution est facultative. Un problème de même catégorie sur plusieurs profils est regroupé en une seule alerte.
- L’URL est chiffrée avec DPAPI dans les paramètres du compte Windows. Le fichier local `slack-delivery.json` conserve des empreintes pour limiter les doublons après relance. Désactiver les envois ou remplacer l’URL réinitialise ce suivi.
- En cas d’échec, le panneau permanent affiche une erreur. Les envois sont retentés aux collectes suivantes après temporisation si la situation persiste. Un incident entièrement survenu pendant une coupure Internet peut passer inaperçu. Une réponse réseau perdue après livraison peut entraîner un doublon. Le widget n’est pas une surveillance externe du PC lui-même.

## Incidents et disponibilité en 0.5.6

Le widget du PC tient un journal même quand Slack est désactivé. Les mesures commencent après la mise à jour. Aucun historique antérieur n’est reconstitué.

1. Dans **Paramètres → Général**, cliquer sur **Vérifier les mises à jour** puis **Mettre à jour et redémarrer**. Le webhook enregistré et les sélections existantes sont conservés.
2. Dans le panneau permanent, ouvrir **Incidents**. Depuis la zone de notification Windows, choisir **Incidents et maintenance**. Sélectionner la machine dans la liste du haut ou laisser **Toutes les machines**.
3. Dans **Incidents**, sélectionner une ligne en cours puis **Acquitter**. Les rappels cessent pour cet incident, y compris après redémarrage du widget. La résolution peut toujours être annoncée si Slack avait accepté l’alerte initiale. Un nouvel incident du même type pourra déclencher une nouvelle alerte.
4. Avant une intervention, sélectionner la VM, régler la durée de 1 à 1 440 minutes puis cliquer sur **Activer la maintenance**. Vérifier la sélection pour éviter de suspendre tout le parc. Les contrôles et les mesures continuent. Le widget suspend les notifications automatiques Windows et Slack des machines sélectionnées jusqu’à expiration ou **Terminer la maintenance**. Les tests manuels restent possibles. Un problème encore présent à la reprise suit les réglages de délai et de rappel.
5. Pour recevoir des rappels, ouvrir **Paramètres → Notifications Slack**, régler **Intervalle des rappels** (par exemple 30 minutes), puis **Enregistrer**. La valeur initiale 0 les désactive. Le widget vérifie le délai lors de chaque collecte. Dans **Incidents → Envois Slack**, chaque ligne correspond à un événement ou à un test. Plusieurs événements peuvent partager un message. « Accepté » confirme la réception par Slack, sans garantir l’affichage sur le téléphone. Les tests apparaissent sous **PC local**.

### Lire les mesures

- Un incident correspond à une machine et une catégorie. Sa durée va du premier constat au rétablissement observé et inclut les éventuelles périodes sans mesure. Un collecteur inaccessible ne permet pas de déclarer ses autres incidents résolus. Si le contrôle est désactivé ou la machine retirée, la ligne indique « Suivi arrêté ».
- **Disponibilité** mesure la part du temps observé pendant laquelle le PC obtient les données du collecteur ou réussit sa propre collecte locale. Un collecteur peut être joignable alors que le Gateway ou le DNS est en panne. La maintenance est incluse.
- Chaque intervalle entre deux mesures est attribué au premier état observé. Les interruptions du widget, les redémarrages et les écarts supérieurs à la fréquence réglée plus 15 secondes sont exclus. Les colonnes **Mesuré** donnent le temps couvert sur 24 heures et 7 jours. Le tiret indique qu’il manque encore deux relevés consécutifs utilisables.
- Le PC conserve dans `%LOCALAPPDATA%\HermesMonitor\incidents.sqlite3` les alias des machines, catégories, états et horodatages. Les incidents clos et envois sont conservés 90 jours, les mesures détaillées environ 8 jours. Les listes affichent jusqu’à 500 lignes avec priorité aux incidents en cours. Les identifiants, URL de webhook, messages d’erreur bruts et noms de tâches ne sont pas enregistrés dans ce journal. Utiliser un alias stable et unique par machine.

### Activer Internet et DNS depuis le PC

Les deux contrôles sont indépendants et désactivés à l’installation. Vérifier que les destinations sont autorisées sur le réseau de l’entreprise.

1. Si la mise à jour distante est déjà activée, cliquer sur **Infrastructure → Mettre à jour** pour la VM et attendre **Collecteur v0.5.6**. Les anciens collecteurs restent compatibles avec le journal du PC. Ils ne proposent pas ces deux nouveaux contrôles.
2. Cliquer sur **Administrer → Configuration**, cocher **Accès Internet** et **Résolution DNS**, puis **Appliquer au collecteur**. Pour le PC lui-même, les deux options LOCAL se trouvent dans **Paramètres → Général**.
3. Lire les deux états dans le panneau ou dans **Administrer → Diagnostic et maintenance → Forcer un contrôle**. Pour les recevoir sur le téléphone, sélectionner aussi les événements **Accès Internet TCP en échec** et **Résolution DNS en échec** et la VM dans **Paramètres → Notifications Slack**. Vérifier que l’envoi est activé, puis enregistrer.

| Contrôle | Ce qui est mesuré | Limite |
| --- | --- | --- |
| Internet (TCP) | Connexion TCP directe sur le port 443 de `1.1.1.1`, puis de `1.0.0.1` si nécessaire, sans résolution de nom ni envoi de contenu applicatif. | Un filtrage de ces adresses ou un proxy obligatoire peut faire échouer le contrôle alors que le navigateur fonctionne. |
| DNS | Résolution système de `github.com`, puis de `slack.com` si nécessaire. Une réponse suffit. | Le cache local peut fournir la réponse. Le contrôle ne valide pas l’accès HTTPS aux deux services. |

Si TCP fonctionne et que DNS échoue, vérifier en priorité la résolution de noms de la VM. Si les deux échouent, contrôler également la sortie réseau. Le PC doit toujours pouvoir joindre Slack pour envoyer les notifications.

## Simuler un incident

Depuis la 0.5.7, le widget génère des résultats fictifs pour tester la détection et les notifications. La simulation fonctionne sur le PC avec les collecteurs existants. Aucun accès administrateur, changement réseau ou redémarrage de la VM n’est nécessaire.

### Essai avec une VM et Slack

1. Dans **Paramètres → Général**, cliquer sur **Vérifier les mises à jour** puis **Mettre à jour et redémarrer**. Le widget doit afficher au moins la version 0.5.7.
2. Ouvrir **Incidents → Simuler un incident**. Le menu de la zone de notification propose aussi **Simuler un incident**. Depuis **Administrer → Diagnostic et maintenance**, le bouton présélectionne le collecteur.
3. Choisir la VM, **Collecteur inaccessible** et **90 s** pour un délai Slack de 60 secondes. Les autres scénarios couvrent le verrouillage de la console, le Gateway arrêté ou dégradé, le proxy indisponible, une tâche Hermes en échec, Internet et le DNS. Sur le PC local, le scénario du collecteur simule un échec de la collecte locale.
4. Pour un essai à l’écran, laisser les deux cases décochées. Pour le téléphone, cocher **Envoyer sur Slack [TEST]**, cliquer sur **Lancer le test** puis confirmer. Les messages sont réellement publiés dans le canal configuré. Les notifications Windows sont facultatives et indépendantes de Slack.
5. Le compte à rebours démarre. Avec ces réglages, l’alerte part après environ 60 secondes et le rétablissement se déclenche à 90 secondes. Le widget ne transmet la résolution que si Slack a accepté l’alerte et si **Signaler le retour à la normale** est activé. **Rétablir maintenant** termine la panne plus tôt. Avant le premier envoi, cette action annule les deux messages.
6. La fenêtre peut être fermée pendant le test. Laisser le widget en marche. Cliquer sur la bannière **[TEST]** du panneau permanent pour retrouver le test en cours. Les envois acceptés ou en échec restent consultables sous **Incidents → Envois Slack** avec le préfixe **[TEST]**.

### Limites et diagnostic

- Un seul test à la fois, de 10 à 7 200 secondes. Le widget ne programme ni rappel ni nouvelle tentative automatique pour les messages de simulation. Une fermeture complète du widget interrompt le test.
- Si la case Slack est grisée, lire le motif affiché. Vérifier la machine, le type d’événement et l’activation dans **Paramètres → Notifications Slack**. La durée doit dépasser le délai d’alerte. La maintenance permet l’essai visuel et suspend les notifications. Un changement de webhook interrompt les envois de test restants.
- La simulation utilise le même classement des événements et le même mécanisme d’envoi que le widget. Elle ne coupe aucune connexion et ne vérifie ni le réseau réel de la VM ni les contrôles du collecteur. Le délai démarre au lancement du test, indépendamment de la fréquence de collecte réelle. Une acceptation par Slack ne garantit pas la réception mobile.
- Les compteurs de production, la liste des incidents et les statistiques de disponibilité utilisent uniquement les relevés réels. Un incident réel reste surveillé même pendant un test de même type sur la même machine. Le panneau affiche la simulation séparément. Le mode bandeau indique **[TEST]** et le mode hyperréduit affiche **T**.

## Mode autonome

À partir de la 0.6.0, les deux services sont facultatifs. Installer celui du PC pour superviser sans ouvrir la session du PC. Installer aussi celui de la VM pour savoir si Windows attend une connexion. La supervision ne démarre pas la VM Hyper-V, le Gateway, le proxy ni les applications métier. Elle ne modifie ni le PIN ni le verrouillage.

| Fonction | Mode classique | Mode autonome |
| --- | --- | --- |
| Contrôles, incidents, disponibilité et Slack | Widget du PC | Service HermesMonitor du PC |
| Lecture de la VM | Tâche démarrée à la connexion | Service HermesMonitorCollector de la VM |
| Configuration, administration, simulations, notifications Windows | Widget | Widget |
| Absence de session dans la VM | Collecteur généralement inaccessible | État de la console si le collecteur répond et que la console est exigée |

### Préparer la migration

1. Dans le widget, ouvrir **Paramètres → Général → Vérifier les mises à jour** puis **Mettre à jour et redémarrer**. Depuis le panneau **Infrastructure**, mettre aussi à jour le collecteur et attendre son retour en 0.6.0.
2. Dans **Administrer → Configuration**, activer **Session Windows** et **Exiger une console active, déverrouillée et du bon compte** sur la VM. Dans **Notifications Slack**, vérifier que la VM, **Collecteur inaccessible**, **Anomalie de la console Windows requise** et **Signaler le retour à la normale** sont sélectionnés. Enregistrer. Laisser l’exigence de console locale décochée si le PC peut rester verrouillé.
3. Vérifier que les deux machines utilisent Windows x64, Windows PowerShell 5.1, le Planificateur de tâches et le compilateur .NET Framework 4 du système. Le compte du widget sur le PC et celui du collecteur dans la VM doivent chacun pouvoir installer le service en administrateur et exécuter des tâches en mode batch. Utiliser uniquement des comptes et des scripts autorisés par l’entreprise. Ne pas changer les stratégies si ces opérations sont bloquées.
4. La migration entraîne une brève interruption. Éviter les mises à jour simultanées. Si nécessaire, activer la maintenance de la VM pendant quelques minutes. Fermer le widget via **Quitter** dans la zone de notification une fois les paramètres enregistrés.

### Installation depuis l’hôte Hyper-V

Ouvrir **Windows PowerShell 5.1 64 bits en administrateur** sous le compte habituel du widget, dans le répertoire où se trouve `launch.bat`. Les commandes ci-dessous supposent que le nom Hyper-V de la VM est `Hermes`. Utiliser son nom réel, qui peut différer de son alias dans le widget.

~~~powershell
.\Manage-Service.ps1 -Role PC -Action Install
.\Manage-Service.ps1 -Role PC -Action Status
~~~

Saisir le mot de passe Windows du compte du widget dans la boîte de dialogue. Le PIN Windows Hello ne convient pas. Attendre la confirmation du premier relevé. Pour la VM allumée, PowerShell Direct utilise le canal Hyper-V et le dossier de la tâche existante. Il ne nécessite aucune règle réseau supplémentaire.

~~~powershell
.\Manage-Service.ps1 -Role VM -VMName "Hermes" -Action Install
.\Manage-Service.ps1 -Role VM -VMName "Hermes" -Action Status
~~~

Utiliser le compte Windows du collecteur avec son domaine ou le nom Windows de la VM, par exemple `DOMAINE\utilisateur`. Le paramètre `-VMName` cible la VM depuis le PC. Sans ce paramètre, la commande agit **sur la machine qui exécute PowerShell**. En l’absence de PowerShell Direct, exécuter la commande du rôle VM sans `-VMName` depuis le clone de la VM.

### Vérifier le résultat

- **Service** et **Worker** doivent indiquer `Running`, **ModeEnabled** doit indiquer `True`. Sur le PC, **LastSignal** doit progresser. Sur la VM, cette date indique le dernier démarrage du collecteur. Le code de tâche 267009 (0x41301) indique une tâche en cours. **Session** donne le dernier état WTS. Une observation périmée ne permet pas de confirmer une console prête.
- Relancer le widget depuis une session normale avec `launch.bat`. Le panneau affiche **Service PC** et **Service VM**. Terminer la maintenance. On peut conserver le raccourci de démarrage du widget. Les envois Slack automatiques et le journal ont un seul responsable, le service du PC.
- Pour vérifier le démarrage sans session lors d’une intervention planifiée, laisser le PC éveillé et le service actif, puis redémarrer la VM après sauvegarde des travaux. Attendre le retour du collecteur sans se connecter à la VM. Si Windows attend une connexion, le journal doit indiquer **Aucune session console ouverte**. Après le délai Slack et une collecte de confirmation, vérifier le canal. Ouvrir la session console attendue et vérifier la résolution. Un démarrage automatique de session peut rendre cette étape trop courte pour déclencher une alerte.
- Pour vérifier le fonctionnement sans widget, le quitter pendant plusieurs minutes et le rouvrir. Contrôler que la durée mesurée dans **Incidents → Disponibilité** a progressé. La simulation reste une fonction du widget et ne valide pas à elle seule un redémarrage Windows.

### Sécurité et exploitation

Le service natif installé sous Program Files s’exécute sous le compte système. Son rôle se limite au contrôle de la console par WTS et à la supervision d’une tâche de nom fixe. Le code Python, Git et les accès à Hermes restent sous le compte utilisateur, dans une tâche de niveau limité sans bureau interactif. Les tâches sont `HermesMonitorWorker` et `HermesMonitorCollectorWorker`. Le Planificateur Windows conserve les informations de connexion nécessaires. Aucun mot de passe n’est écrit dans les fichiers de l’application ni passé en argument à un exécutable. Les secrets DPAPI, empreintes TLS et journaux existants restent dans le profil d’origine.

Le service natif lit l’identité attendue lors de son installation. Le registre local ne reçoit que l’état de console et son horodatage pour la transmission au moteur. Le relais local `pc-status.json` sous `%LOCALAPPDATA%\HermesMonitor` contient les derniers relevés de supervision. Protéger ce dossier comme les journaux. Le service PC recharge les paramètres et le journal. Un signal absent depuis plus de 40 secondes déclenche un avertissement dans le widget. Vérifier alors **Status**, le Planificateur et les journaux Windows. Le widget évite de lancer automatiquement un deuxième émetteur.

Les mises à jour depuis le widget continuent à mettre à jour le code Python. En mode service, le collecteur traite les demandes autorisées sous son compte limité et le service le relance. Le binaire de supervision protégé reste distinct. Toute modification ultérieure de ce binaire demandera une réinstallation explicite.

Le PC doit rester sous tension, hors veille et connecté pour joindre Slack. Un arrêt du PC, un service PC arrêté, une stratégie d’entreprise ou une connexion Internet indisponible peuvent empêcher la notification. Les contrôles des applications liées au bureau peuvent signaler une anomalie avant la connexion. Le statut de console ne permet pas de distinguer une invite PIN d’une invite mot de passe.

### Renouvellement et retour au mode classique

Après un changement de mot de passe Windows, renouveler uniquement le rôle concerné puis vérifier son état avec **Status**.

~~~powershell
.\Manage-Service.ps1 -Role PC -Action Renew
.\Manage-Service.ps1 -Role VM -VMName "Hermes" -Action Renew
~~~

Pour désinstaller les services, quitter le widget puis utiliser les commandes suivantes. Elles conservent les paramètres, les certificats et l’historique. La tâche de connexion du collecteur est réactivée si elle était active avant la migration. Relancer le widget avec `launch.bat`.

~~~powershell
.\Manage-Service.ps1 -Role VM -VMName "Hermes" -Action Remove
.\Manage-Service.ps1 -Role PC -Action Remove
~~~

Si le premier démarrage échoue, l’installation tente de retirer les composants créés et de rétablir la tâche précédente. En cas d’erreur, vérifier les états avant de réessayer. Ne jamais communiquer le mot de passe, les jetons ou le webhook.
