import { useOmicsStore } from "../../store/useOmicsStore";

export function RuntimeCapabilities() {
  const capabilities = useOmicsStore((state) => state.capabilities);
  const runtime = capabilities?.runtime;
  const streaming = runtime?.streaming;
  const mode = String(streaming?.mode ?? "graph_step");
  const provider = String(streaming?.provider ?? "runtime");
  const model = runtime?.model ?? null;
  const modelFamily = String(streaming?.model_family ?? "unknown");
  const maxSteps = runtime?.max_steps ?? null;
  const contextWindow = runtime?.context_window_tokens ?? null;
  const tokenDelta = streaming?.token_delta === true;

  return (
    <section
      id="runtime-capabilities"
      className="border-b border-[#E6E4DD] p-3"
      aria-label="Runtime streaming capabilities"
    >
      <div className="mb-2 flex items-center justify-between">
        <h2 className="text-[12px] font-semibold text-slate-900">Runtime</h2>
        <span
          className={`rounded-full px-1.5 py-0.5 font-mono text-[10px] ${
            tokenDelta
              ? "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-600/20"
              : "bg-[#F4F3EE] text-slate-600"
          }`}
        >
          {mode === "token_delta" ? "token_delta" : "graph_step"}
        </span>
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 font-mono text-[11px]">
        {model ? (
          <>
            <dt className="text-slate-400">model</dt>
            <dd className="truncate text-slate-800 font-medium" title={model}>{model}</dd>
          </>
        ) : null}
        <dt className="text-slate-400">provider</dt>
        <dd className="truncate text-slate-700">{provider}</dd>
        <dt className="text-slate-400">model_family</dt>
        <dd className="truncate text-slate-700">{modelFamily}</dd>
        {typeof maxSteps === "number" ? (
          <>
            <dt className="text-slate-400">max_steps</dt>
            <dd className="truncate text-slate-700">{maxSteps}</dd>
          </>
        ) : null}
        {typeof contextWindow === "number" ? (
          <>
            <dt className="text-slate-400">context</dt>
            <dd className="truncate text-slate-700">
              {contextWindow >= 1000 ? `${Math.round(contextWindow / 1000)}k` : contextWindow} tok
            </dd>
          </>
        ) : null}
      </dl>
    </section>
  );
}
