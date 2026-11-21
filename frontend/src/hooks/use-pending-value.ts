"use client";

import { useCallback, useState } from "react";

/**
 * The optimistic value of one control while its write is in flight.
 *
 * Set synchronously in the event handler, so a native select or checkbox shows the new value in
 * the same render as the user's input (React would otherwise snap a controlled control back to
 * the old value until the cache update lands). `shown` is the pending value, else the server's.
 * Clear it when the request settles: on success the server's value has replaced it, on failure
 * the old value comes back (the rollback).
 */
export function usePendingValue<T>(serverValue: T) {
  const [pending, setPending] = useState<{ value: T } | null>(null);
  const begin = useCallback((value: T) => setPending({ value }), []);
  const settle = useCallback(() => setPending(null), []);
  return { shown: pending ? pending.value : serverValue, isPending: pending !== null, begin, settle };
}
