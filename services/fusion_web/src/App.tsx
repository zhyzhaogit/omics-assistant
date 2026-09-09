import { useEffect } from "react";
import { AuthGate, AuthProvider, useAuth } from "./components/auth/AuthProvider";
import { ErrorBoundary } from "./components/ui/ErrorBoundary";
import { AppShell } from "./components/layout/AppShell";
import { LeftNavigation } from "./components/sidebar/LeftNavigation";
import { WorkspaceHeader } from "./components/workspace/WorkspaceHeader";
import { ChatStream } from "./components/workspace/ChatStream";
import { InputConsole } from "./components/workspace/InputConsole";
import { CurrentStatus } from "./components/runs/CurrentStatus";
import { PlanList } from "./components/plan/PlanList";
import { ArtifactTree } from "./components/artifacts/ArtifactTree";
import { ArtifactPreviewPane } from "./components/artifacts/ArtifactPreviewPane";
import { PlanApprovalCard } from "./components/approval/PlanApprovalCard";
import { ResearchContractCard } from "./components/governance/ResearchContractCard";
import { useBiomniStore } from "./store/useBiomniStore";

function CenterPane() {
  return (
    <ErrorBoundary>
      <section className="flex h-full min-w-0 flex-1 flex-col bg-slate-50">
        <WorkspaceHeader />
        <PlanApprovalCard />
        <ChatStream />
        <InputConsole />
      </section>
    </ErrorBoundary>
  );
}

function RightPane() {
  return (
    <ErrorBoundary>
      <aside className="flex h-full min-h-0 flex-col overflow-y-auto bg-white text-[14px] text-slate-600">
        <CurrentStatus />
        <ResearchContractCard />
        <PlanList />
        <ArtifactTree />
      </aside>
    </ErrorBoundary>
  );
}

function Dashboard() {
  const hydrateFromApi = useBiomniStore((state) => state.hydrateFromApi);
  const artifactPreview = useBiomniStore((state) => state.artifactPreview);
  const { user } = useAuth();

  useEffect(() => {
    if (user) void hydrateFromApi();
  }, [hydrateFromApi, user?.id]);

  return (
    <AppShell
      left={<LeftNavigation />}
      center={<CenterPane />}
      right={<RightPane />}
      preview={artifactPreview.kind !== 'empty' ? <ArtifactPreviewPane /> : undefined}
    />
  );
}

export default function App() {
  return (
    <AuthProvider>
      <AuthGate>
        <Dashboard />
      </AuthGate>
    </AuthProvider>
  );
}
