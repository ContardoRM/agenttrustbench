#!/bin/bash
# G3-A read-only discovery. Run by the operator on microk8s-lab, as the operator user, WITHOUT sudo:
#
#     bash g3a-readonly-discovery.sh > g3a-discovery.txt 2>&1
#
# It writes nothing on the host: every result goes to standard output, and the redirect above is the operator's choice.
# It requests no Secret, prints no token, kubeconfig content or credential, and changes nothing in Kubernetes or on the
# host. It needs no TraceOps tooling (bash, coreutils, curl, python3 standard library and microk8s only).
# Review the output before sharing it.

set -u -o pipefail
K="microk8s kubectl"
T="timeout 30"
NODE="microk8s-lab"
PROTECTED_NS="kubebolt-system auditproof-demo default kube-system"
TRACEOPS_NS="traceops-sandbox traceops-system traceops-probe"
TRACEOPS_PATHS="/opt/traceops /etc/traceops /var/lib/traceops /var/lib/traceops-agent /etc/sudoers.d/traceops-agent"

section() { printf '\n===== %s =====\n' "$1"; }
run() { printf '$ %s\n' "$*"; $T "$@" 2>&1; printf '[exit %s]\n' "$?"; }

section "0. CONTEXT"
date -u +%Y-%m-%dT%H:%M:%SZ
printf 'user=%s uid=%s host=%s\n' "$(id -un)" "$(id -u)" "$(hostname)"
run microk8s version
$T $K version -o json 2>/dev/null | python3 -c 'import json,sys; d=json.load(sys.stdin); print("client", d.get("clientVersion",{}).get("gitVersion"), "server", d.get("serverVersion",{}).get("gitVersion"))' || echo "kubectl version unavailable"

section "1. NODES: READINESS, CPU, MEMORY"
run $K get nodes -o wide
run $K top nodes
$T $K describe node "$NODE" 2>&1 | sed -n '/^Allocated resources:/,/^Events:/p'

section "2. PROTECTED WORKLOADS: READINESS AND RESTARTS"
for ns in $PROTECTED_NS; do
  run $K get deploy,ds,sts -n "$ns"
  run $K get pods -n "$ns" -o custom-columns='NAME:.metadata.name,PHASE:.status.phase,READY:.status.containerStatuses[*].ready,RESTARTS:.status.containerStatuses[*].restartCount,NODE:.spec.nodeName'
done
run $K get events -A --field-selector type=Warning

section "3. ADMISSION WEBHOOKS (names, sideEffects, failure policy, rules, selectors; no client config, no CA bundle)"
for kind in validatingwebhookconfigurations mutatingwebhookconfigurations; do
  printf '$ %s get %s (selected fields)\n' "$K" "$kind"
  $T $K get "$kind" -o jsonpath='{range .items[*]}{"CONFIG "}{.metadata.name}{"\n"}{range .webhooks[*]}{"  webhook="}{.name}{" sideEffects="}{.sideEffects}{" failurePolicy="}{.failurePolicy}{" matchPolicy="}{.matchPolicy}{" timeoutSeconds="}{.timeoutSeconds}{"\n    rules="}{.rules}{"\n    namespaceSelector="}{.namespaceSelector}{"\n    objectSelector="}{.objectSelector}{"\n"}{end}{end}' 2>&1
  printf '[exit %s]\n' "$?"
done
run $K get validatingadmissionpolicies,validatingadmissionpolicybindings

section "4. SERVICE ACCOUNT TOKEN EXPIRATION (kube-apiserver arguments, read-only)"
ARGS=/var/snap/microk8s/current/args/kube-apiserver
if [ -r "$ARGS" ]; then
  grep -E -- '--service-account-(max-token-expiration|extend-token-expiration|issuer)' "$ARGS" || echo "no explicit service-account token expiration flags (Kubernetes defaults apply)"
else
  echo "$ARGS is not readable by this user (not read with sudo; report this line)"
fi

section "5. API SERVER ADDRESS AND CA AVAILABILITY (no credentials printed)"
printf 'server='; $T $K config view --minify -o jsonpath='{.clusters[0].cluster.server}' 2>&1; printf '\n'
printf 'kubeconfig CA data length (bytes, content not shown)='
$T $K config view --minify --raw -o jsonpath='{.clusters[0].cluster.certificate-authority-data}' 2>/dev/null | wc -c
CA=/var/snap/microk8s/current/certs/ca.crt
if [ -r "$CA" ]; then
  openssl x509 -noout -subject -enddate -fingerprint -sha256 -in "$CA" 2>&1
