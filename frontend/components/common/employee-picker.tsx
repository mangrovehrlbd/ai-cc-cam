"use client";

import { useDeferredValue, useLayoutEffect, useState } from "react";
import { Check, ChevronsUpDown, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useEmployee, useEmployeeSearch } from "@/lib/api/queries";
import { cn } from "@/lib/utils";

/** Searchable employee selector (server-side search, so it scales with the workforce). */
export function EmployeePicker({
  value,
  onChange,
  placeholder = "All employees",
  id,
  className,
}: {
  value: string;
  onChange: (id: string) => void;
  placeholder?: string;
  id?: string;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const deferred = useDeferredValue(q);
  const results = useEmployeeSearch(deferred);
  const selected = useEmployee(value || undefined);
  useLayoutEffect(() => () => setOpen(false), []);

  return (
    <div className={cn("flex items-center gap-1", className)}>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <Button id={id} variant="outline" role="combobox" aria-expanded={open} className="w-full min-w-48 justify-between font-normal">
            <span className={cn("truncate", !value && "text-muted-foreground")}>
              {value ? (selected.data ? `${selected.data.full_name} (${selected.data.employee_code})` : "Loading…") : placeholder}
            </span>
            <ChevronsUpDown className="opacity-50" />
          </Button>
        </PopoverTrigger>
        <PopoverContent className="w-72 p-2" align="start">
          <Input autoFocus placeholder="Search name or ID" value={q} onChange={(e) => setQ(e.target.value)} className="mb-2" />
          <ul role="listbox" className="max-h-64 overflow-y-auto text-sm">
            {results.isPending && <li className="px-2 py-1.5 text-muted-foreground">Searching…</li>}
            {results.data?.length === 0 && <li className="px-2 py-1.5 text-muted-foreground">No employees found</li>}
            {results.data?.map((e) => (
              <li key={e.id}>
                <button
                  type="button"
                  role="option"
                  aria-selected={e.id === value}
                  className="flex w-full items-center justify-between gap-2 rounded-sm px-2 py-1.5 text-left hover:bg-muted"
                  onClick={() => {
                    onChange(e.id);
                    setOpen(false);
                  }}
                >
                  <span className="truncate">
                    {e.full_name} <span className="text-muted-foreground">{e.employee_code}</span>
                  </span>
                  {e.id === value && <Check className="size-4" />}
                </button>
              </li>
            ))}
          </ul>
        </PopoverContent>
      </Popover>
      {value && (
        <Button variant="ghost" size="icon-sm" aria-label="Clear employee" onClick={() => onChange("")}>
          <X />
        </Button>
      )}
    </div>
  );
}
