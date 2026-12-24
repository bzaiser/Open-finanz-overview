---
name: git-sync
description: Synchronize 'main' branch across origin, open-repo, and commercial broker repo (finanzplan-broker).
---

# Git Synchronization Workflow

Hält `main` über alle drei Repositories synchron und isoliert kommerzielles White-Label-/Broker-Branding strikt in `finanzplan-broker`.

## Repositories
- **origin**: `https://github.com/bzaiser/finanzplan` (`d:\Daten\Dev\finanzplan`)
- **open-repo**: `https://github.com/bzaiser/Open-finanz-overview.git` (Public, aus `d:\Daten\Dev\finanzplan`)
- **broker-repo**: `https://github.com/bzaiser/finanzplan-broker.git` (Privat/Commercial, `d:\Daten\Dev\finanzplan-broker`)

## Schritte

0. **Vorab-Check (Stopp bei Fehlern):**
   ```powershell
   git -C "d:\Daten\Dev\finanzplan" status --short
   python "d:\Daten\Dev\finanzplan\scripts\check_i18n.py"
   python "d:\Daten\Dev\finanzplan\manage.py" langkit validate --strict
   ```
   - Nur fortfahren, wenn `git status` sauber ist (keine uncommitteten Änderungen oder ungewollten Dateien) und `check_i18n.py` sowie `langkit validate --strict` mit Exit-Code `0` durchlaufen.
   - Bei Änderungen an `locale/`: immer `python manage.py langkit build` ausführen, damit `.po` und `.mo` duplikatfrei und synchron sind.

1. **Push zu Origin & Open-Repo:**
   ```powershell
   git -C "d:\Daten\Dev\finanzplan" push origin main
   git -C "d:\Daten\Dev\finanzplan" push open-repo main
   ```
   *(Wichtig: Niemals kommerziellen Branding-Code aus `finanzplan-broker` in `open-repo` pushen!)*

2. **Sync & Push Broker-Repo (`finanzplan-broker`):**
   Übernimmt alle Basis-Updates aus `d:\Daten\Dev\finanzplan` (`main`) per Merge in `d:\Daten\Dev\finanzplan-broker` und pusht sie in das private Broker-Repo:
   ```powershell
   git -C "d:\Daten\Dev\finanzplan-broker" fetch "d:\Daten\Dev\finanzplan" main
   git -C "d:\Daten\Dev\finanzplan-broker" merge FETCH_HEAD --no-edit
   ```
   - Falls neue Migrationen in beiden Zweigen entstanden sind:
     ```powershell
     Set-Location "d:\Daten\Dev\finanzplan-broker"
     python manage.py makemigrations --merge --noinput
     git status --short
     ```
     Nur die erzeugten Migrationsdateien stagen (`git add */migrations/*.py`), committen (`chore(merge): merge upstream migrations`) und pushen:
     ```powershell
     git -C "d:\Daten\Dev\finanzplan-broker" push origin main
     ```

3. **Desktop-App Setup (optional):**
   - Nach erfolgreichem Push den Benutzer fragen, ob das Setup für die Desktop-App erstellt werden soll — und für welches Repo (`finanzplan` oder `finanzplan-broker`).
   - **Nur bei Bestätigung** explizit ins gewählte Repo wechseln (`Set-Location`) und bauen:
     ```powershell
     python manage.py collectstatic --noinput
     python -m PyInstaller --clean -y finanzplan.spec
     & "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" installer.iss
     ```
   - **Andernfalls kein Setup erstellen.**

## Repo-Regeln
- Allgemeine App-Features werden in `d:\Daten\Dev\finanzplan` (`main`) entwickelt und per `/git-sync` in alle drei Repos synchronisiert.
- Exklusive Makler-/White-Label-Funktionen (`PartnerBrandingConfig`, Beratungs-Trigger) werden ausschließlich in `d:\Daten\Dev\finanzplan-broker` (`main`) gepflegt und nur zu `finanzplan-broker` (`origin main`) gepusht.