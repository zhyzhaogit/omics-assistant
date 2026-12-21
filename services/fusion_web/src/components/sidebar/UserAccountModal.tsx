import { useEffect, useState } from "react";
import { X, User, Settings, CheckCircle2, RotateCcw, Shield, Terminal, Database, AlertCircle } from "lucide-react";
import type { ExecutorLanguageCapability, ExecutorProfileCapability } from "../../api/fusionClient";
import { useAuth } from "../auth/AuthProvider";
import { useOmicsStore } from "../../store/useOmicsStore";
import { type I18nKey, useI18n } from "../../i18n";
import { Button } from "../ui/button";

interface UserAccountModalProps {
  isOpen: boolean;
  onClose: () => void;
  initialTab?: "profile" | "settings";
}

const DEFAULT_LANGUAGE_IDS = ["python", "bash", "r"] as const;

function languageLabelKey(id: string): I18nKey | null {
  if (id === "python") return "pythonRuntime";
  if (id === "bash") return "bashRuntime";
  if (id === "r") return "rRuntime";
  return null;
}

function resolveLanguageRows(
  languages: ExecutorLanguageCapability[] | undefined,
  profiles: ExecutorProfileCapability[] | undefined,
  unreportedReason: string,
) {
  const sourceLanguages: ExecutorLanguageCapability[] = languages?.length
    ? languages
    : DEFAULT_LANGUAGE_IDS.map((id) => ({ id, available: false, reason: unreportedReason }));
  return sourceLanguages.map((language) => {
    const matchingProfiles = (profiles ?? []).filter((profile) => profile.language === language.id);
    const packages = Array.from(
      new Set(
        matchingProfiles.flatMap((profile) => profile.packages ?? []).filter((pkg) => pkg.trim().length > 0),
      ),
    );
    const reason = !language.available
      ? (language.reason
        ?? matchingProfiles.find((profile) => profile.reason)?.reason
        ?? unreportedReason)
      : undefined;
    return {
      id: language.id,
      available: language.available,
      packages,
      reason,
    };
  });
}

