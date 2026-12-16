# Lost on Campus frontend

Static HTML, CSS and JavaScript for both roles: campus users and security officers. There is no build step and no package manager. The browser loads ES modules directly from `js/`, and every screen calls the FastAPI backend described in the [API guide](../docs/api.md). Auth0 hosts sign-in. The app reads the signed-in person's role from `GET /me`.

```
frontend/
  index.html          single page, hash routes such as #/reports
  css/app.css         palette, layout and components
  js/config.js        public deployment settings (API origin, Auth0 SPA settings)
  js/app.js           shell, navigation and router
  js/api.js           one function per API operation
  js/auth.js          Auth0 SPA SDK wrapper; tokens stay in memory
  js/ui.js            text-safe element builder and shared widgets
  js/views/           one module per screen
  vendor/             Auth0 SPA SDK (added once, see below)
```

## Run locally

You need two terminal windows, both opened in the repository root. The frontend runs at `http://127.0.0.1:5173` and the API at `http://127.0.0.1:8000`. The API allows the frontend's origin through `CORS_ORIGINS`.

The steps are the same on Windows and macOS. Only the commands differ, and each command block below is marked with its system.

### One-time setup

1. Create the Python 3.14 environment and install the pinned packages.

   Windows (PowerShell):

   ```powershell
   py -3.14 -m venv .venv
   ```

   ```powershell
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

   macOS (Terminal), with Python 3.14 from python.org:

   ```sh
   python3.14 -m venv .venv
   .venv/bin/python -m pip install -r requirements.txt
   ```

2. Set up the database as described in the [API guide](../docs/api.md). Create `.env` from `.env.example`, then add this line:

   ```
   CORS_ORIGINS=http://127.0.0.1:5173
   ```

3. In the Auth0 dashboard create a **Single Page Application** and set:
   - Allowed Callback URLs: `http://127.0.0.1:5173/`
   - Allowed Logout URLs: `http://127.0.0.1:5173/`
   - Allowed Web Origins: `http://127.0.0.1:5173`

   The application must be allowed to request tokens for the API whose identifier is `AUTH0_AUDIENCE`.
4. Fill in [`js/config.js`](js/config.js). These values are public and ship to every browser, so never put a secret there.

   ```js
   apiBase: "http://127.0.0.1:8000",
   auth0: {
     domain: "your-tenant.eu.auth0.com",   // AUTH0_ISSUER without https:// and the trailing slash
     clientId: "<the SPA's client ID>",
     audience: "<same value as AUTH0_AUDIENCE>",
   },
   ```

5. Add the Auth0 SPA SDK 2.31.0 (MIT licence) to `vendor/`. It comes from the official npm package. Skip this step if `frontend/vendor/auth0-spa-js.production.js` is already in the repository.

   Windows (PowerShell):

   ```powershell
   Invoke-WebRequest https://registry.npmjs.org/@auth0/auth0-spa-js/-/auth0-spa-js-2.31.0.tgz -OutFile "$env:TEMP\auth0-spa-js-2.31.0.tgz"
   ```

   ```powershell
   New-Item -ItemType Directory -Force "$env:TEMP\auth0-spa-js-2.31.0", frontend\vendor | Out-Null
   ```

   ```powershell
   tar -xzf "$env:TEMP\auth0-spa-js-2.31.0.tgz" -C "$env:TEMP\auth0-spa-js-2.31.0"
   ```

   ```powershell
   Copy-Item "$env:TEMP\auth0-spa-js-2.31.0\package\dist\auth0-spa-js.production.js" frontend\vendor\
   ```

   macOS (Terminal):

   ```sh
   mkdir -p frontend/vendor /tmp/auth0-spa-js-2.31.0
   curl -fsSL https://registry.npmjs.org/@auth0/auth0-spa-js/-/auth0-spa-js-2.31.0.tgz | tar -xz -C /tmp/auth0-spa-js-2.31.0
   cp /tmp/auth0-spa-js-2.31.0/package/dist/auth0-spa-js.production.js frontend/vendor/
   ```

   Commit `frontend/vendor/auth0-spa-js.production.js` so the hosted site serves the same file.

### Every time

**Window 1: API.** These commands load only the API's own variables from `.env`. They skip the database administrator and worker passwords.

Windows (PowerShell). The loader uses case-sensitive matching (`-cmatch`) so that Turkish and other locales read the variable names correctly.

