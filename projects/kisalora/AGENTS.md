# Grup Kisalora (Isolasi Penuh)

Grup ini menjalankan **Kisalora** (`https://kisalora.studio`) sebagai workload **100% terisolasi** pada VPS portofolio sementara sebelum berpindah ke server dedicated (`kisalora-infrastructure`).

## Batas Isolasi Wajib

- **Tanpa layanan shared**: Tidak menggunakan Nginx Proxy Manager bersama (`nginx-proxy-manager`), tidak menggunakan shared PostgreSQL 18 (`postgres-db`), tidak menggunakan shared MySQL/Redis/WARP, dan tidak membuka port host `80`/`443`.
- **Routing publik**: Cloudflare Edge → container `kisalora-tunnel` (`cloudflared`) → container internal `kisalora-nginx:8080` → `kisalora-web:3000` pada jaringan eksklusif `kisalora_internal`.
- **Database dedicated**: Menggunakan container `kisalora-postgres` (`postgres:17-alpine`) tersendiri di volume `kisalora_postgres_data`.
- **Batas resource VPS portofolio**: Memori dibatasi ketat (`postgres: 384m`, `web: 640m`, `worker: 768m`, `nginx: 64m`, `tunnel: 64m`) untuk menjaga kestabilan VPS portofolio (6 GB RAM, 57 GB disk).
- **Status lifecycle**: `production: true`. Reset database dilarang tanpa izin eksplisit pemilik.
