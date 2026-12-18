# AI Security Research Agent

Fetches curated security feeds, uses an OpenAI-compatible model for relevance
triage and digest synthesis, and saves daily Markdown digests. The GitHub Actions
workflow runs ingestion/triage hourly and digest generation daily.

## GitHub Actions setup

The workflow uses GitHub Models defaults for inference and needs no LLM API key.
For Gmail delivery, add these repository Actions secrets:

- `SMTP_USER`: Gmail sender address
- `SMTP_PASSWORD`: a Gmail App Password (not the regular account password)
- `EMAIL_TO`: digest recipient address
- `SMTP_HOST` and `SMTP_PORT` are optional; defaults are `smtp.gmail.com` and `465`

Alternatively, configure Brevo HTTPS delivery by adding `BREVO_API_KEY` and
`BREVO_SENDER_EMAIL` secrets. The sender address must be verified with Brevo.
When the API key is present, the agent uses Brevo over HTTPS instead of SMTP.

In **Actions → AI Security Research Agent → Run workflow**, select a mode.
Choose `test-email` to send a clearly labeled sample digest without writing to
the database or digest directory.

## Run locally

Use Python 3.12, install dependencies with `pip install -r requirements.txt`,
then run `python -m src.main run-all`. Configure SMTP values in the environment
to enable email delivery; `.env.example` documents the supported variables.
