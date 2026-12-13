import type { ReactNode } from "react";
import { AlertTriangle, CheckCircle2, Info, OctagonAlert } from "lucide-react";

export type AlertVariant = "info" | "success" | "warning" | "error";

export interface AlertBannerProps {
  variant?: AlertVariant;
  title?: string;
  children: ReactNode;
  action?: ReactNode;
  className?: string;
}

const ALERT_STYLES: Record<AlertVariant, { box: string; title: string; icon: ReactNode; role: "alert" | "status" }> = {
  info: {
    box: "border-matched-border bg-matched-bg text-ink",
    title: "text-matched",
    icon: <Info className="mt-0.5 h-4 w-4 text-matched shrink-0" aria-hidden="true" />,
    role: "status",
  },
  success: {
    box: "border-emerald-border bg-emerald-bg text-emerald-950",
    title: "text-emerald",
    icon: <CheckCircle2 className="mt-0.5 h-4 w-4 text-emerald shrink-0" aria-hidden="true" />,
    role: "status",
  },
  warning: {
    box: "border-amber-border bg-amber-bg text-amber-950",
    title: "text-amber",
    icon: <AlertTriangle className="mt-0.5 h-4 w-4 text-amber shrink-0" aria-hidden="true" />,
    role: "alert",
  },
  error: {
    box: "border-crimson-border bg-crimson-bg text-red-950",
    title: "text-crimson",
    icon: <OctagonAlert className="mt-0.5 h-4 w-4 text-crimson shrink-0" aria-hidden="true" />,
    role: "alert",
  },
};

export function AlertBanner({
  variant = "info",
  title,
  children,
  action,
  className = "",
}: AlertBannerProps) {
  const meta = ALERT_STYLES[variant];
  return (
    <div
      role={meta.role}
      className={`flex items-start justify-between gap-3 rounded-md border px-3.5 py-2.5 text-sm ${meta.box} ${className}`}
    >
      <div className="flex items-start gap-2.5 min-w-0">
        {meta.icon}
        <div className="min-w-0">
          {title && <p className={`font-semibold text-xs ${meta.title}`}>{title}</p>}
          <div className="text-xs leading-5">{children}</div>
        </div>
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </div>
  );
}
