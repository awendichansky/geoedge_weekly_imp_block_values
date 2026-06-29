# GeoEdge Weekly Impressions Reports

Weekly GitHub Actions automation that authenticates to the GeoEdge RUM API and requests impressions reports for configured policy keys.

## Schedule

Runs every Monday at 09:00 Israel time.

GitHub Actions cron is UTC, so the workflow uses:

```yaml
0 6 * * 1
```

The workflow can also be run manually with `workflow_dispatch`.

## Required GitHub Secret

- `GEOEDGE_ACCOUNTS`

`GEOEDGE_ACCOUNTS` should be a JSON array. Each account needs `name`, `username`, `password`, and a non-empty `policy_keys` list.

```json
[
  {
    "name": "life360",
    "username": "username_1",
    "password": "password_1",
    "policy_keys": ["policy_key_1", "policy_key_2"]
  },
  {
    "name": "publisher_2",
    "username": "username_2",
    "password": "password_2",
    "policy_keys": ["policy_key_3"]
  }
]
```

The previous single-account secrets are deprecated and no longer read:

- `GEOEDGE_API_USERNAME`
- `GEOEDGE_API_PASSWORD`
- `GEOEDGE_POLICY_KEYS`

## Optional Environment Variable

- `REPORT_RECIPIENT_EMAIL`

Defaults to `ariel.wendichansky@geoedge.com`.

## Local Run

```bash
python -m pip install -r requirements.txt
GEOEDGE_ACCOUNTS='[
  {
    "name": "life360",
    "username": "username_1",
    "password": "password_1",
    "policy_keys": ["policy_key_1", "policy_key_2"]
  }
]' \
python geoedge_weekly_impressions.py
```
