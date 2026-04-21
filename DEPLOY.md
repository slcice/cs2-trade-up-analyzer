# Deploying to Render.com

Render's free tier is fine for a demo — the service sleeps after 15 minutes of
inactivity and cold-starts in ~30s, which is totally acceptable for a pitch.

## One-time prep

1. Push this folder to a GitHub repo (public or private — Render works with
   both).

   ```bash
   cd "cs2 trade up analyzer"
   git init
   git add .
   git commit -m "Initial commit"
   gh repo create cs2-trade-up-analyzer --public --source=. --push
   # or: create the repo in the GitHub UI, then
   #   git remote add origin git@github.com:<you>/cs2-trade-up-analyzer.git
   #   git branch -M main && git push -u origin main
   ```

2. Make sure `.env` is NOT committed. It should already be ignored by
   `.gitignore`; double-check with `git status` before pushing.

## Deploy

1. Go to <https://dashboard.render.com/> and sign in with GitHub.
2. Click **New → Blueprint**.
3. Point it at your repo. Render will detect `render.yaml` and show the plan:
   one web service named `cs2-trade-up-analyzer` on the free plan.
4. Click **Apply**. The first build takes ~3 minutes (pip install + collect).

### Required secret

Render will prompt for one secret it can't auto-generate:

- `CSFLOAT_API_KEY` — your CSFloat API key (go to
  <https://csfloat.com/profile> → API → generate).

`FLASK_SECRET_KEY` is generated automatically by Render (see `render.yaml`).

### Verify

Once the build goes green:

- Visit `https://<your-service>.onrender.com/healthz` → should return
  `{"ok": true}`.
- Visit `https://<your-service>.onrender.com/` → click **Sign in through
  Steam** → you should be redirected to Steam's OpenID page and back.

## How Steam OpenID auto-configures

The `/login` route derives its return URL from the current request
(`url_for(..., _external=True)`) and `ProxyFix` trusts Render's
`X-Forwarded-Proto` header, so the return URL ends up as `https://...` even
though the app itself is listening on plain HTTP inside Render's sandbox.

If you later attach a custom domain, no code change is needed — the request
host is read at login time. If you ever want to pin it explicitly, set
`APP_BASE_URL=https://your.domain` in the Render dashboard.

## Rolling updates

```bash
git push origin main
```

Render auto-deploys on push. Build logs are at
`https://dashboard.render.com/web/<service-id>/logs`.

## Known free-tier limits

- 512 MB RAM, 0.1 CPU — plenty for this app.
- 15-minute idle sleep. First request after idle: ~30s cold start. If you want
  zero cold starts, upgrade to the $7/mo Starter plan.
- 750 free hours/month across all free services in the account.