export function UserAccountModal({
  isOpen,
  onClose,
  initialTab = "profile",
}: UserAccountModalProps) {
  const { user } = useAuth();
  const { locale, setLocale, t } = useI18n();
  const [activeTab, setActiveTab] = useState<"profile" | "settings">(initialTab);
  const [isRefreshing, setIsRefreshing] = useState(false);

  const hydrateFromApi = useOmicsStore((state) => state.hydrateFromApi);
  const sessions = useOmicsStore((state) => state.sessions);
  const projects = useOmicsStore((state) => state.projects);
  const activeProjectId = useOmicsStore((state) => state.activeProjectId);
  const capabilities = useOmicsStore((state) => state.capabilities);

  useEffect(() => {
    setActiveTab(initialTab);
  }, [initialTab, isOpen]);

  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, onClose]);

  const activeProject = projects.find((p) => p.id === activeProjectId);
  const languageRows = resolveLanguageRows(
    capabilities?.executor?.languages,
    capabilities?.executor?.profiles,
    t("capabilitiesUnreported"),
  );

  if (!isOpen) return null;

  const handleRefresh = async () => {
    setIsRefreshing(true);
    try {
      await hydrateFromApi();
    } finally {
      setIsRefreshing(false);
    }
  };

  const displayName = user?.display_name || user?.username || "Researcher";
  const userInitial = displayName.charAt(0).toUpperCase();

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={activeTab === "profile" ? t("userProfile") : t("settings")}
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 backdrop-blur-xs p-4 animate-in fade-in duration-150"
      onClick={onClose}
    >
      <div
        className="w-full max-w-md overflow-hidden rounded-2xl bg-white shadow-2xl ring-1 ring-slate-900/10"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Modal Header */}
        <div className="flex items-center justify-between border-b border-slate-100 bg-slate-50/70 px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-full bg-slate-900 text-sm font-semibold text-white shadow-xs">
              {userInitial}
            </div>
            <div>
              <h3 className="text-base font-semibold text-slate-900 leading-tight">
                {displayName}
              </h3>
              <p className="text-xs text-slate-500">
                {user?.email || "omics-assistant-researcher@workspace.local"}
              </p>
            </div>
          </div>
          <button
            type="button"
            aria-label={t("close")}
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-200/60 hover:text-slate-700 transition-colors cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Tab Navigation */}
        <div className="flex border-b border-slate-100 px-6 pt-2">
          <button
            type="button"
            className={`flex items-center gap-1.5 border-b-2 px-3 py-2.5 text-xs font-medium transition-colors cursor-pointer ${
              activeTab === "profile"
                ? "border-emerald-600 text-emerald-700"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
            onClick={() => setActiveTab("profile")}
          >
            <User className="h-3.5 w-3.5" />
            <span>{t("userProfile")}</span>
          </button>
          <button
            type="button"
            className={`flex items-center gap-1.5 border-b-2 px-3 py-2.5 text-xs font-medium transition-colors cursor-pointer ${
              activeTab === "settings"
                ? "border-emerald-600 text-emerald-700"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
            onClick={() => setActiveTab("settings")}
          >
            <Settings className="h-3.5 w-3.5" />
            <span>{t("settings")}</span>
          </button>
        </div>

        {/* Tab Content */}
        <div className="p-6">
          {activeTab === "profile" ? (
            <div className="space-y-4">
              <div className="rounded-xl border border-slate-100 bg-slate-50/50 p-4 space-y-3">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-slate-500">{t("username")}</span>
                  <span className="font-mono font-medium text-slate-800">
                    {user?.username || "omics-assistant-dev"}
                  </span>
                </div>
                <div className="flex items-center justify-between text-xs">
                  <span className="text-slate-500">{t("displayName")}</span>
                  <span className="font-medium text-slate-800">
                    {displayName}
                  </span>
                </div>
                <div className="flex items-center justify-between text-xs">
                  <span className="text-slate-500">{t("userRole")}</span>
                  <span className="inline-flex items-center gap-1 rounded-md bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700 ring-1 ring-emerald-600/10">
                    <Shield className="h-3 w-3 text-emerald-600" />
                    {t("roleResearcher")}
                  </span>
                </div>
                <div className="flex items-center justify-between text-xs">
                  <span className="text-slate-500">{t("activeProject")}</span>
                  <span className="truncate max-w-[200px] text-slate-700">
                    {activeProject?.title || "通用生物研究"}
                  </span>
                </div>
                <div className="flex items-center justify-between text-xs">
                  <span className="text-slate-500">{t("totalSessions")}</span>
                  <span className="font-mono font-medium text-slate-800">
                    {sessions.length}
                  </span>
                </div>
              </div>
            </div>
          ) : (
            <div className="space-y-5">
              {/* Language Preference */}
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-2">
                  {t("preferences")}
                </label>
                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() => setLocale("zh")}
                    className={`flex items-center justify-center gap-2 rounded-xl border p-2.5 text-xs font-medium transition-all cursor-pointer ${
                      locale === "zh"
                        ? "border-emerald-600 bg-emerald-50/50 text-emerald-900 font-semibold ring-1 ring-emerald-600/20"
                        : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                    }`}
                  >
                    <span>🇨🇳 简体中文</span>
                    {locale === "zh" ? <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" /> : null}
                  </button>
                  <button
                    type="button"
                    onClick={() => setLocale("en")}
                    className={`flex items-center justify-center gap-2 rounded-xl border p-2.5 text-xs font-medium transition-all cursor-pointer ${
                      locale === "en"
                        ? "border-emerald-600 bg-emerald-50/50 text-emerald-900 font-semibold ring-1 ring-emerald-600/20"
                        : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                    }`}
                  >
                    <span>🇺🇸 English</span>
                    {locale === "en" ? <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" /> : null}
                  </button>
                </div>
              </div>

              {/* Execution Environment Status */}
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-2">
                  {t("executionEnvironment")}
                </label>
                <div className="space-y-2.5 rounded-xl border border-slate-100 bg-slate-50/50 p-3 text-xs">
                  {languageRows.map((language) => {
                    const labelKey = languageLabelKey(language.id);
                    const label = labelKey ? t(labelKey) : language.id;
                    const Icon = language.id === "r" ? Database : Terminal;
                    const keyPackages = language.packages.slice(0, 6);
                    const extraPackages = language.packages.length - keyPackages.length;
                    return (
                      <div key={language.id} data-testid={`executor-lang-${language.id}`} className="space-y-1">
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex items-center gap-2 text-slate-700 min-w-0">
                            <Icon className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                            <span className="truncate font-medium">{label}</span>
                          </div>
                          {language.available ? (
                            <span className="flex shrink-0 items-center gap-1 font-mono text-[11px] font-medium text-emerald-600">
                              <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                              {t("online")}
                            </span>
                          ) : (
                            <span className="flex shrink-0 items-center gap-1 font-mono text-[11px] font-medium text-slate-500">
                              <span className="h-1.5 w-1.5 rounded-full bg-slate-300" />
                              {t("offline")}
                            </span>
                          )}
                        </div>
                        {language.available && keyPackages.length > 0 ? (
                          <div className="pl-5.5 font-mono text-[11px] text-slate-500 truncate">
                            {keyPackages.join(", ")}
                            {extraPackages > 0 ? ` +${extraPackages}` : ""}
                          </div>
                        ) : null}
                        {!language.available && language.reason ? (
                          <div className="flex items-center gap-1 pl-5.5 text-[11px] text-amber-700">
                            <AlertCircle className="h-3 w-3 shrink-0 text-amber-500" />
                            <span className="truncate">{language.reason}</span>
                          </div>
                        ) : null}
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* Refresh Button */}
              <div>
                <Button
                  type="button"
                  onClick={() => void handleRefresh()}
                  disabled={isRefreshing}
                  className="w-full flex items-center justify-center gap-2 h-9 text-xs font-medium text-slate-700 border border-slate-200 bg-white hover:bg-slate-50"
                >
                  <RotateCcw className={`h-3.5 w-3.5 ${isRefreshing ? "animate-spin text-emerald-600" : ""}`} />
                  <span>{t("refreshConnection")}</span>
                </Button>
              </div>
            </div>
          )}
        </div>

        {/* Modal Footer */}
        <div className="border-t border-slate-100 bg-slate-50/50 px-6 py-3 flex justify-end">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg !bg-slate-900 px-4 py-1.5 text-xs font-medium !text-white hover:!bg-slate-800 transition-colors cursor-pointer shadow-xs"
          >
            {t("close")}
          </button>
        </div>
      </div>
    </div>
  );
}
