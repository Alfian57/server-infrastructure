# Rilis production VECTOR

GitHub Actions di [vector-web](https://github.com/Alfian57/vector-web/actions/workflows/publish-image.yml)
menjalankan CI, menerbitkan image GHCR, lalu mengirim digest ke helper VPS.
Helper hanya mengelola Compose web dan worker VECTOR. Ia memakai lock VPS
yang juga dipakai Ansible dan menjalankan migrasi maju sebelum mengganti container.

## Penyiapan

1. Beri `Alfian57/vector-web` akses **Write** pada **Manage Actions access** paket
   privat `ghcr.io/alfian57/vector-web`.
2. Buat environment GitHub Actions `production` dengan kebijakan deployment
   khusus branch `main`. Isi secret `VPS_HOST`, `VPS_USER`, `VPS_SSH_PORT`,
   `VPS_KEY`, dan `VPS_KNOWN_HOSTS`. Gunakan key khusus yang cocok dengan
   `release.pub` dan host key yang sudah diverifikasi.
3. Jalankan `make infra ACTION=plan GROUP=lomba APP=vector-web`, lalu
   `make infra ACTION=deploy GROUP=lomba APP=vector-web` untuk memasang helper
   dan public key. Key dibatasi untuk perintah rilis VECTOR dan pemeriksaan
   `check` yang hanya membaca status kesiapan.
4. Gunakan `make infra ACTION=github-check APP=vector-web` untuk memeriksa
   keberadaan secret environment.

## Verifikasi dan pemulihan

Periksa job deploy dan bandingkan SHA yang muncul di
[`/release.json`](https://vector.alfian-gading.my.id/release.json) dengan SHA run.
Jika migrasi gagal, baca `.release-migration-error.log` yang hanya bisa diakses
oleh pemilik direktori aplikasi di VPS. Web dan worker baru dipasang setelah
migrasi berhasil.

Jika container pengganti gagal, gunakan ID image sebelumnya dari log job untuk
menentukan rilis pemulihan. Tinjau kompatibilitas dengan skema yang telah
dimigrasikan sebelum mengembalikan versi aplikasi. Jalur normal untuk memperbaiki
rilis adalah merge perbaikan ke `main` dan biarkan workflow menerbitkannya.
