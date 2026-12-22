# AGENTS.md

Guidance for AI coding agents and people working in this repository.

## Handling secrets

These rules apply to AI agents and humans.

**Never write a secret anywhere it can be stored or shared.** This covers API
keys, tokens, passwords, connection strings, private keys and lists of account
credentials. Keep them out of source, tests, docs, fixtures, notebooks, logs,
commit messages, PR and issue text, and chat.

**Where secrets live**

- Read secrets from environment variables.
- Keep `.env` files untracked. Put only placeholder values in `.env.example`.
- In CI and deployments, use GitHub Actions secrets or the host's secret store.
- Client-side variables (`VITE_*`, `EXPO_PUBLIC_*`) are public. Never put a
  secret in them.

**Before committing**

- Review the staged diff (`git diff --staged`) for secrets.
- Run `gitleaks` if it is available.
- Do not weaken or bypass secret scanning, or widen its allowlists, without the
  owner's approval.

**If you find a secret**

1. Stop. Do not print or copy the value.
2. Tell the owner the file path and the kind of secret, nothing more.
3. Assume it is compromised. The owner revokes or rotates it first. Deleting the
   line or rewriting history is not enough.
4. In a public repository, do not publish a diff or description that exposes or
   points to a live secret.
