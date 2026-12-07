import { forwardRef, type HTMLAttributes, type PropsWithChildren } from "react";

export const ScrollArea = forwardRef<
  HTMLDivElement,
  PropsWithChildren<HTMLAttributes<HTMLDivElement>>
>(function ScrollArea({ className = "", children, ...props }, ref) {
  return (
    <div
      ref={ref}
      className={`min-h-0 overflow-auto overscroll-contain ${className}`}
      {...props}
    >
      {children}
    </div>
  );
});
