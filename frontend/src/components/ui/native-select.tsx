import * as React from "react";

import { cn } from "@/lib/utils";

/**
 * A styled native <select>. The contract requires native selects (team switcher "Team",
 * "Priority", "Owner", "Your rating") so they have the `combobox`/listbox semantics that
 * getByLabel(...).selectOption(...) drives.
 */
function NativeSelect({ className, children, ...props }: React.ComponentProps<"select">) {
  return (
    <select
      data-slot="native-select"
      className={cn(
        "h-9 min-w-0 rounded-md border border-input bg-transparent px-3 py-1 pr-8 text-sm shadow-xs outline-none transition-[color,box-shadow] disabled:cursor-not-allowed disabled:opacity-50",
        "focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50",
        "aria-invalid:border-destructive aria-invalid:ring-destructive/20",
        className,
      )}
      {...props}
    >
      {children}
    </select>
  );
}

export { NativeSelect };
