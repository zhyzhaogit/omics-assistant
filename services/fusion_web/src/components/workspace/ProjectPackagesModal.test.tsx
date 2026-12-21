import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import {
  ProjectPackagesModal,
  formatDiskBytes,
  validatePackageSpecs,
} from './ProjectPackagesModal';
import {
  type ApiProjectPackages,
  fusionClient,
} from '../../api/fusionClient';
import { useOmicsStore } from '../../store/useOmicsStore';

const originalState = useOmicsStore.getInitialState();

const samplePackages: ApiProjectPackages = {
  env_id: 'proj-alpha',
  python: {
    packages: [
      { name: 'lifelines', version: '0.30.0', requested: true },
      { name: 'autograd', version: '1.7.0', requested: false },
    ],
    requested: ['lifelines'],
    ready: true,
    generation: 2,
  },
  r: {
    packages: [{ name: 'pheatmap', version: '1.0.12', requested: true }],
    requested: ['pheatmap'],
    ready: true,
    generation: 1,
  },
  disk_bytes: 52_428_800, // 50 MB
  disk_limit_bytes: 2_147_483_648, // 2 GB
  updated_at: '2026-12-21T16:00:00Z',
};

describe('ProjectPackagesModal', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    useOmicsStore.setState({
      ...originalState,
      locale: 'en',
      activeProjectId: 'proj-alpha',
      projects: [{ id: 'proj-alpha', title: 'Alpha Cohort' }],
    });
  });

  afterEach(() => {
    cleanup();
    useOmicsStore.setState(originalState);
  });

  it('formats disk bytes and validates package specs cleanly', () => {
    expect(formatDiskBytes(0)).toBe('0 B');
    expect(formatDiskBytes(512)).toBe('512 B');
    expect(formatDiskBytes(52_428_800)).toBe('50.0 MB');
    expect(formatDiskBytes(2_147_483_648)).toBe('2.00 GB');

    expect(validatePackageSpecs('numpy>=1.20,<2.0, pandas[excel]', 'python')).toEqual({
      specs: ['numpy>=1.20,<2.0', 'pandas[excel]'],
      error: null,
    });
    expect(validatePackageSpecs('pheatmap\nDESeq2', 'r')).toEqual({
      specs: ['pheatmap', 'DESeq2'],
      error: null,
    });
    expect(validatePackageSpecs('   ', 'python').error?.key).toBe('pkgValidationEmpty');
    expect(validatePackageSpecs('--index-url https://evil.test', 'python').error?.key).toBe('pkgValidationFlag');
    expect(validatePackageSpecs('https://evil.test/pkg.whl', 'python').error?.key).toBe('pkgValidationUrl');
    expect(validatePackageSpecs('git+https://github.com/org/repo', 'python').error?.key).toBe('pkgValidationUrl');
    expect(validatePackageSpecs('pkg>=1.0', 'r').error?.key).toBe('pkgValidationInvalid');
    const twentyOne = Array.from({ length: 21 }, (_, idx) => `pkg${idx}`).join(', ');
    expect(validatePackageSpecs(twentyOne, 'python').error?.key).toBe('pkgValidationTooMany');
  });

  it('loads and displays Python & R packages with direct/transitive badges and disk bar', async () => {
    const getSpy = vi
      .spyOn(fusionClient, 'getProjectPackages')
      .mockResolvedValue(samplePackages);

    render(<ProjectPackagesModal open onClose={vi.fn()} />);

    await waitFor(() => expect(getSpy).toHaveBeenCalledWith('proj-alpha'));
    expect(screen.getByTestId('pkg-disk-usage')).toHaveTextContent('50.0 MB / 2.00 GB');
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '2');

    const pythonSection = screen.getByTestId('pkg-python-section');
    expect(pythonSection).toHaveTextContent('lifelines');
    expect(pythonSection).toHaveTextContent('0.30.0');
    expect(pythonSection).toHaveTextContent('Direct');
    expect(pythonSection).toHaveTextContent('autograd');
    expect(pythonSection).toHaveTextContent('Transitive');
    expect(pythonSection).toHaveTextContent('gen 2');

    const rSection = screen.getByTestId('pkg-r-section');
    expect(rSection).toHaveTextContent('pheatmap');
    expect(rSection).toHaveTextContent('1.0.12');
    expect(rSection).toHaveTextContent('gen 1');
  });

  it('handles missing activeProjectId gracefully', () => {
    const getSpy = vi.spyOn(fusionClient, 'getProjectPackages');
    useOmicsStore.setState({ activeProjectId: '' });

    render(<ProjectPackagesModal open onClose={vi.fn()} />);

    expect(getSpy).not.toHaveBeenCalled();
    expect(screen.getByText('Select or create a project to manage dependencies.')).toBeInTheDocument();
  });

  it('installs a package via SSE streaming, shows live logs incrementally, and refreshes package list', async () => {
    const getSpy = vi
      .spyOn(fusionClient, 'getProjectPackages')
      .mockResolvedValue(samplePackages);
    let resolveFinish!: () => void;
    const finishGate = new Promise<void>((resolve) => {
      resolveFinish = resolve;
    });
    const streamSpy = vi
      .spyOn(fusionClient, 'streamInstallProjectPackages')
      .mockImplementation(async (_projectId, _req, { onEvent }) => {
        onEvent({
          type: 'install_started',
          metadata: { env_id: 'proj-alpha', ecosystem: 'r', packages: ['DESeq2'], source: 'bioconductor' },
        });
        onEvent({ type: 'install_stdout', content: 'Downloading DESeq2 binary...\n' });
        await finishGate;
        onEvent({
          type: 'install_completed',
          metadata: {
            env_id: 'proj-alpha',
            ecosystem: 'r',
            ok: true,
            exit_code: 0,
            timed_out: false,
            error: null,
            requested: ['DESeq2'],
            installed: [{ name: 'DESeq2', version: '1.46.0', requested: true }],
            stdout: 'Successfully installed DESeq2 1.46.0',
            stderr: 'note: binary package downloaded from P3M',
            duration_seconds: 3.4,
            workers_recycled: 1,
            disk_bytes: 80_000_000,
          },
        });
      });

    render(<ProjectPackagesModal open onClose={vi.fn()} />);
    await waitFor(() => expect(getSpy).toHaveBeenCalledTimes(1));

    fireEvent.click(screen.getByTestId('pkg-eco-r'));
    fireEvent.change(screen.getByTestId('pkg-source-select'), {
      target: { value: 'bioconductor' },
    });
    fireEvent.change(screen.getByTestId('pkg-input'), {
      target: { value: 'DESeq2' },
    });
    fireEvent.click(screen.getByTestId('pkg-install-btn'));

    const liveOutput = await screen.findByTestId('pkg-live-log-output');
    expect(liveOutput).toHaveTextContent('Downloading DESeq2 binary...');
    expect(screen.getByTestId('pkg-live-log-panel')).toHaveTextContent('Streaming live output');

    resolveFinish();

    await waitFor(() =>
      expect(streamSpy).toHaveBeenCalledWith(
        'proj-alpha',
        {
          ecosystem: 'r',
          packages: ['DESeq2'],
          source: 'bioconductor',
        },
        expect.objectContaining({
          onEvent: expect.any(Function),
          signal: expect.any(AbortSignal),
        }),
      ),
    );

    const result = await screen.findByTestId('pkg-install-result');
    expect(result).toHaveTextContent('Installation succeeded');
    expect(result).toHaveTextContent('3.4s');
    expect(result).toHaveTextContent('1 worker(s) recycled');

    const logs = screen.getByTestId('pkg-install-logs');
    expect(logs).toHaveTextContent('Successfully installed DESeq2 1.46.0');
    expect(logs).toHaveTextContent('note: binary package downloaded from P3M');
    await waitFor(() => expect(getSpy).toHaveBeenCalledTimes(2));
  });

  it('displays failed install error with expanded stdout/stderr log output', async () => {
    vi.spyOn(fusionClient, 'getProjectPackages').mockResolvedValue(samplePackages);
    vi.spyOn(fusionClient, 'streamInstallProjectPackages').mockImplementation(
      async (_projectId, _req, { onEvent }) => {
        onEvent({
          type: 'install_completed',
          metadata: {
            env_id: 'proj-alpha',
            ecosystem: 'python',
            ok: false,
            exit_code: 1,
            timed_out: false,
            error: 'Package not found on PyPI',
            requested: ['no-such-pkg-xyz'],
            installed: [],
            stdout: 'Resolving dependencies...',
            stderr: 'ERROR: No matching distribution found for no-such-pkg-xyz',
            duration_seconds: 1.2,
            workers_recycled: 0,
            disk_bytes: 52_428_800,
          },
        });
      },
    );

    render(<ProjectPackagesModal open onClose={vi.fn()} />);
    await waitFor(() => expect(screen.getByTestId('pkg-input')).toBeInTheDocument());

    fireEvent.change(screen.getByTestId('pkg-input'), {
      target: { value: 'no-such-pkg-xyz' },
    });
    fireEvent.click(screen.getByTestId('pkg-install-btn'));

    const result = await screen.findByTestId('pkg-install-result');
    expect(result).toHaveTextContent('Installation failed');
    expect(result).toHaveTextContent('Package not found on PyPI');
    const logs = screen.getByTestId('pkg-install-logs');
    expect(logs).toHaveAttribute('open');
    expect(logs).toHaveTextContent('No matching distribution found');
  });

  it('rejects bad specs client-side without calling streamInstallProjectPackages', async () => {
    vi.spyOn(fusionClient, 'getProjectPackages').mockResolvedValue(samplePackages);
    const installSpy = vi.spyOn(fusionClient, 'streamInstallProjectPackages');

    render(<ProjectPackagesModal open onClose={vi.fn()} />);
    await waitFor(() => expect(screen.getByTestId('pkg-input')).toBeInTheDocument());

    fireEvent.change(screen.getByTestId('pkg-input'), {
      target: { value: 'https://example.com/bad.tar.gz' },
    });
    fireEvent.click(screen.getByTestId('pkg-install-btn'));
    expect(screen.getByTestId('pkg-validation-error')).toHaveTextContent('URLs and VCS links are not allowed');
    expect(installSpy).not.toHaveBeenCalled();

    fireEvent.change(screen.getByTestId('pkg-input'), {
      target: { value: '-e .' },
    });
    fireEvent.click(screen.getByTestId('pkg-install-btn'));
    expect(screen.getByTestId('pkg-validation-error')).toHaveTextContent('Option flags starting with "-"');
    expect(installSpy).not.toHaveBeenCalled();
  });

  it('resets overlay with in-modal confirmation (never window.confirm) and closes on Escape/backdrop', async () => {
    const confirmSpy = vi.spyOn(window, 'confirm');
    const getSpy = vi.spyOn(fusionClient, 'getProjectPackages').mockResolvedValue(samplePackages);
    const resetSpy = vi.spyOn(fusionClient, 'resetProjectPackages').mockResolvedValue({
      env_id: 'proj-alpha',
      ecosystem: 'python',
      cleared: true,
      workers_recycled: 1,
    });
    const onClose = vi.fn();

    render(<ProjectPackagesModal open onClose={onClose} />);
    await waitFor(() => expect(getSpy).toHaveBeenCalledTimes(1));

    fireEvent.click(screen.getByTestId('pkg-reset-python-btn'));
    expect(screen.getByTestId('pkg-reset-confirm')).toBeInTheDocument();
    expect(confirmSpy).not.toHaveBeenCalled();

    fireEvent.click(screen.getByTestId('pkg-reset-cancel-btn'));
    expect(screen.queryByTestId('pkg-reset-confirm')).not.toBeInTheDocument();
    expect(resetSpy).not.toHaveBeenCalled();

    fireEvent.click(screen.getByTestId('pkg-reset-python-btn'));
    fireEvent.click(screen.getByTestId('pkg-reset-confirm-btn'));

    await waitFor(() => expect(resetSpy).toHaveBeenCalledWith('proj-alpha', 'python'));
    expect(await screen.findByTestId('pkg-reset-notice')).toHaveTextContent('Cleared Python overlay');
    expect(confirmSpy).not.toHaveBeenCalled();

    fireEvent.keyDown(window, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByTestId('project-packages-modal'));
    expect(onClose).toHaveBeenCalledTimes(2);
  });
});
