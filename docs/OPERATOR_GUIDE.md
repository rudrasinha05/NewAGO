# AGO Local Operator, Update & Rollback Guide (A11.L06)

This guide provides operational instructions for running, updating, backing up, restoring, and rolling back the AGO platform on Linux and Windows local environments.

---

## 1. Prerequisites & Environment Setup
- **Python**: 3.12+
- **Node.js**: 22+ (for frontend console & Playwright)
- **PostgreSQL**: 15+ (running locally or via Docker Compose)

---

## 2. Startup & Health Diagnostics (A11.L01, A11.L02)

### Start Backend (Guarded Loopback & Read-Only Preflight)
- **Linux / macOS**:
  ```bash
  python3 scripts/start_ago.py --host 127.0.0.1 --port 8000
  ```
- **Windows (PowerShell)**:
  ```powershell
  python scripts/start_ago.py --host 127.0.0.1 --port 8000
  ```
*(Note: Startups strictly enforce loopback binding and perform read-only schema preflights without automatic migrations).*

### Run Preflight Doctor Checks
- **Linux / Windows**:
  ```bash
  python3 scripts/doctor.py --require-db
  ```
  Returns actionable exit codes:
  - `0`: Ready / All checks passed
  - `10`: Configuration security error
  - `20`: Database unreachable
  - `30`: Pending migrations required
  - `40`: Schema checksum mismatch

---

## 3. Database Backup & Restore Operations (A11.L03, A11.L04)

### Create Guarded Backup with SHA-256 Integrity Manifest
```bash
python3 scripts/backup_db.py --output-dir ./backups
```
- Creates custom-format (`-Fc`) `.dump` file and `.manifest.json` containing file size and SHA-256 checksum.
- Protected against accidental overwrites (requires `--force` to overwrite existing dumps).

### Verify and Restore Database
```bash
python3 scripts/restore_db.py ./backups/ago_backup_YYYYMMDD_HHMMSS.dump --confirm-restore --target-db-url postgresql://user:pass@localhost:5432/ago_restore_test
```
- Restores into a separate empty database for verification before promoting to production.

---

## 4. Safe Update & Rollback Workflow

### Update Procedure
1. Pull latest changes on `develop` branch:
   ```bash
   git pull origin develop
   ```
2. Run preflight doctor and apply explicit database migrations if any:
   ```bash
   python3 scripts/doctor.py
   ago-migrate
   ```
3. Re-install backend and frontend dependencies:
   ```bash
   pip install -e apps/backend[dev]
   cd apps/web && npm ci && npm run build
   ```

### Rollback Procedure
If an update encounters issues or fails preflight/health checks:
1. Stop running backend/frontend services.
2. Revert code checkout to previous known-good commit:
   ```bash
   git checkout <previous-commit-sha>
   ```
3. Restore database state using the pre-update backup and integrity manifest:
   ```bash
   python3 scripts/restore_db.py ./backups/ago_backup_<pre_update>.dump --confirm-restore
   ```
4. Run doctor checks to verify system health:
   ```bash
   python3 scripts/doctor.py --require-db
   ```
