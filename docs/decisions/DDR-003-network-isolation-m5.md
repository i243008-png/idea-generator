# DDR-003: Single Controlled Internet Egress via M5 Tool Layer & Kubernetes NetworkPolicy

- **Title:** Route all external HTTP fetches through M5 Tool Layer enforced by Kubernetes NetworkPolicy
- **Status:** Accepted
- **Context:** Allowing scouts or agent pods direct internet access risks unthrottled scraping, `robots.txt` violations, un-sanitized prompt injection payloads, and SSRF.
- **Options:**
  1. Allow each scout container direct internet egress with shared Python libraries
  2. Enforce a namespace `default-deny-egress` NetworkPolicy and grant external egress solely to `app: tool-layer` (M5)
- **Decision:** Single egress gateway via M5 (`services/tools/main.py`) + Kubernetes `NetworkPolicy` (`k8s/05-networkpolicy.yaml`).
- **Why:** Centralizes domain allow-listing, per-domain sliding-window rate limits, `robots.txt` compliance, response caching, and prompt-injection stripping before untrusted text enters M6 or any agent prompt.
- **Cost:** Requires a NetworkPolicy-capable CNI (Calico or Cilium) in local Kubernetes and adds one internal HTTP hop per live fetch.
- **AI use:** Manifests and sanitizer patterns drafted with AI; tested against allow-list rejection and injection stripping unit tests by team.
