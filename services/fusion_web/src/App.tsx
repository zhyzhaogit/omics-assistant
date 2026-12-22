import { useEffect } from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { AuthGate, AuthProvider, useAuth } from "./components/auth/AuthProvider";
import { ErrorBoundary } from "./components/ui/ErrorBoundary";
import { ActionDialog } from "./components/ui/ActionDialog";
import { ToastHost } from "./components/common/ToastHost";
import { WorkbenchLayout } from "./components/layout/WorkbenchLayout";
import { SearchCommandModal } from "./components/modals/SearchCommandModal";
import { ProjectModals } from "./components/modals/ProjectModals";
import { ShareSessionModal } from "./components/modals/ShareSessionModal";
import { AllCapabilitiesModal } from "./components/modals/AllCapabilitiesModal";
import { MoleculeStudioModal } from "./components/modals/MoleculeStudioModal";
import { ProjectPackagesModal } from "./components/workspace/ProjectPackagesModal";
import { ProjectHomePage } from "./pages/ProjectHomePage";
import { AllTasksPage } from "./pages/AllTasksPage";
import { TaskDetailPage } from "./pages/TaskDetailPage";
import { ProtocolsPage } from "./pages/ProtocolsPage";
import { SkillsPage } from "./pages/SkillsPage";
import { SettingsPage } from "./pages/SettingsPage";
import { useOmicsStore } from "./store/useOmicsStore";
import { applyThemeToHtml, useUiStore } from "./store/uiStore";
import { fusionClient } from "./api/fusionClient";

function WorkbenchRoutes() {
  const location = useLocation();
  const { user } = useAuth();

  const hydrateFromApi = useOmicsStore((state) => state.hydrateFromApi);
  const activeProjectId = useOmicsStore((state) => state.activeProjectId);
  const projects = useOmicsStore((state) => state.projects);
  const isFocusMode = useUiStore((state) => state.isFocusMode);
  const toggleFocusMode = useUiStore((state) => state.toggleFocusMode);
  const packagesModalOpen = useUiStore((state) => state.packagesModalOpen);
  const setPackagesModalOpen = useUiStore((state) => state.setPackagesModalOpen);

  useEffect(() => {
    if (!user) return;
    const ui = useUiStore.getState();
    ui.hydrateUiPrefs(user.id);
    const refreshed = useUiStore.getState();
    applyThemeToHtml(refreshed.themeMode, refreshed.colorScheme);
    void hydrateFromApi();
    let cancelled = false;
    void fusionClient
      .getPreferences()
      .then(({ preferences }) => {
        if (cancelled || !preferences.updated_at) return;
        const currentUi = useUiStore.getState();
        currentUi.setThemeMode(preferences.theme_mode);
        currentUi.setColorScheme(preferences.color_scheme);
        useOmicsStore.getState().setLocale(preferences.ui_locale);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [hydrateFromApi, user?.id]);

  // Global Cmd/Ctrl+. toggles Focus Mode. Cmd/Ctrl+K is owned by SearchCommandModal
  // so pressing it never double-toggles searchOpen.
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && !event.altKey && !event.shiftKey && event.key === ".") {
        event.preventDefault();
        toggleFocusMode();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [toggleFocusMode]);

  const isSkillsOrSettings =
    location.pathname.startsWith("/app/skills") ||
    location.pathname.startsWith("/app/protocols") ||
    location.pathname.startsWith("/app/settings");
  const defaultProjectId = activeProjectId || projects[0]?.id || "default";
  const defaultProjectUrl = `/app/projects/${encodeURIComponent(defaultProjectId)}`;

  return (
    <>
      <WorkbenchLayout hideProjectSidebar={isSkillsOrSettings || isFocusMode}>
        <ErrorBoundary>
          <Routes>
            <Route path="/app/projects/:projectId" element={<ProjectHomePage />} />
            <Route path="/app/projects/:projectId/tasks" element={<AllTasksPage />} />
            <Route path="/app/projects/:projectId/tasks/:taskId" element={<TaskDetailPage />} />
            <Route path="/app/protocols" element={<ProtocolsPage />} />
            <Route path="/app/skills" element={<SkillsPage />} />
            <Route path="/app/settings" element={<SettingsPage />} />
            <Route path="/app" element={<Navigate to={defaultProjectUrl} replace />} />
            <Route path="/" element={<Navigate to={defaultProjectUrl} replace />} />
            <Route path="/login" element={<Navigate to={defaultProjectUrl} replace />} />
            <Route path="/login/*" element={<Navigate to={defaultProjectUrl} replace />} />
            <Route path="*" element={<Navigate to={defaultProjectUrl} replace />} />
          </Routes>
        </ErrorBoundary>
      </WorkbenchLayout>

      <ToastHost />
      <ActionDialog />
      <SearchCommandModal />
      <ProjectModals />
      <ShareSessionModal />
      <ProjectPackagesModal
        open={packagesModalOpen}
        onClose={() => setPackagesModalOpen(false)}
      />
      <AllCapabilitiesModal />
      <MoleculeStudioModal />
    </>
  );
}

export default function App() {
  useEffect(() => {
    const ui = useUiStore.getState();
    applyThemeToHtml(ui.themeMode, ui.colorScheme);
  }, []);

  return (
    <ErrorBoundary>
      <AuthProvider>
        <AuthGate>
          <BrowserRouter>
            <WorkbenchRoutes />
          </BrowserRouter>
        </AuthGate>
      </AuthProvider>
    </ErrorBoundary>
  );
}
