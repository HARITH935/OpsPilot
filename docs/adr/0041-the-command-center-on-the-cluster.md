# ADR 0041 — The Command Center on the cluster

- **Status:** Accepted (Phase 12, item 8: "deployed via Helm + Argo CD"; Harith, 2026-12-28: finish Phases 12 to 14 in full)
- **Date:** 2026-12-28
- **Builds on:** [ADR 0037](0037-argo-cd-on-the-ci-cluster.md) (Argo CD, in the `k8s` workflow only),
  [ADR 0013](0013-traefik-and-gateway-api.md) (one front door), [ADR 0014](0014-network-policies.md) (closed by default),
  [ADR 0016](0016-publish-without-a-cloud-vm.md) (the public page only replays)
- **Changes:** a new image and chart, a second Argo CD Application, and the shop's front door takes routes from one more
  namespace

## Context
The page existed in two forms: the public replay on GitHub Pages, and `npm run dev` on a laptop. On the CI cluster, the
one place where everything it shows is alive, there was no page: the browser test of "Break it yourself" had to serve it
from the test machine.

## Decision
1. **An image of its own** (`dashboard/Dockerfile`): Node turns the TypeScript into plain files, and a Python server of
   about 50 lines hands them out (`dashboard/server/main.py`: Starlette and uvicorn, which the agent and the Chaos API
   already use). There is no Node in what ships.
2. **A chart of its own** (`deploy/helm/dashboard`) in `opspilot-agent`, with the rest of the platform: one pod, not
   root, read-only disk, no Kubernetes token. Only the front door may call it, and it may call nobody.
3. **One address for the page and its data.** The front door sends `/`, `/assets` and `/recorded` to the page, and `/api`,
   `/auth` and `/graphql` to the api-gateway as before. So the login cookie works without any extra rule. Everything else
   stays a 404.
4. **Argo CD deploys it** in the `k8s` workflow, from the commit under test, as a second Application. Its project may touch
   four kinds of object in that namespace (Deployment, Service, NetworkPolicy, HTTPRoute), because the agent and the
   executor live there too: a Role or a Secret in the page's chart would be refused. Self-heal is **on**, unlike the
   shop's: nothing but Git ever changes the page. The chaos lab's live run, which has no Argo CD, installs the same chart
   with Helm.
5. **Two headers GitHub Pages can't send.** The browser runs scripts from the page's own address only, so text in an
   incident can never become one. And no other site can show the page in a frame, so nobody can be tricked into pressing
   "Approve". They are in one file, `dashboard/server/headers.json`, which the browser tests of every pull request use too.

## Consequences
- **Who may add a route:** an HTTPRoute in `opspilot-agent` can now claim a path at the front door. Nothing that runs there
  can create one: the agent only reads, the executor and the Chaos API change named Deployments.
- **The `k8s` run gets longer** by one image build and one browser test, and it opens every page with live data, on a
  laptop's and on a phone's screen.
- **A change to the page also builds its image** (`images` workflow): both chips, scanned, published from `main`.
- **Not shown:** the GitHub login on this page. It is off on the CI cluster, where nobody can log in to GitHub
  ([ADR 0040](0040-the-live-lab.md)); the demo users log in instead.

## Not chosen
- **nginx:** what most teams use for this, and what a page with real visitors should have (or a CDN). It is not in the
  agreed stack, and here it would be one more server to configure and patch, for one page that only CI opens.
- **The api-gateway hands the page out:** then every changed word on the page is a new version of the gateway.
- **`vite preview`:** made for looking at a build on a laptop; its makers say not to use it as a server.
- **The route in the shop's chart:** possible with a `ReferenceGrant`, but then removing the page would mean changing the shop.
