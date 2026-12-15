import type { HTMLAttributes, ReactNode, TdHTMLAttributes, ThHTMLAttributes } from "react";

export function Table({
  className = "",
  children,
  "aria-label": ariaLabel,
  ...props
}: HTMLAttributes<HTMLTableElement> & { children: ReactNode }) {
  return (
    <div
      role="region"
      aria-label={ariaLabel ?? "Data table"}
      tabIndex={0}
      className="w-full overflow-x-auto focus-visible:outline-offset-[-2px]"
    >
      <table
        aria-label={ariaLabel}
        className={`w-full border-collapse text-left text-xs ${className}`}
        {...props}
      >
        {children}
      </table>
    </div>
  );
}

export function TableHead({ children }: { children: ReactNode }) {
  return (
    <thead className="border-b border-border bg-surface-muted text-ink-muted">
      {children}
    </thead>
  );
}

export function TableBody({ children }: { children: ReactNode }) {
  return <tbody className="divide-y divide-border bg-surface">{children}</tbody>;
}

export function TableRow({
  className = "",
  children,
  ...props
}: HTMLAttributes<HTMLTableRowElement> & { children: ReactNode }) {
  return (
    <tr className={`hover:bg-surface-muted/70 transition-colors duration-100 ${className}`} {...props}>
      {children}
    </tr>
  );
}

export function TableHeaderCell({
  align = "left",
  className = "",
  children,
  ...props
}: ThHTMLAttributes<HTMLTableCellElement> & { align?: "left" | "right"; children: ReactNode }) {
  return (
    <th
      scope="col"
      className={`px-3 py-2.5 font-semibold whitespace-nowrap ${
        align === "right" ? "text-right" : "text-left"
      } ${className}`}
      {...props}
    >
      {children}
    </th>
  );
}

export function TableCell({
  align = "left",
  monospace = false,
  className = "",
  children,
  ...props
}: TdHTMLAttributes<HTMLTableCellElement> & {
  align?: "left" | "right";
  monospace?: boolean;
  children: ReactNode;
}) {
  return (
    <td
      className={`px-3 py-2.5 text-ink align-middle ${
        align === "right" ? "text-right" : "text-left"
      } ${monospace ? "font-mono tabular-nums" : ""} ${className}`}
      {...props}
    >
      {children}
    </td>
  );
}
