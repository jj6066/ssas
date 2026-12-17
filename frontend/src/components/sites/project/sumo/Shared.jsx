import React from 'react';
export const control = 'rounded-md border border-border bg-background px-3 py-1.5 text-sm disabled:opacity-40';
export const panel = 'rounded-xl border border-border bg-card p-4';
export function Issues({ items = [] }) {
  return items.length > 0 && <ul className="space-y-1 text-sm text-amber-700">{items.map((x, i) => <li key={`${x.code}-${i}`}>{x.message || x.code}{x.count != null && `（${x.count}）`}{x.vehicle_ids?.length > 0 && ` · ${x.vehicle_ids.join(', ')}`}</li>)}</ul>;
}
export function Notice({ children }) { return <p role="status" className="rounded-lg bg-muted p-3 text-sm text-muted-foreground">{children}</p>; }
