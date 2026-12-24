# Projekt-Regeln: Finanzplan

## 1. Umgebung & Ausführung
* **NO Local Docker:** Niemals `docker` oder `docker-compose` lokal ausführen oder nach einem lokalen Daemon suchen.
* **Keine lokalen Installationen:** Niemals `pip install`, `npm install` oder Ähnliches lokal ausführen.
* **Migrationen:** `makemigrations` / `migrate` werden nicht lokal ausgeführt (erfolgen auf dem Zielsystem). Vor neuen Migrationen stets beide Remotes prüfen (`git ls-tree -r origin/main finance/migrations/` und `open-repo/main`) — beide Repos müssen exakt dieselbe Migrations-Historie teilen.
* **Baukasten-Pakete:** Nutzt `django-design-studio` (Layouts/Bootstrap-5, keine lokalen Kopien, keine externen CDNs) und `ops_kit` (`ops-django-kit`). Änderungen an beiden Paketen immer direkt im jeweiligen Kit-Repo vornehmen; auf dem Server laufen sie persistent über `ds_pkg:/opt/ds-pkg` (`ops_sync_kits`).

## 2. Django Templates & Frontend
* **STRICT Single-Line Rule:** Jeder Django-Template-Tag (`{% ... %}` und `{{ ... }}`) MUSS vollständig auf einer einzigen Zeile stehen — keine Zeilenumbrüche innerhalb von Tags, auch nicht bei langen Zeilen. Variablen wie `{{ currency }}` auf derselben Zeile wie ihren Wert halten.
* **JS-Escaping:** `{% trans %}` und `{% url %}` in JavaScript immer in doppelte Anführungszeichen (`"{% trans ... %}"`) setzen, damit Apostrophe (z. B. `Today's`) keine JS-Strings brechen.

## 3. Internationalisierung (I18N — English-First)
* **Quellcode auf Englisch:** Alle Strings in Python, Templates und JS müssen auf Englisch sein; Deutsch gehört ausschließlich in `msgstr` unter `locale/de/`.
* **Keine Sonderzeichen in `msgid`:** Insbesondere `%` ist in `msgid` verboten — für komplexe Sätze stabile Keys (z. B. `HELP_AI_DESC`) nutzen.
* **Pflicht-Check vor Commit:** `python manage.py langkit validate --strict` (und `scripts/check_i18n.py`) ausführen; `.po` und deterministische `.mo` (Variante B1) immer per `python manage.py langkit build` synchron halten, niemals manuell anhängen.

## 4. Git & Deployment
* **Push-Freigabe:** Code-Änderungen immer zuerst zeigen. Niemals automatisch pushen — erst nach Bernds explizitem OK per `/git-sync` (pusht `origin`, `open-repo` und synct `finanzplan-broker`).