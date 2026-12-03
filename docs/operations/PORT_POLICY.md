# BIXO Port Policy

- TCP port 8033 is retired and must never be started, enabled, recreated, or assigned to any service.
- The active BIXO Agent Orchestrator uses TCP 8034 on `127.0.0.1`.
- Do not migrate, alias, or forward 8033 to 8034. Keep the ports distinct.
- Before adding or changing a service port, inspect existing listeners and systemd units. Preserve mobile/LAN access requirements for the other approved services.
