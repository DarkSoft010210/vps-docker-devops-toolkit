# Linux VPS & Docker Deployment Toolkit (Systemd, Nginx, SSL, Backups)

![Tests](https://img.shields.io/badge/pytest-1_passed-2ea44f?style=flat-square&logo=pytest&logoColor=white)
![Linux VPS](https://img.shields.io/badge/Ubuntu_VPS_%7C_systemd_%7C_cron-E95420?style=flat-square&logo=ubuntu&logoColor=white)
![Docker](https://img.shields.io/badge/Docker_%26_Nginx_SSL-2496ED?style=flat-square&logo=docker&logoColor=white)

Reusable DevOps starter toolkit for **deploying Python bots, scrapers, and web services onto Linux VPS 24/7**:
- **WAL-Safe Online SQLite Backup & Rotation (`src/health_monitor.py`):** Zero-downtime DB snapshots with automatic retention pruning + disk health checks.
- **Hardened `systemd` Unit Template (`templates/app.service.template`):** Auto-restart on crash, memory limits (`MemoryMax=256M`), journal logging.
- **Cron Schedule Example (`templates/cron.backup.example`):** Drop-in daily backup automation.

```bash
pip install -r requirements.txt pytest
pytest -v
```
