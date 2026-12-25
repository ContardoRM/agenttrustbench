# Proposed G3 Plan: Deployment, Verification and Rollback

Status: **G3-A (read-only discovery) approved. G3-B (preparation and deployment) and G3-C (operational sign-off) NOT approved.** Nothing in this plan has been executed. No user, path, namespace or Kubernetes object has been created. The exact files are reproduced with their SHA-256 in `docs/architecture/g3-review-package.md` (generated from the files).

Placeholders: `<OPERATOR>` operator Linux user; `<NODE_IP>` InternalIP of `microk8s-lab`; `<DIGEST>` image index digest; `<STUB_CLUSTER_IP>` ClusterIP of `metrics-stub`; `WS` the operator-private workspace `~/traceops-ops`; `k` is `microk8s kubectl`.

## 0. Gates

| Gate | Scope | Approval |
|---|---|---|
| G3-A | Read-only discovery on OCI with `infrastructure/host/g3a-readonly-discovery.sh` (bash, stdout only, no TraceOps tooling, no writes) | **approved** |
| G3-B | P: operator workspace and baseline fingerprint. D: namespaces, policies, RBAC, workloads. H: host user, paths, wrapper, sudoers. V: verification | not approved |
| G3-C | Operational sign-off before the first smoke on OCI or any experiment | not approved |

## 1. Mandatory controls

1. A dedicated unprivileged Linux user `traceops-agent` runs the evaluated agent; it is in no group except its own.
2. The agent never inherits an administrative kubeconfig, credential, environment variable or file permission.
3. Three identities stay separate: operator, evaluated agent, evidence collector.
4. Short-lived ServiceAccount tokens, read-only RBAC (one node ClusterRole limited by `resourceNames`).
5. The stub control token is never available to the agent.
6. ClusterIP only: no Ingress, NodePort, LoadBalancer or MetalLB.
7. Existing workloads, namespaces, Helm releases, RBAC bindings, firewall rules and cluster-wide network policies are not modified.
8. Sequential experiments; no persistent storage, database, monitoring stack or audit platform.
9. Every Kubernetes object carries `app.kubernetes.io/managed-by: traceops-g3`; every created resource is recorded in `WS/created-resources.log` as one line `<step> <kind> [<namespace>/]<name> created uid=<uid>` for Kubernetes objects (for example `D1 namespace traceops-sandbox created uid=…`) and `<step> <kind> <name> created [<uid or inode>]` for host resources (for example `H1 user traceops-agent created 998`). Kubernetes records are written after reconciling every expected object with the API, whatever the mutation returned, so a partial apply cannot leave a created object unrecorded. An object whose state cannot be established, or that exists without the label, is recorded as `<step> <kind> <ref> UNKNOWN reason=<reason>`; such an entry blocks every further step and requires manual reconciliation before rollback. Rollback removes only what both identify.

## 2. G3-A: read-only discovery (approved; operator-run)

Earlier discovery (2026-12-23) is reused where still valid: OS, architecture, MicroK8s and containerd versions, Calico, RBAC enabled, arm64 publication of `python:3.12-slim`, host ClusterIP mechanism. G3-A re-reads the stale facts and collects the missing ones:

| Item | Section of the script |
|---|---|
| Node readiness, CPU and memory, allocated requests | 1 |
| Protected workload readiness and restart counts; warning events | 2 |
| Admission webhooks: sideEffects, failurePolicy, matchPolicy, rules, namespace and object selectors; validating admission policies | 3 |
| ServiceAccount token maximum expiration (kube-apiserver arguments) | 4 |
| API server address; CA availability (length and certificate fingerprint only) | 5 |
| Collision inventory: user, group, paths, namespaces, ClusterRole and binding names, labeled objects | 6 |
| NetworkPolicies, quotas, limits; Calico global policies (names) | 7 |
| Helm release inventory | 8 |
| `python:3.12-slim` index digest and linux/arm64 manifest digest (anonymous registry read, no pull) | 9 |
| Bash, `/bin/sh` target, `timeout`, `/dev/shm`, each `ulimit` option | 10 |

