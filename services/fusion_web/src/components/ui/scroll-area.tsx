import type { HTMLAttributes, PropsWithChildren } from "react";

export function ScrollArea({
  className = "",
  children,
  ...props
}: PropsWithChildren<HTMLAttributes<HTMLDivElement>>) {
  return (
    <div
      className={`min-h-0 overflow-auto overscroll-contain ${className}`}
      {...props}
    >
      {children}
    </div>
  );
}
