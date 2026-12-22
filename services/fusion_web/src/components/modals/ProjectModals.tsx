import { type FormEvent, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Package, Trash2, X } from 'lucide-react';
import { fusionClient } from '../../api/fusionClient';
import { useOmicsStore } from '../../store/useOmicsStore';
import { mapProject } from '../../store/storeHelpers';
import { useUiStore } from '../../store/uiStore';
import { useI18n } from '../../i18n';
import { useEscapeKey } from '../../lib/useEscapeKey';

export function ProjectModals() {
  const { t } = useI18n();
  const navigate = useNavigate();

  const projects = useOmicsStore((state) => state.projects);
  const activeProjectId = useOmicsStore((state) => state.activeProjectId);
  const switchProject = useOmicsStore((state) => state.switchProject);

  const createProjectOpen = useUiStore((state) => state.createProjectOpen);
  const setCreateProjectOpen = useUiStore((state) => state.setCreateProjectOpen);
  const projectSettingsId = useUiStore((state) => state.projectSettingsId);
  const setProjectSettingsId = useUiStore((state) => state.setProjectSettingsId);
  const setPackagesModalOpen = useUiStore((state) => state.setPackagesModalOpen);
  const openDialog = useUiStore((state) => state.openDialog);
  const pushToast = useUiStore((state) => state.pushToast);

  useEscapeKey(createProjectOpen, () => setCreateProjectOpen(false));
  useEscapeKey(Boolean(projectSettingsId), () => setProjectSettingsId(null));

  const targetProject = projectSettingsId
    ? projects.find((project) => project.id === projectSettingsId) ?? null
    : null;

  const [newName, setNewName] = useState('');
  const [newDesc, setNewDesc] = useState('');
  const [creating, setCreating] = useState(false);

  const [editName, setEditName] = useState('');
  const [editDesc, setEditDesc] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (createProjectOpen) {
      setNewName('');
      setNewDesc('');
    }
  }, [createProjectOpen]);

  useEffect(() => {
    if (targetProject) {
      setEditName(targetProject.title);
      setEditDesc(targetProject.description ?? '');
    }
  }, [targetProject]);

  const handleCreate = async (event: FormEvent) => {
    event.preventDefault();
    const cleanTitle = newName.trim();
    if (!cleanTitle) {
      pushToast(t('projectModalNameRequired'), 'error');
      return;
    }
    if (creating) return;
    setCreating(true);
    try {
      const createdRaw = await fusionClient.createProject(cleanTitle);
      const cleanDesc = newDesc.trim();
      const finalRaw = cleanDesc
        ? await fusionClient.updateProject(createdRaw.id, cleanTitle, cleanDesc).catch(() => createdRaw)
        : createdRaw;
      const mapped = mapProject(finalRaw);
      useOmicsStore.setState((state) => ({
        projects: [...state.projects.filter((item) => item.id !== mapped.id), mapped],
      }));
      await switchProject(mapped.id);
      setCreateProjectOpen(false);
      pushToast(t('projectModalCreateSuccess', { title: mapped.title }), 'success');
      navigate(`/app/projects/${mapped.id}`);
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      pushToast(t('projectModalCreateFailed', { message }), 'error');
    } finally {
      setCreating(false);
    }
  };

  const handleSave = async (event: FormEvent) => {
    event.preventDefault();
    if (!targetProject || saving) return;
    const cleanTitle = editName.trim();
    if (!cleanTitle) {
      pushToast(t('projectModalNameRequired'), 'error');
      return;
    }
    setSaving(true);
    try {
      const updated = mapProject(
        await fusionClient.updateProject(targetProject.id, cleanTitle, editDesc.trim()),
      );
      useOmicsStore.setState((state) => ({
        projects: state.projects.map((item) => (item.id === updated.id ? updated : item)),
      }));
      setProjectSettingsId(null);
      pushToast(t('projectModalSaveSuccess'), 'success');
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      pushToast(t('projectModalSaveFailed', { message }), 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleOpenPackages = async () => {
    if (!targetProject) return;
    if (activeProjectId !== targetProject.id) {
      await switchProject(targetProject.id);
    }
    setProjectSettingsId(null);
    setPackagesModalOpen(true);
  };

  const handleDelete = () => {
    if (!targetProject) return;
    const project = targetProject;
    openDialog({
      kind: 'confirm',
      title: t('projectModalDeleteBtn'),
      message: t('projectModalDeleteConfirm', { title: project.title }),
      confirmLabel: t('projectModalDeleteBtn'),
      destructive: true,
      onConfirm: () => {
        void (async () => {
          try {
            await fusionClient.deleteProject(project.id);
            const remaining = useOmicsStore
              .getState()
              .projects.filter((item) => item.id !== project.id);
            useOmicsStore.setState({ projects: remaining });
            setProjectSettingsId(null);
            pushToast(t('projectModalDeleteSuccess', { title: project.title }), 'info');
            if (activeProjectId === project.id && remaining[0]) {
              await switchProject(remaining[0].id);
              navigate(`/app/projects/${remaining[0].id}`);
            }
          } catch (error) {
            const message = error instanceof Error ? error.message : String(error);
            pushToast(t('projectModalDeleteFailed', { message }), 'error');
          }
        })();
      },
    });
  };

  return (
    <>
      {createProjectOpen ? (
        <div
          className="fixed inset-0 z-[100] flex items-center justify-center bg-black/35 p-4 backdrop-blur-[1px]"
          onClick={() => setCreateProjectOpen(false)}
        >
          <form
            role="dialog"
            aria-modal="true"
            aria-labelledby="create-project-title"
            onSubmit={(event) => void handleCreate(event)}
            onClick={(event) => event.stopPropagation()}
            className="w-full max-w-[440px] space-y-4 rounded-2xl border border-border bg-popover p-6 text-popover-foreground shadow-2xl"
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 id="create-project-title" className="font-serif text-[21px] leading-tight text-foreground">
                  {t('projectModalCreateTitle')}
                </h2>
                <p className="mt-1 text-[12.5px] text-muted-foreground">
                  {t('projectModalCreateSubtitle')}
                </p>
              </div>
              <button
                type="button"
                aria-label={t('close')}
                onClick={() => setCreateProjectOpen(false)}
                className="rounded-md p-1 text-muted-foreground transition hover:bg-sidebar-accent hover:text-foreground"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="space-y-3">
              <div>
                <label
                  htmlFor="create-project-name"
                  className="mb-1 block text-[12.5px] font-medium text-foreground"
                >
                  {t('projectModalNameLabel')}
                </label>
                <input
                  id="create-project-name"
                  autoFocus
                  value={newName}
                  onChange={(event) => setNewName(event.target.value)}
                  placeholder={t('projectModalNamePlaceholder')}
                  className="h-9 w-full rounded-lg border border-border/35 bg-background px-3 text-[13.5px] text-foreground placeholder:text-muted-foreground outline-none focus:border-border focus:ring-2 focus:ring-ring/30"
                />
              </div>
              <div>
                <label
                  htmlFor="create-project-desc"
                  className="mb-1 block text-[12.5px] font-medium text-foreground"
                >
                  {t('projectModalDescLabel')}
                </label>
                <textarea
                  id="create-project-desc"
                  value={newDesc}
                  onChange={(event) => setNewDesc(event.target.value)}
                  rows={3}
                  placeholder={t('projectModalDescPlaceholder')}
                  className="w-full resize-none rounded-lg border border-border/35 bg-background p-3 text-[13px] text-foreground placeholder:text-muted-foreground outline-none focus:border-border focus:ring-2 focus:ring-ring/30"
                />
              </div>
            </div>

            <div className="flex items-center justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setCreateProjectOpen(false)}
                className="rounded-lg border border-border/30 px-3.5 py-1.5 text-[13px] text-foreground transition hover:bg-sidebar-accent"
              >
                {t('cancel')}
              </button>
              <button
                type="submit"
                disabled={!newName.trim() || creating}
                className="rounded-lg border border-border bg-primary px-4 py-1.5 text-[13px] font-medium text-primary-foreground transition hover:brightness-95 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {creating ? t('projectModalCreating') : t('projectModalCreateBtn')}
              </button>
            </div>
          </form>
        </div>
      ) : null}

      {targetProject ? (
        <div
          className="fixed inset-0 z-[100] flex items-center justify-center bg-black/35 p-4 backdrop-blur-[1px]"
          onClick={() => setProjectSettingsId(null)}
        >
          <form
            role="dialog"
            aria-modal="true"
            aria-labelledby="project-settings-title"
            onSubmit={(event) => void handleSave(event)}
            onClick={(event) => event.stopPropagation()}
            className="w-full max-w-[490px] space-y-5 rounded-2xl border border-border bg-popover p-6 text-popover-foreground shadow-2xl"
          >
            <div className="flex items-start justify-between gap-3">
              <h2 id="project-settings-title" className="font-serif text-[21px] leading-tight text-foreground">
                {t('projectModalSettingsTitle')}
              </h2>
              <button
                type="button"
                aria-label={t('close')}
                onClick={() => setProjectSettingsId(null)}
                className="rounded-md p-1 text-muted-foreground transition hover:bg-sidebar-accent hover:text-foreground"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="space-y-3">
              <div>
                <label
                  htmlFor="edit-project-name"
                  className="mb-1 block text-[12.5px] font-medium text-foreground"
                >
                  {t('projectModalNameLabel')}
                </label>
                <input
                  id="edit-project-name"
                  value={editName}
                  onChange={(event) => setEditName(event.target.value)}
                  className="h-9 w-full rounded-lg border border-border/35 bg-background px-3 text-[13.5px] text-foreground outline-none focus:border-border focus:ring-2 focus:ring-ring/30"
                />
              </div>
              <div>
                <label
                  htmlFor="edit-project-desc"
                  className="mb-1 block text-[12.5px] font-medium text-foreground"
                >
                  {t('projectModalDescLabel')}
                </label>
                <textarea
                  id="edit-project-desc"
                  value={editDesc}
                  onChange={(event) => setEditDesc(event.target.value)}
                  rows={3}
                  placeholder={t('projectModalDescPlaceholder')}
                  className="w-full resize-none rounded-lg border border-border/35 bg-background p-3 text-[13px] text-foreground placeholder:text-muted-foreground outline-none focus:border-border focus:ring-2 focus:ring-ring/30"
                />
              </div>
              <button
                type="button"
                onClick={() => void handleOpenPackages()}
                className="flex w-full items-center justify-between rounded-xl border border-border/25 bg-sidebar/70 px-3.5 py-2.5 text-left text-[13px] text-foreground transition hover:border-border hover:bg-sidebar-accent"
              >
                <span className="flex items-center gap-2 font-medium">
                  <Package className="h-4 w-4 text-primary-text" />
                  {t('settingsManagePackages')}
                </span>
                <span className="font-mono text-[11px] text-muted-foreground">{t('commonOpen')}</span>
              </button>
            </div>

            <div className="rounded-xl border border-destructive/30 bg-destructive/5 p-3.5">
              <div className="text-[11px] font-mono uppercase tracking-wider text-destructive">
                {t('projectModalDangerZone')}
              </div>
              <div className="mt-1.5 flex items-center justify-between gap-3">
                <p className="text-[12px] leading-snug text-muted-foreground">
                  {t('projectModalDeleteDesc')}
                </p>
                <button
                  type="button"
                  onClick={handleDelete}
                  className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-destructive/40 px-2.5 py-1.5 text-[12px] font-medium text-destructive transition hover:bg-destructive hover:text-destructive-foreground"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  {t('projectModalDeleteBtn')}
                </button>
              </div>
            </div>

            <div className="flex items-center justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setProjectSettingsId(null)}
                className="rounded-lg border border-border/30 px-3.5 py-1.5 text-[13px] text-foreground transition hover:bg-sidebar-accent"
              >
                {t('cancel')}
              </button>
              <button
                type="submit"
                disabled={!editName.trim() || saving}
                className="rounded-lg border border-border bg-primary px-4 py-1.5 text-[13px] font-medium text-primary-foreground transition hover:brightness-95 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {saving ? t('projectModalSaving') : t('projectModalSaveBtn')}
              </button>
            </div>
          </form>
        </div>
      ) : null}
    </>
  );
}
