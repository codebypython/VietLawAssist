// Older servers omit the breakdown. Never infer a count from reports, warnings or errors.
export function sourceOnlyCount({ requests, evidence_only: count }: {
  requests: number;
  evidence_only?: number;
}): number | undefined {
  return Number.isSafeInteger(requests) &&
    typeof count === "number" && Number.isSafeInteger(count) && count >= 0 && count <= requests
    ? count
    : undefined;
}
