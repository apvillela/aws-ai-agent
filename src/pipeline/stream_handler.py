"""
DynamoDB Stream → BigQuery pipeline Lambda.

Reads NEW_IMAGE events from the DynamoDB stream and inserts rows into BigQuery.

Authentication is keyless: Workload Identity Federation lets this function exchange
its own AWS execution role for a short-lived GCP access token, so there is no service
account key to store or rotate anywhere.
"""

import os
from decimal import Decimal
from typing import Any

import google.auth
from google.cloud import bigquery
from google.cloud.bigquery import LoadJobConfig, WriteDisposition

# ── Config ─────────────────────────────────────────────────────────────────────

GCP_PROJECT_ID     = os.environ["GCP_PROJECT_ID"]
BIGQUERY_DATASET   = os.environ["BIGQUERY_DATASET"]
BIGQUERY_TABLE     = os.environ["BIGQUERY_TABLE"]
WIF_CONFIG         = os.environ.get("GCP_WIF_CONFIG", "wif-credentials.json")

TABLE_REF = f"{GCP_PROJECT_ID}.{BIGQUERY_DATASET}.{BIGQUERY_TABLE}"


def _get_gcp_credentials():
    """
    Build GCP credentials from the WIF config bundled with this function.

    google-auth signs an sts:GetCallerIdentity request with the AWS credentials Lambda
    injects into the environment (AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY /
    AWS_SESSION_TOKEN / AWS_REGION), and Google's STS trades that proof of identity
    for a service account token. Nothing secret is read from disk.
    """
    config_path = os.path.join(os.path.dirname(__file__), WIF_CONFIG)
    credentials, _ = google.auth.load_credentials_from_file(
        config_path,
        scopes=["https://www.googleapis.com/auth/cloud-platform"],
    )
    return credentials


# ── BigQuery client (module-level singleton) ────────────────────────────────────

_bq_client = None


def _get_bq_client() -> bigquery.Client:
    global _bq_client
    if _bq_client is None:
        credentials = _get_gcp_credentials()
        _bq_client = bigquery.Client(
            project=GCP_PROJECT_ID,
            credentials=credentials,
        )
    return _bq_client


# ── DynamoDB type unmarshalling ────────────────────────────────────────────────

def _unmarshal_value(value: dict) -> Any:
    """Convert a single DynamoDB typed value to a Python native type."""
    type_key = list(value.keys())[0]
    raw = value[type_key]

    if type_key == "S":
        return raw
    if type_key == "N":
        n = Decimal(raw)
        return int(n) if n == int(n) else float(n)
    if type_key == "BOOL":
        return raw
    if type_key == "NULL":
        return None
    if type_key == "L":
        return [_unmarshal_value(item) for item in raw]
    if type_key == "M":
        return {k: _unmarshal_value(v) for k, v in raw.items()}
    return raw


def _unmarshal_image(image: dict) -> dict:
    """Unmarshal a full DynamoDB NewImage dict to plain Python dict."""
    return {k: _unmarshal_value(v) for k, v in image.items()}


# ── Row builder ────────────────────────────────────────────────────────────────

def _build_bq_row(item: dict) -> dict:
    """Map a DynamoDB item to a BigQuery row matching the sentinel.leads schema."""
    score = item.get("score")
    rag   = item.get("rag_similarity")

    return {
        "lead_id":       item.get("lead_id"),
        "company_name":  item.get("company_name"),
        "sector":        item.get("sector"),
        "company_size":  int(item["company_size"]) if item.get("company_size") is not None else None,
        "budget_signal": item.get("budget_signal"),
        "score":         float(score) if score is not None else None,
        "tier":          item.get("tier"),
        "rag_similarity": float(rag) if rag is not None else None,
        "received_at":   item.get("received_at"),
        "processed_at":  item.get("processed_at"),
    }


# ── Handler ────────────────────────────────────────────────────────────────────

def handler(event: dict[str, Any], context: Any) -> None:
    """Process DynamoDB Stream records and insert NEW_IMAGE events into BigQuery."""
    rows_to_insert = []

    for record in event.get("Records", []):
        event_name = record.get("eventName")
        if event_name not in ("INSERT", "MODIFY"):
            # Skip REMOVE events and any other types
            continue

        new_image = record.get("dynamodb", {}).get("NewImage")
        if not new_image:
            continue

        item = _unmarshal_image(new_image)

        # Only process enriched records (skip intermediate states)
        if item.get("status") != "enriched":
            continue

        row = _build_bq_row(item)
        rows_to_insert.append(row)
        print(f"Queued row for BigQuery: lead_id={row['lead_id']}, tier={row['tier']}")

    if not rows_to_insert:
        print("No enriched INSERT/MODIFY events in this batch — nothing to do.")
        return

    # Use batch load instead of streaming insert — streaming is not available on
    # the BigQuery free tier. load_table_from_json uses the batch load API which
    # is always available and free, with latency of a few seconds.
    client = _get_bq_client()
    job_config = LoadJobConfig(
        write_disposition=WriteDisposition.WRITE_APPEND,
        source_format=bigquery.SourceFormat.NEWLINE_DELIMITED_JSON,
        autodetect=False,
        ignore_unknown_values=True,
    )
    load_job = client.load_table_from_json(rows_to_insert, TABLE_REF, job_config=job_config)
    load_job.result()  # Wait for job to complete (raises on error)

    print(f"Successfully loaded {len(rows_to_insert)} row(s) into {TABLE_REF}")
