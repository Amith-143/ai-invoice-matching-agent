import type { LabelHTMLAttributes, ReactNode } from "react";

export interface LabelProps extends LabelHTMLAttributes<HTMLLabelElement> {
  required?: boolean;
  children: ReactNode;
}

export function Label({
  required = false,
  className = "",
  children,
  ...props
}: LabelProps) {
  return (
    <label
      className={`block text-xs font-medium text-ink mb-1 ${className}`}
      {...props}
    >
      {children}
      {required && (
        <span className="ml-0.5 text-crimson" aria-hidden="true">
          *
        </span>
      )}
    </label>
  );
}
