import {
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "../ui/accordion";
import type { TaskStatus } from "../../store/useBiomniStore";

export const statusTone: Record<TaskStatus, string> = {
  pending: "border-slate-300 text-slate-700",
  in_progress: "border-blue-600 text-blue-700",
  completed: "border-green-700 text-green-700",
  failed: "border-red-700 text-red-700",
};

export interface TracePanelRecord {
  id: string;
  title: string;
  status: TaskStatus;
  duration: string;
  details: string;
  stepId?: string;
  createdAt?: string;
  runId?: string;
  eventType?: string;
  toolName?: string;
  rawContent?: string | null;
  metadata?: Record<string, unknown>;
  visibleInTimeline?: boolean;
}

export function TracePanel({
  trace,
  focused,
  setRef,
}: {
  trace: TracePanelRecord;
  focused: boolean;
  setRef: (node: HTMLDivElement | null) => void;
}) {
  return (
    <AccordionItem
      ref={setRef}
      value={trace.id}
      data-step-id={trace.stepId}
      className={`${statusTone[trace.status]} border-l-2 bg-transparent ${focused ? "rounded-md bg-white ring-1 ring-slate-300" : ""}`}
    >
      <AccordionTrigger>
        <span className="flex min-w-0 items-center gap-2">
          <span className="truncate font-medium text-slate-800">
            {trace.title}
          </span>
        </span>
        <span className="ml-auto pr-2 font-mono text-[11px] text-slate-400">
          {trace.duration}
        </span>
      </AccordionTrigger>
      <AccordionContent>
        <pre className="overflow-auto rounded-md bg-slate-100 p-3 font-mono text-[12px] leading-5 text-slate-700">
          {trace.details}
        </pre>
      </AccordionContent>
    </AccordionItem>
  );
}
