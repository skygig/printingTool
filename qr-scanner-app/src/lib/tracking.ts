/** Decoders verify barcode checksums; carrier prefixes alone do not imply length. */
export function isValidBarcodeValue(value: string): boolean {
  const clean = value.trim();
  return clean.length >= 3 && clean.length <= 512 && !clean.includes('\0');
}
