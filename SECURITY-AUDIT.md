# Publication Security and Privacy Audit

Audit date: 2026-12-30

## Summary

The repository was audited for public GitHub publication. It contained no Git
commits, branches, tags, remotes, reflogs, or stashes, so there was no
historical commit or author-email data to sanitize. The object database
contained 56 unreachable blobs, which were audited and subsequently pruned
with owner approval.

No hardcoded API keys, private keys, account tokens, Wi-Fi credentials, Tailscale
credentials, personal email addresses, physical addresses, or public-account
passwords were found. A local SQLite database contained real private-network
inventory and was excluded rather than copied into the publication set.

Secret values are intentionally not reproduced in this report.

## Findings and Remediation

| Severity | Finding | Remediation |
|---|---|---|
| High | Local SQLite data contained a detailed device inventory, MAC addresses, private addresses, topology, incidents, and speed-test history. | Added root ignore rules for runtime databases and the complete `data/` directory. Restricted the local data directory and database files. |
| High | Network topology and device endpoints were readable without authentication. | Added fail-closed 30-day cookie sessions, an HTTPS login form, and authentication to all data and control endpoints; `/api/health` and the login/session bootstrap endpoints remain intentionally unauthenticated as appropriate. |
| Medium | Network scan, speed test, and device update endpoints had no cross-site request protection. | Added a required custom mutation header and configured all dashboard mutation requests to send it. |
| Medium | A private LAN subnet and interface were hardcoded. | Centralized network settings in ignored `.env` configuration with a reserved documentation subnet in `.env.example`. |
| Medium | Unreachable local Git blobs included one personal-path/Tailscale reference and one blob with secret-like assignments. | Verified that none were reachable or staged, then pruned the unreachable object store with owner approval. No values are reproduced here. |
| Low | Generated Python bytecode and a local virtual environment embedded or could disclose local filesystem paths. | Added root exclusions for Python caches, virtual environments, build output, databases, logs, and local state. |

## Additional Review

| Area | Result |
|---|---|
| Git history | No commits, refs, reflogs, stashes, remotes, or author identities exist. Post-cleanup verification found no unreachable or remaining objects. |
| Unreachable blobs | Six of 56 unreachable blobs matched broad sensitive-data patterns. Four corresponded to current sanitized documentation, configuration, security code, or fictional demo data; two non-current blobs were removed with the unreachable object store. |
| Credentials and keys | No project-owned credential or private key found in first-party files. |
| Tailscale and Wi-Fi data | No identifiers, keys, SSIDs, or Wi-Fi credentials found. |
| Images | Existing PNG and SVG assets were inspected; none depicted an actual dashboard, network, or device inventory. New documentation previews use fictional data. |
| Dependency metadata | Lockfiles contain public registry URLs and integrity hashes; no private package registry was found. |
| Generated artifacts | Runtime database, lock/request/status files, bytecode, virtual environment, Node dependencies, and build output are ignored. |
| Environment configuration | Sensitive and host-specific values now come from `.env`; a safe `.env.example` is included. |

## Residual Operational Requirements

- Generate a unique administrator password and keep `.env` outside version
  control.
- Serve the dashboard and API through HTTPS when accessed remotely. Basic
  authentication must not be used over unencrypted public networks.
- Bind the API to loopback and expose it only through an authenticated,
  access-controlled reverse proxy or private network.
- Grant `arp-scan` only the narrowly scoped privilege required by the service;
  do not grant the application unrestricted passwordless sudo.
- Review local databases, logs, screenshots, backups, and exported support
  bundles before attaching them to issues or pull requests.
- Repeat secret scanning, ignored-file checks, and visual asset review before the
  first commit and after adding deployment automation.
- The approved local object-store cleanup completed successfully. Do not copy
  or restore discarded `.git` data from backups into the publication clone.

## Publication State

The repository has not been pushed, no remote has been created, and no Git
history has been rewritten. Publication remains blocked pending final owner
review and explicit commit/push approval.
