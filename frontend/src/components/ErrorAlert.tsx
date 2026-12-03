import { Icon } from "@/components/ui";
import type { ApiError } from "@/types";

export function ErrorAlert({ error, compact = false }: { error: ApiError; compact?: boolean }) {
  return (
    <div role="alert" className={`flex gap-3 rounded-xl border border-red-200 bg-red-50 text-sm ${compact ? "p-3" : "p-4"}`}>
      <span className="mt-0.5 text-red-600">
        <Icon name="alert" className="h-5 w-5" />
      </span>
      <div className="min-w-0">
        <p className="font-semibold text-red-900">{error.title}</p>
        <p className="mt-0.5 break-words text-red-800">{error.message}</p>
        {error.hints.length > 0 && (
          <div className="mt-2 text-red-800">
            <p className="font-medium">Please verify:</p>
            <ul className="mt-1 ml-5 list-disc space-y-0.5">
              {error.hints.map((h) => (
                <li key={h}>{h}</li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </div>
  );
}