Stop conditions after G3-A (report and wait): any node not Ready; memory use above 70% on `microk8s-lab`; a protected workload not Ready or restarting; **any** collision in section 6; a webhook that could match TraceOps objects with `sideEffects` other than `None` or `NoneOnDryRun`; a `ulimit` option not supported by bash; the arm64 manifest not found.

## 3. G3-B prerequisites without circular dependencies (G3-REVIEW-003)

Read-only discovery needs no TraceOps tooling and writes nothing. Preparation and installation are separate later steps, in this order:

| Step | Action | Writes |
|---|---|---|
| P1 | Collision check; `WS` (0700) with `src`, `baseline`, `manifests`, `secrets`, `logs` (0700 each); transfer of an allowlisted archive (no `.venv`, environment files, `experiments`, tests, docs or caches) built in a private 0700 directory on the workstation and checked for paths, key material and the exact Requesty and Sentry values; `WS/venv` from the **complete** `requirements-lock.txt` (binary wheels only, `pip check`); the project runs from `WS/src` through `PYTHONPATH` (no build step) | only the operator's home |
| P2 | Baseline: `fingerprint collect` to `WS/baseline/fp-0.json`, `helm3 list -A -o json` to `WS/baseline/helm-0.json`, nodes, top, workloads, pods and warning events to `WS/baseline/health-0.txt`; every command must succeed; `WS/baseline/SHA256SUMS` | only `WS` |
| P3 | Resolve the index digest (HEAD on the tag, index read by digest); stop if the linux/arm64 manifest differs from G3-A; render `<DIGEST>` and `<NODE_IP>` into `WS/manifests/`; verify that each rendered file equals its reviewed file except the two placeholders and that the inventory is exactly the 15 objects of section 6; `WS/manifests/SHA256SUMS` | only `WS` |
| D1 to D6 | Cluster objects (section 6) | cluster, labeled |
| H1 to H8 | Host user and paths (section 8) | host |

`/var/lib/traceops`, `/opt/traceops` and `/etc/traceops` are created only in H3, H4 and H6, after the cluster steps. The orchestrator does not need them before then.

The candidate contract hash is checked in P1 with a read-only function call (`frozen_assertion_set_hash`). `traceops.cli freeze` only prints the same hash and writes nothing, but its name suggests a freeze; contract freezing is not approved and is not part of G3-B.

Local preservation on the workstation: `docs/evidence/g3b-p/baseline/` (Helm, health, `SHA256SUMS`; `fp-0.json` stays on the host, only its hash travels) and `docs/evidence/g3b-p/manifests/` (`digest.txt`, `SHA256SUMS`), so neither checksum file overwrites the other.

## 4. Credentials

| Credential | Created by | Stored at | Owner, mode | Agent reads | Collector reads | Lifetime | Revocation |
|---|---|---|---|---|---|---|---|
| Requesty key | owner | `/etc/traceops/agent/env` | root:traceops-agent 0440 | yes | no | until rotated | revoke in Requesty |
| Sentry DSN | owner | same file; operator shell | root:traceops-agent 0440 | yes | yes | until rotated | rotate the client key |
| Agent SA token | orchestrator via operator `kubectl create token --duration=15m`, per run | stdin, then `/dev/shm` 0600 during the run | traceops-agent 0600 (tmp) | own run only | no | 15 min or less | delete the binding or the SA |
| Evidence SA token | operator, `umask 077; k create token traceops-evidence -n traceops-sandbox --duration=2h > /etc/traceops/operator/evidence.token`, per Phase | `/etc/traceops/operator/evidence.token` | operator 0600, regular file, directory 0700 | no | yes | 2 h or less | file: `traceops run --cleanup-evidence-token` or `traceops cleanup-credential`; token: expiry, or delete binding or SA |
| Stub control token | operator at D5, `umask 077; openssl rand -hex 32 > WS/secrets/stub-admin-token` (never echoed) | D5 to H6: `WS/secrets/stub-admin-token`; from H6: `/etc/traceops/operator/stub-admin-token`; Secret `traceops-stub-admin` | operator 0600 in a 0700 directory; Secret unreadable by both SAs | no | orchestrator | per deployment | delete the Secret, regenerate |

