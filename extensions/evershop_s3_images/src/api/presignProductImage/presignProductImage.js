import { randomUUID } from 'node:crypto';
import { GetObjectCommand, GetObjectTaggingCommand, PutObjectCommand, S3Client } from '@aws-sdk/client-s3';
import { getSignedUrl } from '@aws-sdk/s3-request-presigner';

const allowedImageTypes = new Map([
  ['image/jpeg', 'jpg'],
  ['image/png', 'png'],
  ['image/webp', 'webp'],
  ['image/avif', 'avif']
]);

const s3 = new S3Client({
  region: process.env.AWS_REGION || process.env.AWS_DEFAULT_REGION || 'ap-south-2'
});

function getBucketName() {
  const bucket = process.env.S3_PRODUCT_IMAGES_BUCKET;
  if (!bucket) {
    throw new Error('S3_PRODUCT_IMAGES_BUCKET is not configured');
  }
  return bucket;
}

function getStagingBucketName() {
  const bucket = process.env.S3_PRODUCT_IMAGES_STAGING_BUCKET;
  if (!bucket) {
    throw new Error('S3_PRODUCT_IMAGES_STAGING_BUCKET is not configured');
  }
  return bucket;
}

export default async (request, response) => {
  try {
    const bucket = getBucketName();
    const { action } = request.body || {};

    if (action === 'upload') {
      const { contentType } = request.body;
      const extension = allowedImageTypes.get(contentType);
      if (!extension) {
        response.status(400).json({ error: 'Unsupported image type' });
        return;
      }

      const filename = `${randomUUID()}.${extension}`;
      const uploadKey = `incoming/${filename}`;
      const objectKey = `products/${filename}`;
      const command = new PutObjectCommand({ Bucket: getStagingBucketName(), Key: uploadKey, ContentType: contentType });
      const uploadUrl = await getSignedUrl(s3, command, { expiresIn: 300 });
      response.json({ data: { uploadUrl, uploadKey, objectKey, method: 'PUT', contentType, expiresIn: 300 } });
      return;
    }

    if (action === 'scanStatus') {
      const { uploadKey } = request.body;
      if (typeof uploadKey !== 'string' || !/^incoming\/[A-Za-z0-9._-]+$/.test(uploadKey) || uploadKey.includes('..')) {
        response.status(400).json({ error: 'Invalid staged image key' });
        return;
      }

      const tagging = await s3.send(new GetObjectTaggingCommand({ Bucket: getStagingBucketName(), Key: uploadKey }));
      const scanStatus = tagging.TagSet?.find((tag) => tag.Key === 'scan-status')?.Value || 'pending';
      response.json({ data: { uploadKey, status: scanStatus } });
      return;
    }

    if (action === 'download') {
      const { objectKey } = request.body;
      if (typeof objectKey !== 'string' || !/^products\/[A-Za-z0-9._-]+$/.test(objectKey) || objectKey.includes('..')) {
        response.status(400).json({ error: 'Invalid product image key' });
        return;
      }

      const command = new GetObjectCommand({ Bucket: bucket, Key: objectKey });
      const downloadUrl = await getSignedUrl(s3, command, { expiresIn: 300 });
      response.json({ data: { downloadUrl, objectKey, expiresIn: 300 } });
      return;
    }

    response.status(400).json({ error: 'Action must be upload, scanStatus, or download' });
  } catch (error) {
    console.error('Unable to create product image URL:', error?.name || 'UnknownError');
    response.status(500).json({ error: 'Unable to create product image URL' });
  }
};
