import { useBiomniStore } from "../../store/useBiomniStore";
export function RuntimeCapabilities() {
  const capabilities = useBiomniStore((state) => state.capabilities);
  const streaming = capabilities?.runtime?.streaming;
  const mode = String(streaming?.mode ?? "graph_step");
  const provider = String(streaming?.provider ?? "runtime");
  const modelFamily = String(streaming?.model_family ?? "unknown");
  const tokenDelta = streaming?.token_delta === true;
  return (
    <section
      id="runtime-capabilities"
      className="border-b border-slate-200 p-3"
      aria-label="Runtime streaming capabilities"
    >
      <div className="mb-2 flex items-center justify-between">
        <h2 className="font-medium text-slate-900">Runtime</h2>
        <span
          className={`font-mono text-[11px] ${tokenDelta ? "text-green-700" : "text-slate-500"}`}
        >
          {mode === "token_delta" ? "token_delta" : "graph_step"}
        </span>
      </div>
      <dl className="grid grid-cols-2 gap-x-2 gap-y-1 font-mono text-[11px]">
        <dt className="text-slate-400">provider</dt>
        <dd className="truncate text-slate-700">{provider}</dd>
        <dt className="text-slate-400">model_family</dt>
        <dd className="truncate text-slate-700">{modelFamily}</dd>
      </dl>
    </section>
  );
}