```powershell
$names = 'DB_HOST','DB_PORT','POSTGRES_DB','APP_DB_PASSWORD','CONTEXT_KEY','AUTH0_ISSUER','AUTH0_AUDIENCE','CORS_ORIGINS','BLOB_READ_WRITE_TOKEN','OPENAI_API_KEY','EXTRACTOR_MODEL'
Get-Content .env | ForEach-Object { if ($_ -cmatch '^\s*([A-Z0-9_]+)\s*=\s*(.*?)\s*$' -and $names -ccontains $Matches[1] -and $Matches[2]) { Set-Item "env:$($Matches[1])" $Matches[2] } }
```

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

macOS (Terminal). The parentheses keep the variables inside this one command, so they don't stay in your shell afterwards.

```sh
(
  . ./.env
  export DB_HOST DB_PORT POSTGRES_DB APP_DB_PASSWORD CONTEXT_KEY AUTH0_ISSUER AUTH0_AUDIENCE CORS_ORIGINS
  export BLOB_READ_WRITE_TOKEN OPENAI_API_KEY EXTRACTOR_MODEL
  unset POSTGRES_PASSWORD WORKER_DB_PASSWORD
  .venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
)
```

If `.env` was last saved on Windows, convert its line endings first with `sed -i '' 's/\r$//' .env`. Otherwise every value would end in a hidden carriage return.

**Window 2: frontend.**

Windows (PowerShell):

```powershell
py -3.14 -m http.server 5173 --bind 127.0.0.1 --directory frontend
```

macOS (Terminal):

```sh
.venv/bin/python -m http.server 5173 --bind 127.0.0.1 --directory frontend
```

Open <http://127.0.0.1:5173/> and sign in. Use `127.0.0.1` in the address bar, not `localhost`. The browser treats them as different origins, and both CORS and Auth0 are set up for `127.0.0.1`.

To stop either server, press `Ctrl+C` in its window.

## Deploying

Upload the `frontend` folder as a static site, for example to Vercel with `frontend` as the root directory. Set `apiBase` in `js/config.js` to the API's HTTPS origin, and set the API's `CORS_ORIGINS` to the site's exact origin, such as `https://lost-on-campus.vercel.app`. Add the same origin to the Auth0 application's callback, logout and web-origin lists. If the site and the API share one origin, set `apiBase` to `""` and leave `CORS_ORIGINS` empty.

## Browser regression tests

Run from the repository root on macOS or Linux with the [native PostgreSQL test prerequisites](../docs/api.md#verification). The suite starts a disposable database and local API, signs synthetic identities, and substitutes the Auth0 browser SDK. It runs without a tenant, provider keys or Blob storage.

```sh
.venv/bin/python -m pip install playwright==1.62.0
.venv/bin/python -m playwright install chromium
PATH="$HOME/.local/share/lost-on-campus/pg/bin:$PATH" .venv/bin/python tests/run_integration.py --browser
```

## Search, drafts and deletion

- **Your reports** and **Found items** search 300 ms after typing stops. Press Enter or select the search button for immediate results.
- **Continue to review** creates the first draft. On the review screen, edits save after 800 ms of inactivity. Wait for **Draft saved** before leaving, or select **Save changes**. Leaving cancels pending timers.
- Description edits request suggestions after 1,500 ms of inactivity and a successful save. The server still requires permitted evidence and a configured extractor. Suggestions remain subject to human review. Approving a report always requires an explicit action.
- Under **Your reports**, open a pending lost report or draft, select **Delete report**, then confirm. This removes it from tracking and matching. Found and returned reports stay on file.

## Notes for contributors

- Render user-entered text with `h()` from `js/ui.js` or `textContent`, never `innerHTML`. Descriptions, locations and finder information are plain text.
- The review screen follows the review contract in [`docs/component_contracts.md`](../docs/component_contracts.md). It sends the complete editable revision, including nulls. When `requires_save` is true it saves before approving, and it approves the exact saved `edit_version`.
- A new draft reuses its `Idempotency-Key` only when the submitted data is identical.
- Error responses show only the API's `detail` text or its field `issues`. The frontend never shows request bodies or provider messages.
- Save sensitivity settings separately. Unsaved sensitivity settings pause autosave. Saving the classification resumes pending item edits. Editing previously cleared text can require fresh clearance.
- Show match decisions only when both approved revisions match the ranking. Enter a public pickup location for each confirmation. Custody locations stay internal.
- There is no endpoint to block a return. If ownership can't be verified, the officer records nothing and the item stays held by security.