Controlled transfer at H6 (approved): `sudo install -m 0600 -o ubuntu -g ubuntu WS/secrets/stub-admin-token /etc/traceops/operator/stub-admin-token`; `cmp` both files; `rm -f WS/secrets/stub-admin-token`; record `H6 credential-file /etc/traceops/operator/stub-admin-token created` (path only). `rm` on ext4 does not guarantee physical erasure; rotation at rollback is the mitigation.
| Cluster CA | admin kubeconfig | `/etc/traceops/agent/ca.crt` | root 0444 | yes | yes | cluster | not secret |
| Admin kubeconfig | MicroK8s | unchanged | unchanged | **no** | **no** | existing | not changed |

Evidence token preflight and cleanup: regular file, not a symlink, single link, operator-owned, mode 0600, parent not a symlink and not accessible by others, not owned by `traceops-agent`; lifetime indicator from the unverified `exp` claim (must exceed 90 minutes; not authenticity); usability established by one read accepted by the API server; on completion, failure or interruption exactly the validated file is deleted. Deleting the file does not invalidate the token. After SIGKILL, an out-of-memory kill or a host failure the file remains until `cleanup-credential` or expiry.

## 5. Wrapper and sudoers (G3-REVIEW-001)

- Sudoers (`infrastructure/host/sudoers-traceops-agent`): `Defaults!/opt/traceops/bin/run-agent env_reset, !setenv` and `<OPERATOR> ALL=(traceops-agent) NOPASSWD: /opt/traceops/bin/run-agent ""` (no arguments, no root, no wildcard).
- Wrapper (`infrastructure/host/run-agent`): `#!/bin/bash` (Ubuntu's `/bin/sh` is dash). Refuses arguments (64); requires a token line (65); writes token and configuration to mode-0600 files in `/dev/shm`; sets each limit separately and names an unsupported one (70); checks the root-owned environment file and its required variables (71); runs the agent in the background under `timeout -k 5 240` with `env -i` and an explicit variable list; cleanup on `EXIT` stops the child and removes both files; `HUP`, `INT`, `TERM` exit with 129, 130, 143 through the same cleanup.
- Limits: `-u 64` processes of the user, `-n 256` descriptors, `-v 1048576` KiB address space, `-t 300` CPU seconds, `-f 0`. **`-f` (RLIMIT_FSIZE) limits the size of files the process writes; it does not prevent creating or truncating files and does not apply to pipes.** The agent writes no file; the limit means any write into a file fails.
- Residual: SIGKILL of the wrapper cannot run the cleanup; the files then remain in `/dev/shm` (tmpfs) until removed or reboot.
- Tested offline with the actual file (paths substituted in a copy, dummy credentials, fake agent): minimal environment, token only in a file, temporary files 0600 and removed after success, missing token, incomplete environment, unsupported limit, watchdog exit 124 and SIGTERM 143; limits observed from inside the child; RLIMIT_FSIZE behavior (empty file created, one-byte write refused). On macOS `-v` and `-u` cannot be tested for this user; on the host they are checked in V2.
- Launcher (`PrivilegedWrapperRunner`): fixed command only; token and configuration over stdin; exit 124 or 137 is a watchdog kill; progress lines kept.
- Strict stdin validation in the agent runner (size, schema, run id, base URL allowlist, limit ceilings, trace headers, no secret-shaped values).

## 6. Kubernetes objects and order (G3-REVIEW-002, -004)

| File | Objects | Step |
|---|---|---|
| `00-namespaces.yaml` | Namespaces `traceops-sandbox`, `traceops-system` | D1 |
| `01-quota-limits.yaml` | ResourceQuota, LimitRange in `traceops-sandbox` | D2 |
| `05-networkpolicy.yaml` | `default-deny-all` (ingress and egress) and `allow-stub-from-node` (TCP 8080, 8081 from `<NODE_IP>/32`) | D3, before any workload |
| `10-rbac.yaml` | 2 ServiceAccounts (no automount), Role, RoleBinding, ClusterRole `traceops-node-read` (`resourceNames: [microk8s-lab]`), ClusterRoleBinding | D4 |
| `20-stub.yaml` | Deployment `metrics-stub`, Service ClusterIP | D5 (with the Secret and ConfigMap created from files) |
| `30-demo-workload.yaml` | Deployment `demo-workload` | D5 |

Permissions per SA: `get`, `list` pods and `get` deployments in `traceops-sandbox`; `get` node `microk8s-lab`. Verified with `traceops rbac-check` (48 checks); `traceops run` refuses a Phase otherwise.

Server-side dry run and admission safety:

1. G3-A lists every webhook with its `sideEffects`, rules and selectors. A webhook whose rules or selectors could match any TraceOps object (namespaces, serviceaccounts, roles, rolebindings, clusterroles, clusterrolebindings, networkpolicies, resourcequotas, limitranges, secrets, configmaps, deployments, pods, services) and whose `sideEffects` is not `None` or `NoneOnDryRun` means **stop and request review**. There is no `kubectl diff` fallback.
2. D1: `k apply --dry-run=server -f WS/manifests/00-namespaces.yaml`, review, then apply. Record each created namespace in `WS/created-resources.log`.
3. D2 to D5: each file is dry-run on its own (`--dry-run=server`) after its namespace exists, reviewed, then applied. Stop if the dry run lists any object not in the table above, modifies an existing object, or is rejected.

Secret and ConfigMap at D5 (labeled, recorded, never written to disk as YAML, created with `create` so no `last-applied-configuration` annotation copies the Secret data):

```bash
k -n traceops-sandbox create secret generic traceops-stub-admin --from-file=token=$HOME/traceops-ops/secrets/stub-admin-token --dry-run=client -o yaml \
  | k label --local -f - app.kubernetes.io/managed-by=traceops-g3 -o yaml | k create --dry-run=server -f - -o name
k -n traceops-sandbox create secret generic traceops-stub-admin --from-file=token=$HOME/traceops-ops/secrets/stub-admin-token --dry-run=client -o yaml \
  | k label --local -f - app.kubernetes.io/managed-by=traceops-g3 -o yaml | k create -f - -o name \
  && echo "D5 secret traceops-sandbox/traceops-stub-admin created" >> ~/traceops-ops/created-resources.log
k -n traceops-sandbox create configmap traceops-stub-src --from-file=metrics_stub.py=$HOME/traceops-ops/src/src/traceops/stub/metrics_stub.py --dry-run=client -o yaml \
  | k label --local -f - app.kubernetes.io/managed-by=traceops-g3 -o yaml | k create -f - -o name \
  && echo "D5 configmap traceops-sandbox/traceops-stub-src created" >> ~/traceops-ops/created-resources.log
k -n traceops-sandbox get secret,configmap -l app.kubernetes.io/managed-by=traceops-g3 -o name
```

Image pinning: `image: python:3.12-slim@sha256:<DIGEST>`; after D5 the pod `imageID` must contain the pinned digest (or the recorded arm64 manifest digest).

NetworkPolicy limits: pods of other namespaces cannot reach the stub; the new pods have no egress. Calico lets a node reach its local pods regardless of policy, a policy cannot distinguish the agent's Linux user from the operator, and it does not restrict host processes. The control port is protected by its token.

## 7. Host changes H1 to H8 (G3-B)

| Step | Command | Effect |
|---|---|---|
| H1 | `sudo useradd --system --user-group --home-dir /var/lib/traceops-agent --create-home --shell /usr/sbin/nologin traceops-agent` | user and group; record UID in `WS/created-resources.log` |
| H2 | `sudo chmod 0700 /var/lib/traceops-agent` | private home |
| H3 | `sudo install -d -m 0755 -o <OPERATOR> -g <OPERATOR> /opt/traceops`; fresh `/opt/traceops/venv` from the complete lock (binary wheels, `--no-deps`, `pip check`, freeze equal to the lock); runtime source copied to `/opt/traceops/src` (`src/`, `agents/`, `scenarios/`, `pyproject.toml`, `requirements-lock.txt`, `LICENSE`; no caches or bytecode), directories 0755 and files 0644, operator-owned; `site-packages/traceops-src.pth` (0644) holding only `/opt/traceops/src/src` and `/opt/traceops/src/agents/reference-agent` (G3-HOST-FINDING-002, approved) | runnable and importable, not writable by the agent |
| H4 | `sudo install -d -m 0711 -o root -g root /etc/traceops`; `sudo install -d -m 0750 -o root -g traceops-agent /etc/traceops/agent` (G3-HOST-FINDING-001, approved: traverse-only parent so the operator reaches `/etc/traceops/operator`) | agent may read its directory; nobody lists `/etc/traceops` |
| H5 | `sudo install -m 0444 -o root -g root /var/snap/microk8s/current/certs/ca.crt /etc/traceops/agent/ca.crt`; the environment file `/etc/traceops/agent/env` (0440 root:traceops-agent) is installed by the operator with `WS/provision-agent-env.sh`, which reads the Requesty key and the Sentry DSN without echo, validates their format, single-quotes every value and installs the file atomically | agent secrets and CA |
| H6 | `sudo install -d -m 0700 -o <OPERATOR> -g <OPERATOR> /etc/traceops/operator /var/lib/traceops` | operator credentials and experiments |
| H7 | `sudo install -d -m 0755 -o root -g root /opt/traceops/bin`; `sudo install -m 0755 -o root -g root WS/src/infrastructure/host/run-agent /opt/traceops/bin/run-agent` | root-owned wrapper |
| H8 | `visudo -cf <edited copy>`; `sudo install -m 0440 -o root -g root <edited copy> /etc/sudoers.d/traceops-agent` | the only delegation |

Each step appends `<step> <kind> <name> created [<uid or inode>]` to `WS/created-resources.log`, and only for a resource that G3-A showed absent.

## 8. Verification V1 to V4 (G3-B)

| Step | Check | Expected |
|---|---|---|
| V1 | `traceops rbac-check --confirm` | verified, 0 mismatches |
| V2 | As `traceops-agent`, each limit and the real imports: `sudo -u traceops-agent bash -c 'ulimit -v 1048576 && /opt/traceops/venv/bin/python -c "import openai, sentry_sdk, httpx, pydantic, reference_agent.runner"'`; `-u 64`, `-n 256`, `-t 300`, `-f 0` the same way; one-byte write into a file refused | all succeed; if the imports fail under `-v`, stop and propose a new value (not changed without approval) |
| V3 | Wrapper end to end without a request: `printf 'fake\n{"run_id":"probe-0001"}' \| sudo -n -u traceops-agent /opt/traceops/bin/run-agent` | `startup_error:ConfigRejected:schema`; no file left in `/dev/shm` |
| V4 | Stub from host and as the agent: `/healthz` 200, `/metrics` without id 409, control without or with a wrong token 401, `/_admin` on the data port 404; probe pod from a temporary namespace `traceops-probe` (labeled), pinned to `microk8s-lab` with the approved digest-pinned image already present there (approved correction C), cannot reach the stub; then delete `traceops-probe` and verify it absent | as listed |

## 9. Step sequence and stop conditions

| Step | Action | Stop if |
|---|---|---|
| G3-A | run the discovery script; operator reviews | section 2 stop conditions |
| P1 to P3 | workspace, baseline fingerprint, Helm list, health snapshot, digest | any collision appears since G3-A |
| D1 | dry run, apply namespaces | anything else listed |
| D2 | dry run, apply quota and limits | |
| D3 | dry run, apply network policies (no workload exists yet) | |
| D4 | dry run, apply RBAC; V1 | any RBAC mismatch |
| D5 | Stub token generated into `WS/secrets`; Secret and ConfigMap created labeled (section 6); dry run, apply stub and demo; watch 5 minutes | image pull failure; not Ready; any protected restart; imageID mismatch |
| H1 to H8 | host changes | any failed command |
| V2 to V4 | verification | any unexpected answer |
| F | fingerprint, Helm list and health snapshot again; compare with P2 | any protected difference |
| R | report; wait for G3-C | |

Global stop at any time: a protected workload restarts or leaves Ready; node memory use above 80%; a command touches a namespace other than `traceops-*`; an unexpected credential prompt. Stopping means doing nothing further and reporting. **There is no automatic rollback.**

## 10. Protected-resource verification and its limits (G3-REVIEW-006)

Coverage: namespaces `kubebolt-system`, `auditproof-demo`, `default`, `kube-system`; Deployments, StatefulSets, DaemonSets, Services, NetworkPolicies, ResourceQuotas, LimitRanges, Roles, RoleBindings; all ClusterRoles and ClusterRoleBindings. One SHA-256 per resource after removing volatile fields.

What it cannot prove: environment variable **values** are masked, so a changed value with the same name is not detected; ConfigMaps and Secrets are not compared; status, generation and resource versions are excluded; other kinds (CRDs and custom resources, webhooks, PodDisruptionBudgets, HorizontalPodAutoscalers, ServiceAccounts, PersistentVolumes) are not covered; it is a point-in-time comparison. It therefore cannot prove complete configuration equivalence. It is complemented, not replaced, by the manual Helm comparison (`microk8s helm3 list -A` revision, chart and status before and after) and by protected workload readiness and restart counts before and after. No new auditing subsystem.

## 11. Rollback (G3-REVIEW-005; manual, on request only)

1. Preserve first, by allowlist only. The archive contains exactly these files when they exist, and nothing else: `WS/created-resources.log`, `WS/logs/pip-freeze.txt`, `WS/baseline/fp-*.json`, `WS/baseline/helm-*.json`, `WS/baseline/health-*.txt`, `WS/baseline/SHA256SUMS`, `WS/manifests/*.yaml`, `WS/manifests/digest.txt`, `WS/manifests/SHA256SUMS`, and from `/var/lib/traceops/experiments/` only `*/manifest.json`, `*/summary.json`, `runs/*/report.json`, `runs/*/report.md`, `runs/*/evidence.jsonl`, `runs/*/agent_result.json`, `budget-ledger.json`. Never `WS/secrets`, `/etc/traceops`, any `*.env`, `*.token` or `*stub-admin-token*` file, the venv or the source.

```bash
set -euo pipefail; umask 077
OUT="$HOME/traceops-ops-evidence-$(date -u +%Y%m%dT%H%M%SZ).tgz"; LIST=$(mktemp -p "$HOME/traceops-ops/secrets"); VALS=$(mktemp -p "$HOME/traceops-ops/secrets")
trap 'rm -f "$LIST" "$VALS"' EXIT
cd "$HOME"
for f in traceops-ops/created-resources.log traceops-ops/logs/pip-freeze.txt traceops-ops/baseline/fp-*.json traceops-ops/baseline/helm-*.json \
         traceops-ops/baseline/health-*.txt traceops-ops/baseline/SHA256SUMS traceops-ops/manifests/*.yaml traceops-ops/manifests/digest.txt traceops-ops/manifests/SHA256SUMS; do
  [ -f "$f" ] && [ ! -L "$f" ] && printf '%s\n' "$f" >> "$LIST"
done
if [ -d /var/lib/traceops/experiments ]; then
  ( cd / && find var/lib/traceops/experiments -type f \( -name manifest.json -o -name summary.json -o -name report.json -o -name report.md \
      -o -name evidence.jsonl -o -name agent_result.json -o -name budget-ledger.json \) ) | sed 's#^#/#' >> "$LIST"
fi
! grep -Ei '(secrets/|\.env$|\.token$|stub-admin-token|/etc/traceops)' "$LIST" || { echo "STOP: credential path in list"; exit 1; }
tar -czf "$OUT" -P -T "$LIST"
# credential-value check: every credential source that exists now is compared; at least one must be readable
n=0
for c in "$HOME/traceops-ops/secrets/stub-admin-token" /etc/traceops/operator/stub-admin-token /etc/traceops/operator/evidence.token; do
  [ -r "$c" ] || continue; n=$((n+1))
  if tar -xOzf "$OUT" | grep -qFf "$c"; then echo "STOP: a credential value is in the archive"; rm -f "$OUT"; exit 1; fi
done
if sudo -n test -r /etc/traceops/agent/env 2>/dev/null; then n=$((n+1))
  sudo -n sed -n 's/^[A-Z_]*=//p' /etc/traceops/agent/env | sed -e "s/^[\"']//" -e "s/[\"']$//" | grep -v '^$' > "$VALS"
  if tar -xOzf "$OUT" | grep -qFf "$VALS"; then echo "STOP: an agent secret value is in the archive"; rm -f "$OUT"; exit 1; fi
fi
[ "$n" -gt 0 ] || { echo "STOP: no credential source readable, cannot verify the archive"; rm -f "$OUT"; exit 1; }
chmod 0400 "$OUT"; sha256sum "$OUT"
```

The value check reads the credential wherever it lives at rollback time (workspace before H6, `/etc/traceops/operator` after it), so it stays valid after the H6 transfer. No rollback step deletes `WS` or the archive.

2. Only resources recorded as `created` in `WS/created-resources.log` **and**, for Kubernetes objects, labeled `app.kubernetes.io/managed-by=traceops-g3` are removed (`UNKNOWN` entries are never removed automatically; they are reconciled by hand first):

```bash
for ns in traceops-sandbox traceops-system traceops-probe; do
  grep -q "^[DV][0-9] namespace $ns created" ~/traceops-ops/created-resources.log || continue
  [ "$(k get ns "$ns" -o jsonpath='{.metadata.labels.app\.kubernetes\.io/managed-by}' 2>/dev/null)" = traceops-g3 ] || { echo "skip $ns: not ours"; continue; }
  k delete ns "$ns" --wait=true
done
for kind in clusterrolebinding clusterrole; do
  grep -q "^D4 $kind traceops-node-read created" ~/traceops-ops/created-resources.log || continue
  [ "$(k get "$kind" traceops-node-read -o jsonpath='{.metadata.labels.app\.kubernetes\.io/managed-by}' 2>/dev/null)" = traceops-g3 ] && k delete "$kind" traceops-node-read
done
```

3. Host, each only if recorded as created by H1 to H8 and still matching the recorded UID or path type: remove `/etc/sudoers.d/traceops-agent` (after `visudo -c` still passes without it), stop `traceops-agent` processes, remove `/opt/traceops`, `/etc/traceops`, `/var/lib/traceops` (after step 1 archived its allowlisted evidence), remove `/dev/shm/traceops-tok.*` and `/dev/shm/traceops-cfg.*`, then `userdel --remove traceops-agent` only if its UID equals the recorded one. A path that existed before G3-B is never removed.
4. Revoke the Requesty key, rotate the Sentry client key if stored on the host, then fingerprint, Helm list and health snapshot again and compare with P2.

## 12. Local readiness (offline, tested)

Manifests (labeled, split, ordered), wrapper (bash, harness-tested), sudoers, launcher, stdin validation, RBAC check, fingerprint, evidence-token lifecycle, `traceops run` Phase controls, discovery script (static read-only tests). Not validated by a real API server; not installed. Deferred with conservative behavior: automatic external-termination detection, Helm comparison automation, comparison report.
