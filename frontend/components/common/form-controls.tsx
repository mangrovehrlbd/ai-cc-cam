"use client";

import { useId } from "react";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { humanize } from "@/lib/format";
import { cn } from "@/lib/utils";

/** Label + control + error/hint. Pass a render function to receive the generated id. */
export function Field({
  label,
  error,
  hint,
  required,
  className,
  children,
}: {
  label: string;
  error?: string;
  hint?: string;
  required?: boolean;
  className?: string;
  children: (id: string, describedBy?: string) => React.ReactNode;
}) {
  const id = useId();
  const msgId = `${id}-msg`;
  return (
    <div className={cn("grid gap-1.5", className)}>
      <Label htmlFor={id} className="text-xs font-medium">
        {label}
        {required && <span className="text-brand"> *</span>}
      </Label>
      {children(id, error || hint ? msgId : undefined)}
      {error ? (
        <p id={msgId} className="text-xs text-brand">
          {error}
        </p>
      ) : hint ? (
        <p id={msgId} className="text-xs text-muted-foreground">
          {hint}
        </p>
      ) : null}
    </div>
  );
}

export type Option = { value: string; label: string };

export const enumOptions = (values: readonly string[]): Option[] => values.map((v) => ({ value: v, label: humanize(v) }));

const ALL = "__all__";
const NONE = "__none__";

/**
 * Select with optional "All" (filters) or "None" (nullable form field) entry.
 * Radix Select cannot hold an empty value, so sentinels are mapped to "".
 */
export function SimpleSelect({
  value,
  onChange,
  options,
  placeholder = "Select",
  allLabel,
  noneLabel,
  id,
  className,
  disabled,
  ariaLabel,
}: {
  value: string;
  onChange: (v: string) => void;
  options: Option[];
  placeholder?: string;
  allLabel?: string;
  noneLabel?: string;
  id?: string;
  className?: string;
  disabled?: boolean;
  ariaLabel?: string;
}) {
  const sentinel = allLabel ? ALL : noneLabel ? NONE : undefined;
  return (
    <Select
      // always controlled: "" shows the placeholder
      value={value === "" && sentinel ? sentinel : value}
      onValueChange={(v) => onChange(v === ALL || v === NONE ? "" : v)}
      disabled={disabled}
    >
      <SelectTrigger id={id} className={cn("w-full min-w-36", className)} aria-label={ariaLabel}>
        <SelectValue placeholder={placeholder} />
      </SelectTrigger>
      <SelectContent>
        {allLabel && <SelectItem value={ALL}>{allLabel}</SelectItem>}
        {noneLabel && <SelectItem value={NONE}>{noneLabel}</SelectItem>}
        {options.map((o) => (
          <SelectItem key={o.value} value={o.value}>
            {o.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

/** Horizontal filter bar that wraps on small screens. */
export function FilterBar({ children, className }: { children: React.ReactNode; className?: string }) {
  return <div className={cn("flex flex-wrap items-end gap-2 border-b px-4 py-3", className)}>{children}</div>;
}

export function FilterItem({ label, children, className }: { label: string; children: React.ReactNode; className?: string }) {
  return (
    <label className={cn("grid gap-1 text-xs text-muted-foreground", className)}>
      <span>{label}</span>
      {children}
    </label>
  );
}
