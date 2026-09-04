import type { TextareaHTMLAttributes } from "react";

export function Input({
  className = "",
  ...props
}: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return (
    <textarea
      className={`min-h-24 w-full resize-none rounded-lg border border-slate-200 bg-white px-3 py-2 pr-24 font-mono text-[13px] leading-5 text-slate-900 outline-none placeholder:text-slate-400 focus:border-slate-400 ${className}`}
      {...props}
    />
  );
}
