import json
import os
import subprocess
import time
from pathlib import Path
from urllib.parse import unquote_plus

import boto3


s3 = boto3.client("s3")
product_bucket = os.environ["PRODUCT_IMAGES_BUCKET"]
staging_bucket = os.environ["STAGING_BUCKET"]
incoming_prefix = os.environ.get("INCOMING_PREFIX", "incoming/")
product_prefix = os.environ.get("PRODUCT_PREFIX", "products/")
quarantine_prefix = os.environ.get("QUARANTINE_PREFIX", "quarantine/")
max_file_size = int(os.environ.get("MAX_FILE_SIZE_BYTES", "10485760"))
clam_db_dir = Path(os.environ.get("CLAM_DB_DIR", "/tmp/clamav"))
allowed_content_types = {"image/jpeg", "image/png", "image/webp", "image/avif"}


def _set_status(key, status, reason=None):
    tags = [{"Key": "scan-status", "Value": status}]
    if reason:
        tags.append({"Key": "scan-reason", "Value": reason[:128]})
    s3.put_object_tagging(
        Bucket=staging_bucket,
        Key=key,
        Tagging={"TagSet": tags},
    )


def _ensure_signatures():
    clam_db_dir.mkdir(parents=True, exist_ok=True)
    signature_files = [clam_db_dir / "daily.cvd", clam_db_dir / "daily.cld"]
    existing = [path for path in signature_files if path.exists()]
    signatures_current = existing and (time.time() - max(path.stat().st_mtime for path in existing) < 86400)
    if signatures_current:
        return

    result = subprocess.run(
        ["freshclam", f"--datadir={clam_db_dir}", "--stdout"],
        check=False,
        capture_output=True,
        text=True,
        timeout=300,
    )
    if result.returncode != 0:
        print("ClamAV signature update failed:", (result.stderr or result.stdout)[-1500:])
        raise RuntimeError("Unable to update ClamAV signatures; refusing to mark the image clean")

    if not any(path.exists() for path in signature_files):
        raise RuntimeError("ClamAV signature database was not created")


def _scan(path):
    _ensure_signatures()
    result = subprocess.run(
        ["clamscan", "--no-summary", f"--database={clam_db_dir}", str(path)],
        check=False,
        capture_output=True,
        text=True,
        timeout=600,
    )
    if result.returncode == 0:
        return "clean", None
    if result.returncode == 1:
        return "infected", "clamav-detection"
    print("ClamAV scan failed:", (result.stderr or result.stdout)[-1500:])
    raise RuntimeError(f"ClamAV scan failed with exit code {result.returncode}")


def _copy_to_prefix(source_key, destination_prefix, status):
    filename = source_key[len(incoming_prefix):]
    destination_key = f"{destination_prefix}{filename}"
    destination_bucket = product_bucket if destination_prefix == product_prefix else staging_bucket
    s3.copy_object(
        Bucket=destination_bucket,
        Key=destination_key,
        CopySource={"Bucket": staging_bucket, "Key": source_key},
        MetadataDirective="COPY",
        TaggingDirective="REPLACE",
        Tagging=f"scan-status={status}",
    )
    return destination_key


def _process_object(key):
    if not key.startswith(incoming_prefix):
        print("Ignoring object outside incoming prefix")
        return

    filename = key[len(incoming_prefix):]
    if not filename or "/" in filename:
        _set_status(key, "rejected", "invalid-key")
        return

    _set_status(key, "scanning")
    head = s3.head_object(Bucket=staging_bucket, Key=key)
    content_type = head.get("ContentType", "")
    size = head.get("ContentLength", 0)
    if content_type not in allowed_content_types:
        _set_status(key, "rejected", "unsupported-content-type")
        return
    if size <= 0 or size > max_file_size:
        _set_status(key, "rejected", "file-size-limit")
        return

    local_path = Path("/tmp") / f"scan-{os.getpid()}-{filename}"
    try:
        s3.download_file(staging_bucket, key, str(local_path))
        status, reason = _scan(local_path)
        if status == "clean":
            _copy_to_prefix(key, product_prefix, "clean")
        else:
            _copy_to_prefix(key, quarantine_prefix, "infected")
        _set_status(key, status, reason)
        print(json.dumps({"key": key, "status": status}))
    except Exception:
        _set_status(key, "error", "scan-failed")
        raise
    finally:
        local_path.unlink(missing_ok=True)


def lambda_handler(event, context):
    records = []
    if "detail" in event:
        detail = event["detail"]
        records.append((detail["bucket"]["name"], unquote_plus(detail["object"]["key"])))
    else:
        # Also accept native S3 notification events for local/manual invocation.
        for record in event.get("Records", []):
            if record.get("eventSource") == "aws:s3":
                item = record["s3"]
                records.append((item["bucket"]["name"], unquote_plus(item["object"]["key"])))

    if not records:
        raise ValueError("Expected an S3 Object Created event")

    for event_bucket, key in records:
        if event_bucket != staging_bucket:
            raise ValueError("Event bucket does not match configured bucket")
        _process_object(key)

    return {"statusCode": 200, "body": "scan complete"}
