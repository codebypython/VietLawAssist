type StoragePolicy = {
  storage_backend?: string;
  idle_expiry_days?: number | null;
};

// Dict deployments before the storage indicator can still expire early.
// A positive inactivity limit always takes precedence over a storage label.
export function idleExpiryDays(profile?: StoragePolicy): number | null {
  const days = profile?.idle_expiry_days;
  if (profile?.storage_backend === "volume" && days == null) return null;
  return typeof days === "number" && Number.isSafeInteger(days) && days > 0 ? days : 7;
}

export function readerStorageNotice(profile?: StoragePolicy): string {
  const days = idleExpiryDays(profile);
  const notice = "Ghi chú riêng theo tài khoản.";
  return days === null ? notice : notice + " Dữ liệu có thể mất sau " + days + " ngày không hoạt động.";
}
