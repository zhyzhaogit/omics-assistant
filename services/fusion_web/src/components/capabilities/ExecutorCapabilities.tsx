import { useBiomniStore } from "../../store/useBiomniStore";
const executorLanguageLabels: Record<string, string> = {
  python: "Python",
  bash: "Bash",
  r: "R",
};
export function ExecutorCapabilities() {
  const capabilities = useBiomniStore((state) => state.capabilities);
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
      className="border-b border-slate-200 p-3"
      aria-label="Executor capabilities"
    >
      <div className="mb-2 flex items-center justify-between">
        <h2 className="font-medium text-slate-900">Executor</h2>
        <span
          className={`font-mono text-[11px] ${browserDirect ? "text-red-700" : "text-green-700"}`}
        >
          {browserDirect ? "browser-direct" : "internal-only"}
        </span>
      </div>
      <ul className="space-y-1">
        {languages.map((language) => {
          const label = executorLanguageLabels[language.id] ?? language.id;
          return (
            <li
              key={language.id}
              className="flex items-center gap-2 rounded-md px-2 py-1 hover:bg-slate-100"
            >
              <span
                className={`h-2 w-2 rounded-full ${language.available ? "bg-green-700" : "bg-slate-300"}`}
                aria-hidden="true"
              />
              <span className="min-w-0 flex-1 text-slate-700">{label}</span>
              <span
                className={`font-mono text-[11px] ${language.available ? "text-green-700" : "text-slate-400"}`}
              >
                {language.available
                  ? "ready"
                  : (language.reason ?? "unavailable")}
              </span>
            </li>
          );
        })}
      </ul>
      <div className="mt-3 border-t border-slate-200 pt-3">
        <div className="mb-2 text-[11px] font-medium uppercase tracking-[0.16em] text-slate-400">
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
                className="rounded-md px-2 py-1 hover:bg-slate-100"
              >
                <div className="flex items-center gap-2">
                  <span
                    className={`h-2 w-2 rounded-full ${profile.available ? "bg-green-700" : "bg-slate-300"}`}
                    aria-hidden="true"
                  />
                  <span className="min-w-0 flex-1 truncate font-mono text-[11px] text-slate-700">
                    {profile.id}
                  </span>
                  <span
                    className={`font-mono text-[11px] ${profile.available ? "text-green-700" : "text-slate-400"}`}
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
