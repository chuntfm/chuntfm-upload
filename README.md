# chuntfm-upload

Upload form for ChuntFM shows. Hosts send a show with a personal link, the station's servers publish it on Mixcloud.

## Parts

| Part | Folder | Runs on | Updated by |
|---|---|---|---|
| Upload page and admin page | `page/` | GitHub Pages | every push to `main` (workflow `.github/workflows/pages.yml`) |
| API | `api/` | web host | by hand, see below |
| Cron job | `cron/` | second server | by hand, see below |

The page is static: plain HTML, CSS and JavaScript modules, no build step, no resources from other servers. `page/config.js` holds the settings for local use with sample answers. The published page gets `deploy/config.js` instead.

The API (FastAPI) checks the personal link, takes the files and passes them to the second server over SFTP. It never talks to Mixcloud.

The cron job (Python 3.10, standard library only) renders the audio with ffmpeg, publishes on Mixcloud, and carries out corrections and approved deletions. The Mixcloud token exists only on the second server.

No secrets are in this repository or in GitHub. Keys, the admin login, the Mixcloud token and all server settings live in files on the servers.

## Settings

- API: copy `api/settings.example.env` to a place outside the checkout and fill it in. The environment variable `UPLOAD_API_SETTINGS` holds its path.
- Cron job: copy `cron/config.example.env` likewise. The environment variable `CHUNT_CRON_SETTINGS` holds its path.

## Update the API

On the web host, in the checkout:

1. Bring the folder `api/` up to date.
2. `pip install --require-hashes -r api/requirements.txt` in the environment of the service.
3. Restart the service.

## Update the cron job

Copy `cron/process.py`, `cron/set_password.py` and `cron/publisher/` to the second server and install them as root, so that the user of the cron job can read but not change them. Compare a checksum of the copied files with the one of this repository before installing.

## Hosts and their links

On the admin page: add a host, show or mail the link, renew it, revoke it.

On the web host, next to the API: `python keys.py list`, `python keys.py add "Name"`.

## Replace the admin link or password

A new link always needs the password set again, on both servers. In this order:

1. Web host: `python keys.py admin-link` prints the new admin link once. The old link and password stop working.
2. Web host: `python keys.py admin-password` asks for the link and twice for the new password (at least 16 characters).
3. Second server, as the user of the cron job: `python3 set_password.py` asks for the same link and password. Without this step no approval is accepted.

To change only the password, run steps 2 and 3.

## Tests

- Page: `cd tests && npm ci && npm test` (Node 20 or newer, Chrome)
- API: `cd api && uv run pytest -q`
- Cron job: `cd cron && uv run --python 3.10 pytest -q` (needs ffmpeg)

A manual accessibility checklist is in `docs/`.
