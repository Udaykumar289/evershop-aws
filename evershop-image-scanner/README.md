# Evershop private image scanner

This SAM project stages product image uploads in a separate private S3 bucket. ClamAV scans each staged image. Only a clean image is copied into the existing product-image bucket used by CloudFront. Infected images are copied into a private quarantine prefix in the staging bucket.

## Flow

1. The Evershop API creates a presigned PUT URL for `incoming/<uuid>.<ext>` in the staging bucket.
2. S3 sends an Object Created event through EventBridge to the scanner Lambda.
3. The Lambda updates ClamAV signatures when its cached database is older than 24 hours, then scans the object. If signature updates or scanning fail, the scanner does not mark the image clean; EventBridge retries and eventually records failed events in an encrypted SQS dead-letter queue.
4. Clean images are copied into `products/` in the existing CloudFront origin bucket. Infected images go to `quarantine/` in the private staging bucket.
5. The Evershop API reports the scan tag through the `scanStatus` action. The app should use the product `objectKey` only after that status is `clean`.
6. Lifecycle rules expire staged upload copies after 3 days and quarantine copies after 30 days.

The staging bucket is separate from the CloudFront origin so unscanned uploads cannot be fetched through the public CloudFront hostname. The bucket blocks public access, enforces TLS, and permits browser PUT requests with a presigned URL.

## Current local state

The template and scanner code are prepared, but nothing has been deployed. The scanner needs an outbound internet connection to fetch current ClamAV signatures. It is deliberately not placed in a VPC. Do not deploy until the account plan and expected Lambda, ECR, S3, EventBridge, SQS, and CloudWatch charges are understood.

## Before deployment

1. Build the SAM image locally with Docker running:

   ```powershell
   cd C:\Users\Admin\evershop_project\evershop-image-scanner
   sam build --use-container
   ```

2. Review the SAM changeset before confirming any deployment. SAM deployment creates AWS resources and may incur charges.
3. After deployment, copy the `IncomingImagesBucketName` output into a new ECS task definition revision as `S3_PRODUCT_IMAGES_STAGING_BUCKET`, then deploy that task revision.
4. Update the **ECS application task role** with only these staging-bucket permissions:
   - `s3:PutObject` on `arn:aws:s3:::<staging-bucket>/incoming/*`
   - `s3:GetObjectTagging` on `arn:aws:s3:::<staging-bucket>/incoming/*`
   - Keep existing `s3:GetObject` access to `arn:aws:s3:::<product-images-bucket>/products/*` for signed downloads.

The SAM function role has scoped permissions for staged inputs, clean product images, quarantine copies, and its own log group. It does not grant broad S3 or IAM access.

## API use

Upload requests now return `uploadUrl`, `uploadKey`, and the final clean-image `objectKey`. PUT the bytes to `uploadUrl`, then poll the API with:

```json
{"action":"scanStatus","uploadKey":"incoming/<uuid>.<ext>"}
```

Wait until status is `clean` before saving the returned `objectKey` on a product. `infected`, `rejected`, or `error` must not be used as product images. `pending` and `scanning` mean keep waiting.

## Limits

- Maximum accepted file size: 10 MiB.
- Accepted content types: JPEG, PNG, WebP, and AVIF.
- ClamAV detects known signatures; it does not prove an image is safe from every vulnerability or malformed-file attack. Keep size/type validation and private storage in place.
- Staged uploads are retained for 3 days to allow status checks and debugging; quarantine is retained for 30 days. Adjust lifecycle periods only after confirming the related privacy and storage needs.
