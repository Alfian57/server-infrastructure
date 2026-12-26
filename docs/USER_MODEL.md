# Server User Model

This document describes the active host users managed by `platform/vars.yml`.

| User | Used by | Groups | Sudo | Purpose |
| --- | --- | --- | --- | --- |
| `deployer` | Ansible inventory & GitHub Actions `operations.yml` | `sudo`, `docker` | Passwordless | Server automation and scoped application deploys (restricted SSH keys per production app such as `vector-web` and `kisalora` use forced commands). |
| `alfiang` | Manual admin access | `sudo`, `docker` | Passwordless | Human break-glass/admin operations (SSH key only). |
| `dery` | Temporary collaborator account | *(none)* | No | Unprivileged shell account (`linger: true`), no Docker/sudo privileges. |

SSH hardening (`make infra ACTION=security-hardening`) enforces `PermitRootLogin no`, `PasswordAuthentication no` globally (with an explicit `Match User dery` exception while key auth is not configured for `dery`), UFW rate-limited custom SSH port (`20193`), and `AllowUsers` derived from managed users.

GitHub Actions should always use `secrets.VPS_USER`; do not hardcode a Linux username in workflow files. Sync repository CI metadata via:

```bash
make infra ACTION=github-sync GROUP=<group>
```
