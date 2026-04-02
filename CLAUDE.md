# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Is

Cascading VPN Manager — web-приложение для управления каскадной VPN-инфраструктурой на базе VLESS+Reality (xray-core). Трёхтирная архитектура: Client → S1 (RU) → S2 (EU) → S3 (US). Все SSH-операции к S2/S3 выполняются через jump host S1 (ограничение ISP на прямой доступ).

## Commands

```bash
# Запуск сервера (localhost:8000)
python run.py

# Тесты
pytest
pytest tests/test_xray_config.py          # один файл
pytest tests/test_xray_config.py -k test_name  # один тест

# Установка зависимостей
pip install -r requirements.txt
```

## Architecture

**Stack:** FastAPI + SQLite (синхронный sqlite3, WAL mode) + Alpine.js SPA + Paramiko SSH.

**Конфигурация:** `app/config.py` — pydantic-settings, env-prefix `VPN_` (например `VPN_DEBUG=1`). БД хранится в `data/vpn_manager.db`, ключ шифрования в `data/.secret_key`.

### Ключевые архитектурные решения

- **SSH через S1:** `SSHExecutor` (`app/services/ssh_executor.py`) поддерживает jump host через `open_channel("direct-tcpip")`. Все подключения к EU/US серверам создают SSHExecutor с `jump=s1_executor`.
- **Двойной inbound на S2:** порт 443 — EU-exit, порт 8443 — транзит цепочки к US.
- **Credentials:** SSH-пароли и Reality private keys шифруются Fernet (`app/services/crypto.py`), ключ автогенерируется в `data/.secret_key`.
- **Деплой пошаговый:** `deployer.py` оркестрирует установку xray, nginx-камуфляж, TLS-сертификаты, WARP — каждый шаг логируется в `deploy_log`/`deploy_steps`.

### Слои приложения

- **Models** (`app/models/`) — Pydantic-схемы (Profile, Server с tier ru/eu/us, Client, RoutingRule). Не ORM — маппинг из sqlite3.Row вручную.
- **Services** (`app/services/`) — бизнес-логика. `server_manager.py` — CRUD серверов/профилей. `xray_config.py` — генерация JSON-конфигов xray для каждого тира. `routing_engine.py` — компиляция правил маршрутизации в xray routing rules. `health_checker.py` — health-check + auto-healing + failover.
- **API** (`app/api/`) — FastAPI роутеры, все под `/api/`. WebSocket мониторинг в `monitor.py`.
- **UI** (`app/static/`) — SPA на Alpine.js (`index.html` + `app.js` + `style.css`), монтируется как StaticFiles на `/`.

### Routing Presets

`app/presets/*.json` — предзаготовленные наборы правил маршрутизации (streaming, social_media, ai_services, dev_tools). Загружаются через API.

### Camouflage Templates

`app/templates/camouflage/` — шаблоны сайтов-камуфляжей (blog, business, landing), деплоятся через nginx для маскировки серверов.

## Skills

- Text Encoding Guard: see `D:/Projects/Codex/Skills/SKILL.md` — use when editing or generating text files (especially localized or Cyrillic text) to prevent mojibake and encoding issues.

## Progress Tracking

`PROGRESS.md` — таблица из 43 задач по 8 фазам. Все задачи завершены.
