// Dict deployments before the storage indicator can still expire early.
// A positive inactivity limit always takes precedence over a storage label.
export function idleExpiryDays(profile?: {
  storage_backend?: string;
  idle_expiry_days?: number | null;
}): number | null {
  const days = profile?.idle_expiry_days;
  if (profile?.storage_backend === "volume" && days == null) return null;
  return typeof days === "number" && Number.isSafeInteger(days) && days > 0 ? days : 7;
}
