import { useOmicsStore } from "../../store/useOmicsStore";

const executorLanguageLabels: Record<string, string> = {
  python: "Python",
  bash: "Bash",
  r: "R",
};

export function ExecutorCapabilities() {
  const capabilities = useOmicsStore((state) => state.capabilities);
  const languages = capabilities?.executor?.languages ?? [
    { id: "python", available: false, reason: "Loading capability probe" },
    { id: "bash", available: false, reason: "Loading capability probe" },
    { id: "r", available: false, reason: "Loading capability probe" },
  ];
  const profiles = capabilities?.executor?.profiles ?? [
    {
      id: "python-general",
      language: "python",
      available: false,
      description: "Loading execution profile probe",
      packages: [],
    },
    {
      id: "r-base",
      language: "r",
      available: false,
      description: "Loading execution profile probe",
      packages: ["base"],
    },
  ];
  const browserDirect = capabilities?.executor?.browser_direct_access === true;

  return (
    <section
      id="executor-capabilities"
      className="border-b border-[#E6E4DD] p-3"
      aria-label="Executor capabilities"
    >
      <div className="mb-2 flex items-center justify-between">
        <h2 className="text-[12px] font-semibold text-slate-900">Executor</h2>
        <span
          className={`rounded-full px-1.5 py-0.5 font-mono text-[10px] ${
            browserDirect
              ? "bg-rose-50 text-rose-700 ring-1 ring-rose-600/20"
              : "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-600/20"
          }`}
        >
          {browserDirect ? "browser-direct" : "internal-only"}
        </span>
      </div>
      <ul className="space-y-1 text-[12px]">
        {languages.map((language) => {
          const label = executorLanguageLabels[language.id] ?? language.id;
          return (
            <li
              key={language.id}
              className="flex items-center gap-2 rounded-md px-2 py-1 hover:bg-[#FAF9F6]"
            >
              <span
                className={`h-2 w-2 shrink-0 rounded-full ${language.available ? "bg-emerald-600" : "bg-slate-300"}`}
                aria-hidden="true"
              />
              <span className="min-w-0 flex-1 text-slate-700">{label}</span>
              <span
                className={`font-mono text-[11px] truncate max-w-[160px] ${language.available ? "text-emerald-700" : "text-slate-400"}`}
                title={language.available ? "ready" : (language.reason ?? "unavailable")}
              >
                {language.available
                  ? "ready"
                  : (language.reason ?? "unavailable")}
              </span>
            </li>
          );
        })}
      </ul>
      <div className="mt-2.5 border-t border-[#F1EFE9] pt-2.5">
        <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-400">
          Execution environments
        </div>
        <ul className="space-y-1">
          {profiles.map((profile) => {
            const packages = profile.packages?.length
              ? profile.packages.join(", ")
              : "runtime default";
            return (
              <li
                key={profile.id}
                className="rounded-md px-2 py-1 hover:bg-[#FAF9F6]"
              >
                <div className="flex items-center gap-2">
                  <span
                    className={`h-2 w-2 shrink-0 rounded-full ${profile.available ? "bg-emerald-600" : "bg-slate-300"}`}
                    aria-hidden="true"
                  />
                  <span className="min-w-0 flex-1 truncate font-mono text-[11px] text-slate-700">
                    {profile.id}
                  </span>
                  <span
                    className={`font-mono text-[11px] ${profile.available ? "text-emerald-700" : "text-slate-400"}`}
                  >
                    {profile.available
                      ? "ready"
                      : (profile.reason ?? "unavailable")}
                  </span>
                </div>
                <div className="mt-0.5 truncate pl-4 text-[11px] text-slate-500">
                  {profile.description ?? profile.language}
                </div>
                <div className="truncate pl-4 font-mono text-[10px] text-slate-400">
                  {packages}
                </div>
              </li>
            );
          })}
        </ul>
      </div>
    </section>
  );
}
