import { Suspense, lazy } from 'react';
import { useUiStore } from './store/uiStore';

export const ProjectHomePage = lazy(() =>
  import('./pages/ProjectHomePage').then((m) => ({ default: m.ProjectHomePage })),
);
export const AllTasksPage = lazy(() =>
  import('./pages/AllTasksPage').then((m) => ({ default: m.AllTasksPage })),
);
export const TaskDetailPage = lazy(() =>
  import('./pages/TaskDetailPage').then((m) => ({ default: m.TaskDetailPage })),
);
export const ProtocolsPage = lazy(() =>
  import('./pages/ProtocolsPage').then((m) => ({ default: m.ProtocolsPage })),
);
export const SkillsPage = lazy(() =>
  import('./pages/SkillsPage').then((m) => ({ default: m.SkillsPage })),
);
export const SettingsPage = lazy(() =>
  import('./pages/SettingsPage').then((m) => ({ default: m.SettingsPage })),
);

const SearchCommandModal = lazy(() =>
  import('./components/modals/SearchCommandModal').then((m) => ({
    default: m.SearchCommandModal,
  })),
);
const ProjectModals = lazy(() =>
  import('./components/modals/ProjectModals').then((m) => ({ default: m.ProjectModals })),
);
const ShareSessionModal = lazy(() =>
  import('./components/modals/ShareSessionModal').then((m) => ({
    default: m.ShareSessionModal,
  })),
);
const ProjectPackagesModal = lazy(() =>
  import('./components/workspace/ProjectPackagesModal').then((m) => ({
    default: m.ProjectPackagesModal,
  })),
);
const AllCapabilitiesModal = lazy(() =>
  import('./components/modals/AllCapabilitiesModal').then((m) => ({
    default: m.AllCapabilitiesModal,
  })),
);
const MoleculeStudioModal = lazy(() =>
  import('./components/modals/MoleculeStudioModal').then((m) => ({
    default: m.MoleculeStudioModal,
  })),
);

export function RouteLoadingFallback() {
  return (
    <div
      role="status"
      aria-live="polite"
      className="flex h-full min-h-[240px] w-full items-center justify-center text-[13px] text-muted-foreground"
    >
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-border border-t-primary" />
    </div>
  );
}

export function LazyModalsHost() {
  const searchOpen = useUiStore((state) => state.searchOpen);
  const createProjectOpen = useUiStore((state) => state.createProjectOpen);
  const projectSettingsId = useUiStore((state) => state.projectSettingsId);
  const shareSessionId = useUiStore((state) => state.shareSessionId);
  const packagesModalOpen = useUiStore((state) => state.packagesModalOpen);
  const setPackagesModalOpen = useUiStore((state) => state.setPackagesModalOpen);
  const allCapabilitiesOpen = useUiStore((state) => state.allCapabilitiesOpen);
  const moleculeStudioOpen = useUiStore((state) => state.moleculeStudioOpen);

  return (
    <Suspense fallback={null}>
      {searchOpen ? <SearchCommandModal /> : null}
      {createProjectOpen || projectSettingsId ? <ProjectModals /> : null}
      {shareSessionId ? <ShareSessionModal /> : null}
      {packagesModalOpen ? (
        <ProjectPackagesModal open={packagesModalOpen} onClose={() => setPackagesModalOpen(false)} />
      ) : null}
      {allCapabilitiesOpen ? <AllCapabilitiesModal /> : null}
      {moleculeStudioOpen ? <MoleculeStudioModal /> : null}
    </Suspense>
  );
}
