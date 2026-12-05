#!/usr/bin/env bash
# Deploy Sahayak to Cloud Run (LLD section 13). Secrets come from the git-ignored .env.deploy.
set -euo pipefail
cd "$(dirname "$0")"
PROJECT=${PROJECT:-sahayankjsm}; REGION=${REGION:-asia-south1}; SERVICE=sahayak  # override: PROJECT=my-project ./deploy.sh
SA=sahayak-run@$PROJECT.iam.gserviceaccount.com
set -a; . ./.env.deploy; set +a

URL=$(gcloud run services describe $SERVICE --region $REGION --project $PROJECT --format 'value(status.url)' 2>/dev/null || true)
ENV_FILE=$(mktemp); trap 'rm -f "$ENV_FILE"' EXIT; chmod 600 "$ENV_FILE"
{
  echo "STORE: firestore"
  echo "GOOGLE_CLOUD_PROJECT: $PROJECT"
  echo "GOOGLE_CLOUD_LOCATION: $REGION"
  echo "FOLLOWUP_DEMO_MINUTES: '1'"
  [ -n "$URL" ] && echo "BASE_URL: $URL"
  for k in GMAIL_USER GMAIL_APP_PASSWORD BANK_INBOX CUSTOMER_EMAIL CONSOLE_KEY JOB_TOKEN \
           VAPID_PUBLIC_KEY VAPID_PRIVATE_KEY VAPID_SUBJECT; do echo "$k: '${!k}'"; done
} > "$ENV_FILE"

gcloud run deploy $SERVICE --source . --region $REGION --project $PROJECT --quiet \
  --service-account $SA --allow-unauthenticated \
  --cpu 2 --memory 2Gi --min-instances 1 --max-instances 1 --concurrency 20 --timeout 120 \
  --env-vars-file "$ENV_FILE"

if [ -z "$URL" ]; then  # first deploy: tell the service its own URL
  URL=$(gcloud run services describe $SERVICE --region $REGION --project $PROJECT --format 'value(status.url)')
  gcloud run services update $SERVICE --region $REGION --project $PROJECT --quiet --update-env-vars BASE_URL=$URL
fi

JOB=sahayak-followup
ARGS=(--location $REGION --project $PROJECT --schedule '* * * * *' --uri "$URL/jobs/followup" \
      --http-method POST --message-body '{}' --quiet)
if gcloud scheduler jobs describe $JOB --location $REGION --project $PROJECT >/dev/null 2>&1; then
  gcloud scheduler jobs update http $JOB "${ARGS[@]}" \
    --update-headers "X-Job-Token=$JOB_TOKEN,Content-Type=application/json"
else
  gcloud scheduler jobs create http $JOB "${ARGS[@]}" \
    --headers "X-Job-Token=$JOB_TOKEN,Content-Type=application/json"
fi
echo "Deployed: $URL   (console: $URL/console.html)"
