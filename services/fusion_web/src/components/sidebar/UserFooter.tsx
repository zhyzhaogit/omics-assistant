import { useState, useRef, useEffect } from "react";
import { User, Settings, LogOut, RotateCcw, MoreVertical, ShieldCheck } from "lucide-react";
import { useAuth } from "../auth/AuthProvider";
import { useBiomniStore } from "../../store/useBiomniStore";
import { useI18n } from "../../i18n";
import { UserAccountModal } from "./UserAccountModal";

export function UserFooter() {
  const { user, authMode, logout } = useAuth();
  const { t, displayStatusText } = useI18n();
  const statusText = useBiomniStore((state) => state.statusText);
  const hydrateFromApi = useBiomniStore((state) => state.hydrateFromApi);

  const [menuOpen, setMenuOpen] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [modalTab, setModalTab] = useState<"profile" | "settings">("profile");
  const [isSpinning, setIsSpinning] = useState(false);
  const menuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        setMenuOpen(false);
      }
    }
    if (menuOpen) {
      document.addEventListener("mousedown", handleClickOutside);
    }
    return () => {
      document.removeEventListener("mousedown", handleClickOutside);
    };
  }, [menuOpen]);

  const handleRefresh = async () => {
    setIsSpinning(true);
    setMenuOpen(false);
    try {
      await hydrateFromApi();
    } finally {
      setIsSpinning(false);
    }
  };

  const handleOpenModal = (tab: "profile" | "settings") => {
    setModalTab(tab);
    setModalOpen(true);
    setMenuOpen(false);
  };

  const handleLogout = async () => {
    setMenuOpen(false);
    if (window.confirm(t("logoutConfirm"))) {
      await logout();
    }
  };

  const displayName = user?.display_name || user?.username || "Researcher";
  const userInitial = displayName.charAt(0).toUpperCase();

  // Status color
  const isReady = statusText === "Ready" || statusText === "就绪";
  const isStreaming = statusText === "Streaming" || statusText === "流式生成中";

  return (
    <>
      <div ref={menuRef} className="relative border-t border-slate-200 bg-slate-50/70 p-2">
        {/* Secondary Popover Menu */}
        {menuOpen ? (
          <div
            role="menu"
            aria-label={t("account")}
            className="absolute bottom-full left-2 right-2 mb-2 z-40 overflow-hidden rounded-xl border border-slate-200/80 bg-white p-1 shadow-xl ring-1 ring-slate-900/5 animate-in fade-in zoom-in-95 duration-100"
          >
            {/* User details header in menu */}
            <div className="border-b border-slate-100 px-3 py-2.5">
              <p className="text-xs font-semibold text-slate-900 leading-none">
                {displayName}
              </p>
              <div className="mt-1 flex items-center gap-1.5">
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    isStreaming ? "bg-blue-500 animate-ping" : isReady ? "bg-emerald-500 animate-pulse" : "bg-slate-400"
                  }`}
                />
                <span className="font-mono text-[11px] text-slate-500">
                  {displayStatusText(statusText)}
                </span>
              </div>
            </div>

            <div className="py-1">
              <button
                type="button"
                role="menuitem"
                onClick={() => handleOpenModal("profile")}
                className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-xs font-medium text-slate-700 hover:bg-slate-100 transition-colors cursor-pointer"
              >
                <User className="h-3.5 w-3.5 text-slate-500" />
                <span>{t("userProfile")}</span>
              </button>
              <button
                type="button"
                role="menuitem"
                onClick={() => handleOpenModal("settings")}
                className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-xs font-medium text-slate-700 hover:bg-slate-100 transition-colors cursor-pointer"
              >
                <Settings className="h-3.5 w-3.5 text-slate-500" />
                <span>{t("settings")}</span>
              </button>
              <button
                type="button"
                role="menuitem"
                onClick={() => void handleRefresh()}
                className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-xs font-medium text-slate-700 hover:bg-slate-100 transition-colors cursor-pointer"
              >
                <RotateCcw className={`h-3.5 w-3.5 text-slate-500 ${isSpinning ? "animate-spin" : ""}`} />
                <span>{t("refreshConnection")}</span>
              </button>
            </div>

            {authMode !== "disabled" ? (
              <div className="border-t border-slate-100 pt-1">
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => void handleLogout()}
                  className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-xs font-medium text-red-600 hover:bg-red-50 transition-colors cursor-pointer"
                >
                  <LogOut className="h-3.5 w-3.5 text-red-500" />
                  <span>{t("logout")}</span>
                </button>
              </div>
            ) : null}
          </div>
        ) : null}

        {/* User Card Button in Sidebar Bottom */}
        <button
          type="button"
          aria-expanded={menuOpen}
          aria-label={t("account")}
          onClick={() => setMenuOpen((prev) => !prev)}
          className="flex w-full items-center justify-between rounded-lg p-1.5 hover:bg-slate-200/60 transition-colors cursor-pointer group"
        >
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="relative shrink-0">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-slate-900 text-xs font-semibold text-white shadow-2xs">
                {userInitial}
              </div>
              <span
                className={`absolute -bottom-0.5 -right-0.5 h-2.5 w-2.5 rounded-full border-2 border-white ${
                  isStreaming ? "bg-blue-500" : isReady ? "bg-emerald-500" : "bg-slate-400"
                }`}
                title={displayStatusText(statusText)}
              />
            </div>
            <div className="min-w-0 text-left">
              <p className="truncate text-xs font-medium text-slate-900 leading-tight">
                {displayName}
              </p>
              <p className="truncate text-[11px] text-slate-500 flex items-center gap-1">
                <ShieldCheck className="h-3 w-3 text-emerald-600 inline shrink-0" />
                <span className="truncate">{t("roleResearcher")}</span>
              </p>
            </div>
          </div>
          <div className="rounded p-1 text-slate-400 group-hover:text-slate-700">
            <MoreVertical className="h-4 w-4" />
          </div>
        </button>
      </div>

      {/* Profile & Settings Dialog */}
      <UserAccountModal
        isOpen={modalOpen}
        initialTab={modalTab}
        onClose={() => setModalOpen(false)}
      />
    </>
  );
}
