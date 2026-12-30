# VroidStudio Signal Engine

A FastAPI team dashboard and account-isolated worker system for discovering BlueSky users who engage with keyword-matched posts. Team members log in, connect multiple BlueSky accounts, and run independent read-only discovery workers with separate settings, targets, logs, credentials, and per-account daily follow limits.

## Quick start

1. Create an environment and install dependencies:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

   PowerShell may block `Activate.ps1` on machines with restrictive execution policies. Activation is optional; run project commands through the environment directly:

   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn main:app --reload
   ```

   For a temporary activation in the current PowerShell process only, use:

   ```powershell
   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
   .\.venv\Scripts\Activate.ps1
   ```

2. Copy `.env.example` to `.env` and configure the server locally. In PowerShell:

   ```powershell
   Copy-Item .env.example .env
   notepad .env
   ```

   The multi-account dashboard stores connected account App Passwords encrypted in the database. Generate an encryption key once and keep it secret:

   ```powershell
   .\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```

   Put the result in `APP_ENCRYPTION_KEY`. Keep `DRY_RUN=true` for every newly connected account until its discovery behavior is verified. The legacy `BSKY_HANDLE` and `BSKY_APP_PASSWORD` settings are no longer used for new accounts.

   Never commit `.env`. For Railway, add the same values through the service's **Variables** settings and redeploy. In particular, `APP_ENCRYPTION_KEY` must be a persistent secret; changing or losing it makes encrypted account App Passwords unreadable.

3. Start the dashboard:

   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn main:app --reload
   ```

   If port `8000` is already in use, either open the existing server at http://127.0.0.1:8000 or start another instance on a different port:

   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn main:app --reload --port 8001
   ```

4. Open http://127.0.0.1:8000.

## Operating notes

- Each team member creates a login during first-run setup, then connects accounts from the dashboard.
- Team roles are `admin`, `member`, and `viewer`. Admins manage members and create one-time invite tokens, members can connect and control workers, and viewers have read-only access.
- Configure `MASTER_ADMIN_USERNAME` and `MASTER_ADMIN_PASSWORD` in Railway to bootstrap one protected master administrator. The master administrator can create, delete, disable, and reset team login users; the master account cannot be deleted, disabled, or demoted.
- The master administrator password is hashed like every other dashboard password and is never displayed. To change it, update `MASTER_ADMIN_PASSWORD` in Railway and use a deployment-safe password rotation procedure; do not commit it to GitHub.
- Local SQLite users are not pushed by Git. Production PostgreSQL has its own user records; set the master-admin variables in Railway, deploy, and create or reset team users from the Team management panel.
- Admins can create team users directly from the Team management panel by assigning a username, temporary password, and role. The new user can log in immediately.
- Use the **Join with invite** form on the login page to redeem an invite token. Tokens expire after 48 hours and can only be used once.
- The team must always retain at least one active administrator; administrators cannot disable themselves or remove their own admin role.
- Each connected account has its own worker, settings, target records, logs, and daily follow limit.
- Use the **Bulk import** form in Connected accounts to upload an `.xlsx` workbook with `handle` and `app_password` columns. Valid rows are encrypted and imported, duplicate handles are skipped, invalid rows are reported, and imported workers remain stopped until started manually.
- The worker automatically detects strong professional commission signals in profile bios and recent posts. Commission artists and art services are skipped by default, while gamers, streamers, VTubers, anime fans, furry community members, and profiles that only occasionally share art remain eligible.
- Artist filtering is configurable through `ARTIST_FILTER_ENABLED`, `EXCLUDE_COMMISSION_ARTISTS`, `ARTIST_KEYWORDS`, and `AUDIENCE_KEYWORDS`. The filter is automatic; it does not add a manual approval step.
- Discovery is read-only: matching profiles are saved for review and workers never follow them. Use the **Follow** button to follow a discovered profile individually; the configured per-account daily follow limit applies. Use **Discover from one post** to paste a Bluesky post URL; if tag discovery is running, it pauses temporarily, processes likers with the same audience and artist filtering, then resumes. Post URLs and tag discovery are never processed concurrently.
- Followbacks are separate, explicit user actions from the followback list and share the same per-account daily follow limit.
- The **Unified inbox** synchronizes Bluesky Chat conversations for every connected account through the official `chat.bsky` XRPC APIs. Use the account selector to isolate one Bluesky identity, open a conversation to load messages, mark it read, or send a manual message from that exact account. Local AI replies are optional, off by default, and can only respond to new inbound messages in existing accepted chats; they never start chats or send bulk messages. An administrator must enable replies separately for each account.
- Inbox data is stored with both the connected account ID and Bluesky conversation/message IDs, preventing cross-account mixing and duplicate messages. Chat credentials remain encrypted and are never sent to the browser.
- Automatic inbox replies use only a loopback Ollama service and the configured local model (`llama3.2:3b` by default); no paid or remote AI API is supported. The chat assistant represents Julie Evan using the personality and conversation guidance in `templates/Rules.md`, `templates/Rules2.md`, `rules3.md`, `Rules4.md`, and `rule5.md`. Julie's voice is laid-back, witty, warm, and conversational, while remaining honest about being AI if asked. It keeps discovery questions gradual, respects refusals, supports friendly non-sales conversation, and discusses relationship topics respectfully without claiming to be human or inventing personal experience. Mature conversation remains non-explicit and is avoided when adult status is unclear. Set `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `OLLAMA_TIMEOUT_SECONDS`, and `PORTFOLIO_PUBLIC_URL` in `.env` to configure the local runtime and portfolio link. The model must be running before enabling the per-account inbox switch.
- If an account fails during worker startup or credential handling, it is marked `error` with the failure message. Remove it from the connected-account list to delete its encrypted credential, settings, targets, and in-memory logs.
- A restriction or rate-limit response pauses the affected worker and requires review before resuming.
- `APP_ENCRYPTION_KEY` is required to connect accounts and must remain stable; losing it makes encrypted App Passwords unreadable.
- SQLite is supported for local development. Use PostgreSQL for a central multi-user deployment.
- On Railway, set `DATABASE_URL` to the Railway PostgreSQL reference and set `REQUIRE_PERSISTENT_DATABASE=true`. The application will refuse to start with disposable SQLite when this guard is enabled.
- Enable Railway PostgreSQL backups and verify recovery periodically. Account records, encrypted credentials, settings, targets, follow timestamps, and worker status are stored in the database; `APP_ENCRYPTION_KEY` must be backed up separately as a deployment secret.
- Logs are written to `logs/bsky-bot.log` and the console.
- BlueSky API behavior and rate limits can change. Review the current BlueSky terms and API guidance before enabling live follows.

## Layout

- `config.py` - validated server environment configuration.
- `database.py` - SQLAlchemy schema for users, sessions, accounts, settings, and targets.
- `auth.py` - password hashing, sessions, and App Password encryption.
- `bsky_client.py` - authenticated ATProtocol integration.
- `worker.py` - account-isolated search, filtering, and rate-limited action loop.
- `worker_manager.py` - lifecycle management for independent account workers.
- `main.py` - authenticated FastAPI app and account-scoped API.
- `templates/team.html` - multi-account team dashboard.
