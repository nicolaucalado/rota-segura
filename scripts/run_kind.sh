#!/usr/bin/env bash
# Build the image, create a local Kubernetes cluster with kind, deploy the
# service and test it through a port-forward.
#
# Requires: docker, kind, kubectl, python (for the two test scripts) and the
# model artifacts (run `uv run python train.py` first).
# On Windows run it from Git Bash or WSL.
set -euo pipefail
cd "$(dirname "$0")/.."

IMAGE=rota-segura:v0.1.0
CLUSTER=rota-segura

docker build -t "$IMAGE" .

if ! kind get clusters | grep -qx "$CLUSTER"; then
  kind create cluster --name "$CLUSTER"
fi
kind load docker-image "$IMAGE" --name "$CLUSTER"

kubectl config use-context "kind-$CLUSTER"
kubectl apply -f k8s/deployment.yaml -f k8s/service.yaml
kubectl rollout status deployment/rota-segura --timeout=180s
kubectl get pods,svc -l app=rota-segura

echo "Testing through a port-forward on http://localhost:8080 ..."
kubectl port-forward svc/rota-segura 8080:80 > /dev/null 2>&1 &
PF_PID=$!
cleanup() {
  kill "$PF_PID" 2>/dev/null || true
  wait "$PF_PID" 2>/dev/null || true
}
trap cleanup EXIT
for _ in $(seq 1 30); do
  curl -fs http://localhost:8080/health > /dev/null && break
  sleep 1
done

if command -v uv >/dev/null 2>&1; then
  PYTHON=(uv run python)
else
  PYTHON=(python)
fi

"${PYTHON[@]}" scripts/test_service.py --url http://localhost:8080
"${PYTHON[@]}" scripts/test_ui.py http://localhost:8080
echo "All kind checks passed."
exit 0
