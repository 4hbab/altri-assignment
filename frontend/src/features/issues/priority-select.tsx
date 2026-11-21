import { NativeSelect } from "@/components/ui/native-select";

export const PRIORITY_OPTIONS = [1, 2, 3, 4, 5] as const;

/** A native select of "None" and 1–5 (contracts.md section 5, "Priority"). */
export function PrioritySelect({
  value,
  onChange,
  id,
  ariaLabel,
  disabled,
  className,
}: {
  value: number | null;
  onChange: (priority: number | null) => void;
  id?: string;
  ariaLabel?: string;
  disabled?: boolean;
  className?: string;
}) {
  return (
    <NativeSelect
      id={id}
      aria-label={ariaLabel}
      value={value === null ? "" : String(value)}
      disabled={disabled}
      onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))}
      className={className}
    >
      <option value="">None</option>
      {PRIORITY_OPTIONS.map((p) => (
        <option key={p} value={String(p)}>
          {p}
        </option>
      ))}
    </NativeSelect>
  );
}
