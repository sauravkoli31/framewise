/**
 * Shared image-validation constants and helper. Mirrors the guard in
 * ReferenceUploadDialog.tsx so the validation isn't lost when that dialog
 * is removed in a future refactor (FE-5).
 */

export const ALLOWED_IMAGE_TYPES = ["image/jpeg", "image/png"];
export const MAX_IMAGE_BYTES = 15 * 1024 * 1024; // 15 MB

/**
 * Validate a single File for upload as a reference image.
 * Returns a user-facing error string, or null when the file is acceptable.
 */
export function validateImageFile(file: File): string | null {
  if (!ALLOWED_IMAGE_TYPES.includes(file.type)) {
    return "Unsupported image type. Please use a JPEG or PNG photo.";
  }
  if (file.size > MAX_IMAGE_BYTES) {
    return "File is too large. Maximum size is 15 MB.";
  }
  return null;
}
