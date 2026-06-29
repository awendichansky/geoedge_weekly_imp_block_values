# GeoEdge Weekly Impressions Reports

Weekly GitHub Actions automation that authenticates to the GeoEdge RUM API and requests impressions reports for configured policy keys.

## Schedule

Runs every Monday at 09:00 Israel time.

GitHub Actions cron is UTC, so the workflow uses:

```yaml
0 6 * * 1
```

The workflow can also be run manually with `workflow_dispatch`.

## Required GitHub Secrets

- `GEOEDGE_API_USERNAME`
- `GEOEDGE_API_PASSWORD`
- `GEOEDGE_POLICY_KEYS`

`GEOEDGE_POLICY_KEYS` should be comma-separated:

```text
policy_key_1,policy_key_2,policy_key_3
```

## Optional Environment Variable

- `REPORT_RECIPIENT_EMAIL`

Defaults to `ariel.wendichansky@geoedge.com`.

## Local Run

```bash
python -m pip install -r requirements.txt
GEOEDGE_API_USERNAME="..." \
GEOEDGE_API_PASSWORD="..." \
GEOEDGE_POLICY_KEYS="policy_key_1,policy_key_2" \
python geoedge_weekly_impressions.py
```
