# Development deployment

This stack reuses the existing `local/biomni-*` images. It does not build or
copy the 14 GB data lake. Only `biomni/` and `services/` are mounted read-only
under `/opt/biomni-next`; secrets and `.runtime/` are not exposed through the
source mount. Development writes go to the ignored `.runtime/workspace`
directory, and the API database has a separate `.runtime/db` mount.

```bash
cd /media/zzy/WinToUSB/biomni-next
mkdir -p .runtime/workspace .runtime/db
cp .env.example .env
docker compose -f deploy/compose.dev.yml up -d
```

The API listens only on `127.0.0.1:18002`, so it can run beside the production
stack on port 8002. Check it with:

```bash
curl http://127.0.0.1:18002/health
docker compose -f deploy/compose.dev.yml ps
```

Stop only this development project with:

```bash
docker compose -f deploy/compose.dev.yml down
```

`docker-compose.fusion.yml` is a compatibility-only shadow stack for legacy
automation. Its services are gated behind the `legacy-shadow` profile, use the
ignored `.runtime/legacy-shadow-workspace/` directory, and bind ports 8002,
8010, and 8011; do not run it beside the portable production stack.

For frontend HMR, run Vite on the host and point its proxy at the development
port. A separate `npm ci` uses about 168 MB but avoids writing caches into the
read-only migration baseline:

```bash
npm --prefix services/fusion_web ci
VITE_BIOMNI_API_TARGET=http://127.0.0.1:18002 npm --prefix services/fusion_web run dev
```
