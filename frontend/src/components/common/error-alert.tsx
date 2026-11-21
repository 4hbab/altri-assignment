import { cn } from "@/lib/utils";

/**
 * A server refusal or validation message (contracts.md section 5, "Errors"): role="alert", with
 * the server's own message. Inside a modal dialog it must be rendered within the dialog content,
 * because the rest of the page is aria-hidden while the dialog is open.
 */
export function ErrorAlert({
  message,
  onDismiss,
  className,
}: {
  message: string;
  onDismiss?: () => void;
  className?: string;
}) {
  return (
    <div
      role="alert"
      className={cn(
        "flex items-start gap-3 rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive",
        className,
      )}
    >
      <span aria-hidden="true" className="mt-0.5 font-bold">
        !
      </span>
      <p className="flex-1">{message}</p>
      {onDismiss && (
        <button
          type="button"
          onClick={onDismiss}
          className="rounded px-1 text-xs font-medium underline-offset-2 hover:underline"
        >
          Dismiss
        </button>
      )}
    </div>
  );
}
