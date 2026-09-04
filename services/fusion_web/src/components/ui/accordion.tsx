import * as AccordionPrimitive from "@radix-ui/react-accordion";
import { ChevronDown } from "lucide-react";
import { forwardRef } from "react";
import type { ComponentPropsWithoutRef } from "react";

export const Accordion = AccordionPrimitive.Root;

export const AccordionItem = forwardRef<
  HTMLDivElement,
  ComponentPropsWithoutRef<typeof AccordionPrimitive.Item>
>(function AccordionItem({ className = "", ...props }, ref) {
  return (
    <AccordionPrimitive.Item
      ref={ref}
      className={`border-l-2 border-slate-700 pl-3 ${className}`}
      {...props}
    />
  );
});

export function AccordionTrigger({
  className = "",
  children,
  ...props
}: ComponentPropsWithoutRef<typeof AccordionPrimitive.Trigger>) {
  return (
    <AccordionPrimitive.Header>
      <AccordionPrimitive.Trigger
        className={`group flex w-full items-center justify-between gap-2 py-2 text-left text-[13px] text-slate-700 ${className}`}
        {...props}
      >
        {children}
        <ChevronDown className="h-3.5 w-3.5 shrink-0 text-slate-400 transition-transform group-data-[state=open]:rotate-180" />
      </AccordionPrimitive.Trigger>
    </AccordionPrimitive.Header>
  );
}

export function AccordionContent({
  className = "",
  ...props
}: ComponentPropsWithoutRef<typeof AccordionPrimitive.Content>) {
  return (
    <AccordionPrimitive.Content
      className={`pb-3 text-[12px] text-slate-600 ${className}`}
      {...props}
    />
  );
}