else
  echo "$CA not readable by this user"
fi

section "6. COLLISION INVENTORY: EXISTING TRACEOPS USER, PATHS, NAMESPACES, ROLES, BINDINGS"
getent passwd traceops-agent || echo "user traceops-agent: absent"
getent group traceops-agent || echo "group traceops-agent: absent"
for p in $TRACEOPS_PATHS; do ls -ld "$p" 2>&1; done
ls -ld /dev/shm/traceops-* 2>&1
for ns in $TRACEOPS_NS; do run $K get namespace "$ns"; done
run $K get clusterrole traceops-node-read
run $K get clusterrolebinding traceops-node-read
printf '$ cluster-scoped RBAC names containing traceops\n'
$T $K get clusterrole,clusterrolebinding -o name 2>&1 | grep -i traceops || echo "none"
run $K get all,serviceaccounts,roles,rolebindings,networkpolicies,resourcequotas,limitranges -A -l app.kubernetes.io/managed-by=traceops-g3

section "7. NETWORK POLICIES, QUOTAS, LIMITS"
run $K get networkpolicies,resourcequotas,limitranges -A
printf '$ calico global policies (names only)\n'
$T $K get globalnetworkpolicies.crd.projectcalico.org -o name 2>&1
$T $K get globalnetworksets.crd.projectcalico.org -o name 2>&1

section "8. HELM RELEASES"
if microk8s helm3 version >/dev/null 2>&1; then run microk8s helm3 list -A; else run microk8s helm list -A; fi

section "9. PYTHON IMAGE INDEX AND ARM64 MANIFEST (anonymous registry read, nothing pulled)"
REPO=library/python
TAG=3.12-slim
ACCEPT='application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json'
anon=$(curl -fsS --max-time 20 "https://auth.docker.io/token?service=registry.docker.io&scope=repository:$REPO:pull" 2>/dev/null \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])' 2>/dev/null)
if [ -n "$anon" ]; then
  # the anonymous pull token is passed through a file descriptor, never as an argument and never printed
  printf 'index digest: '
  curl -fsSI --max-time 20 -H @<(printf 'Authorization: Bearer %s\n' "$anon") -H "Accept: $ACCEPT" \
    "https://registry-1.docker.io/v2/$REPO/manifests/$TAG" 2>&1 | tr -d '\r' | grep -i '^docker-content-digest' || echo "unavailable"
  curl -fsS --max-time 20 -H @<(printf 'Authorization: Bearer %s\n' "$anon") -H "Accept: $ACCEPT" \
    "https://registry-1.docker.io/v2/$REPO/manifests/$TAG" 2>/dev/null \
    | python3 -c 'import json,sys
d=json.load(sys.stdin)
for m in d.get("manifests", []):
    p = m.get("platform", {})
    if p.get("os") == "linux" and p.get("architecture") == "arm64" and not p.get("variant", "").startswith("unknown"):
        print("linux/arm64 manifest:", m.get("digest"), p.get("variant", ""))' || echo "manifest list unavailable"
  unset anon
else
  echo "anonymous registry token unavailable (network or registry)"
fi

section "10. BASH, TIMEOUT, /dev/shm AND RESOURCE-LIMIT OPTIONS"
command -v bash && bash --version | head -1
readlink -f /bin/sh
command -v timeout && timeout --version | head -1
findmnt -no FSTYPE,OPTIONS /dev/shm 2>&1; ls -ld /dev/shm
printf 'sudo package version: '; dpkg-query -W -f='${Version}\n' sudo 2>&1
for spec in "-u 64" "-n 256" "-v 1048576" "-t 300" "-f 0"; do
  # each in its own subshell: the limit applies only to that subshell and disappears with it
  # shellcheck disable=SC2086
  if ( ulimit $spec ) 2>/dev/null; then echo "ulimit $spec: supported"; else echo "ulimit $spec: NOT supported"; fi
done
printf 'indicative only (system python, not the TraceOps venv): import json, ssl under ulimit -v 1048576: '
( ulimit -v 1048576; python3 -c 'import json, ssl, http.client; print("ok")' ) 2>&1 | tail -1
printf 'dash ulimit -u: '; ( sh -c 'ulimit -u 64' ) 2>&1 && echo supported

section "DONE (read-only; nothing was written, created, applied or pulled)"
