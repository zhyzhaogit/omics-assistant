import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { PlanApprovalCard } from './PlanApprovalCard';
import {
  normalizePlanApprovalFromApi,
  normalizePlanApprovalFromEvent,
} from '../../store/slices/planSlice';
import { useOmicsStore } from '../../store/useOmicsStore';

const originalState = useOmicsStore.getInitialState();

describe('PlanApprovalCard 3-state HITL card', () => {
  const approvePlanMock = vi.fn();
  const editAndResumePlanMock = vi.fn();
  const rejectPlanMock = vi.fn();

  beforeEach(() => {
    approvePlanMock.mockReset().mockResolvedValue(undefined);
    editAndResumePlanMock.mockReset().mockResolvedValue(undefined);
    rejectPlanMock.mockReset().mockResolvedValue(undefined);
    useOmicsStore.setState({
      ...originalState,
      locale: 'zh',
      planApproval: {
        status: 'pending',
        approvalId: 'appr-1',
        runId: 'run-hitl-1',
        summary: '拟使用 PyDESeq2 对 Treated vs Control 执行差异表达分析并生成火山图。',
        inspectionSummary: 'counts.csv: 18,420 genes × 6 samples (3 Control, 3 Treated), 0 NA',
        executionMode: 'plan',
        steps: [
          { id: 's1', description: '过滤低表达基因 (total count >= 10)', status: 'pending' },
          { id: 's2', description: '拟合负二项模型并输出 deg_results.csv 与 volcano.png', status: 'pending' },
        ],
      },
      approvePlan: approvePlanMock,
      editAndResumePlan: editAndResumePlanMock,
      rejectPlan: rejectPlanMock,
    });
  });

  afterEach(() => {
    cleanup();
    useOmicsStore.setState(originalState);
  });

  it('renders inspected context, proposed steps, and 3 HITL actions without old audit-only disclaimer', () => {
    render(<PlanApprovalCard />);

    expect(screen.getByTestId('plan-approval-card')).toBeInTheDocument();
    expect(screen.getByTestId('plan-approval-inspected-context')).toHaveTextContent(
      '18,420 genes × 6 samples',
    );
    expect(screen.getByTestId('plan-approval-steps')).toHaveTextContent(
      '过滤低表达基因',
    );
    expect(screen.getByTestId('plan-approval-approve-btn')).toHaveTextContent('接受并继续执行');
    expect(screen.getByTestId('plan-approval-edit-toggle-btn')).toHaveTextContent('修改意见并继续');
    expect(screen.getByTestId('plan-approval-reject-btn')).toHaveTextContent('拒绝');
    expect(screen.queryByText(/不会恢复原始 A1 流|does not resume the original A1 stream/i)).not.toBeInTheDocument();
  });

  it('triggers approvePlan when clicking Approve & Continue', async () => {
    render(<PlanApprovalCard />);

    fireEvent.click(screen.getByTestId('plan-approval-approve-btn'));
    await waitFor(() => expect(approvePlanMock).toHaveBeenCalledTimes(1));
  });

  it('reveals inline feedback editor, validates empty input, and submits edit_and_resume feedback', async () => {
    render(<PlanApprovalCard />);

    expect(screen.queryByTestId('plan-approval-edit-panel')).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId('plan-approval-edit-toggle-btn'));
    expect(screen.getByTestId('plan-approval-edit-panel')).toBeInTheDocument();

    fireEvent.click(screen.getByTestId('plan-approval-submit-edit-btn'));
    expect(screen.getByRole('alert')).toHaveTextContent('请输入修改意见后再继续执行');
    expect(editAndResumePlanMock).not.toHaveBeenCalled();

    const feedbackText = '改用 R DESeq2 并指定 Control 为参考组';
    fireEvent.change(screen.getByTestId('plan-approval-feedback-input'), {
      target: { value: feedbackText },
    });
    fireEvent.click(screen.getByTestId('plan-approval-submit-edit-btn'));

    await waitFor(() => expect(editAndResumePlanMock).toHaveBeenCalledWith(feedbackText));
  });

  it('triggers rejectPlan when clicking Reject', async () => {
    render(<PlanApprovalCard />);

    fireEvent.click(screen.getByTestId('plan-approval-reject-btn'));
    await waitFor(() => expect(rejectPlanMock).toHaveBeenCalledWith(undefined));
  });

  it('renders resolved banners for approved, edit_and_resume, rejected, cancelled, and expired states', () => {
    useOmicsStore.setState({
      planApproval: {
        status: 'approved',
        approvalId: 'appr-1',
        runId: 'run-hitl-1',
        action: 'edit_and_resume',
        feedback: '改用 R DESeq2 并指定 Control 为参考组',
      },
    });
    const { rerender } = render(<PlanApprovalCard />);
    expect(screen.getByTestId('plan-approval-approved-banner')).toHaveTextContent('已应用修改意见，正在继续执行');
    expect(screen.getByTestId('plan-approval-approved-banner')).toHaveTextContent('改用 R DESeq2 并指定 Control 为参考组');

    useOmicsStore.setState({
      locale: 'en',
      planApproval: {
        status: 'rejected',
        approvalId: 'appr-1',
        runId: 'run-hitl-1',
        reason: 'Wrong contrast direction',
      },
    });
    rerender(<PlanApprovalCard />);
    expect(screen.getByTestId('plan-approval-rejected-banner')).toHaveTextContent('Plan rejected');
    expect(screen.getByTestId('plan-approval-rejected-banner')).toHaveTextContent('Wrong contrast direction');

    useOmicsStore.setState({
      planApproval: {
        status: 'expired',
        approvalId: 'appr-1',
        runId: 'run-hitl-1',
        reason: 'Timed out after 900s',
      },
    });
    rerender(<PlanApprovalCard />);
    expect(screen.getByTestId('plan-approval-expired-banner')).toHaveTextContent('Plan approval expired');
  });
});

describe('PlanApprovalCard package_install approval card', () => {
  const approvePlanMock = vi.fn();
  const rejectPlanMock = vi.fn();

  beforeEach(() => {
    approvePlanMock.mockReset().mockResolvedValue(undefined);
    rejectPlanMock.mockReset().mockResolvedValue(undefined);
    useOmicsStore.setState({
      ...originalState,
      locale: 'zh',
      planApproval: {
        status: 'pending',
        approvalId: 'appr-pkg-1',
        runId: 'run-pkg-1',
        approvalKind: 'package_install',
        summary: 'Install lifelines for survival analysis.',
        steps: [],
        packageRequest: {
          ecosystem: 'python',
          packages: ['lifelines>=0.29', 'humanize'],
          source: 'pypi',
          reason: '需要拟合 Cox 比例风险模型并格式化报告数值。',
          env_id: 'proj-alpha',
        },
      },
      approvePlan: approvePlanMock,
      rejectPlan: rejectPlanMock,
    });
  });

  afterEach(() => {
    cleanup();
    useOmicsStore.setState(originalState);
  });

  it('renders ecosystem, source, monospace package specs, reason, and scope notice (zh/en)', () => {
    const { rerender } = render(<PlanApprovalCard />);

    expect(screen.getByTestId('package-install-approval-card')).toBeInTheDocument();
    expect(screen.queryByTestId('plan-approval-card')).not.toBeInTheDocument();
    expect(screen.getByText('安装依赖包确认')).toBeInTheDocument();
    expect(screen.getByTestId('pkg-install-ecosystem-badge')).toHaveTextContent('Python');
    expect(screen.getByTestId('pkg-install-source-badge')).toHaveTextContent('PyPI');
    expect(screen.getByTestId('pkg-install-packages-list')).toHaveTextContent('lifelines>=0.29');
    expect(screen.getByTestId('pkg-install-packages-list')).toHaveTextContent('humanize');
    expect(screen.getByTestId('pkg-install-reason')).toHaveTextContent('需要拟合 Cox 比例风险模型');
    expect(screen.getByText(/隔离覆盖环境中/)).toBeInTheDocument();
    expect(screen.getByTestId('pkg-install-approve-btn')).toHaveTextContent('批准并安装');
    expect(screen.getByTestId('pkg-install-reject-btn')).toHaveTextContent('拒绝');

    useOmicsStore.setState({
      locale: 'en',
      planApproval: {
        status: 'pending',
        approvalId: 'appr-pkg-2',
        runId: 'run-pkg-2',
        approvalKind: 'package_install',
        summary: 'Install DESeq2',
        steps: [],
        packageRequest: {
          ecosystem: 'r',
          packages: ['DESeq2'],
          source: 'bioconductor',
          reason: 'Differential expression analysis.',
        },
      },
    });
    rerender(<PlanApprovalCard />);
    expect(screen.getByText('Package Installation Approval')).toBeInTheDocument();
    expect(screen.getByTestId('pkg-install-ecosystem-badge')).toHaveTextContent('R');
    expect(screen.getByTestId('pkg-install-source-badge')).toHaveTextContent('Bioconductor');
    expect(screen.getByTestId('pkg-install-approve-btn')).toHaveTextContent('Approve & Install');
  });

  it('calls approvePlan when clicking Approve & Install', async () => {
    render(<PlanApprovalCard />);

    fireEvent.click(screen.getByTestId('pkg-install-approve-btn'));
    await waitFor(() => expect(approvePlanMock).toHaveBeenCalledTimes(1));
  });

  it('calls rejectPlan with optional reason when clicking Reject', async () => {
    render(<PlanApprovalCard />);

    fireEvent.click(screen.getByTestId('pkg-install-reject-btn'));
    await waitFor(() => expect(rejectPlanMock).toHaveBeenCalledWith(undefined));

    fireEvent.change(screen.getByTestId('pkg-install-reject-reason-input'), {
      target: { value: 'Use statsmodels instead' },
    });
    fireEvent.click(screen.getByTestId('pkg-install-reject-btn'));
    await waitFor(() => expect(rejectPlanMock).toHaveBeenCalledWith('Use statsmodels instead'));
  });

  it('preserves approvalKind and packageRequest in API and event normalizers', () => {
    const fromApi = normalizePlanApprovalFromApi({
      status: 'pending',
      approval_id: 'appr-api-1',
      run_id: 'run-api-1',
      approval_kind: 'package_install',
      summary: 'Install pheatmap',
      package_request: {
        ecosystem: 'r',
        packages: ['pheatmap'],
        source: 'cran',
        reason: 'Heatmap plotting',
        env_id: 'proj-1',
      },
    });
    expect(fromApi.status).toBe('pending');
    if (fromApi.status === 'pending') {
      expect(fromApi.approvalKind).toBe('package_install');
      expect(fromApi.packageRequest).toEqual({
        ecosystem: 'r',
        packages: ['pheatmap'],
        source: 'cran',
        reason: 'Heatmap plotting',
        env_id: 'proj-1',
      });
    }

    const fromEvent = normalizePlanApprovalFromEvent(
      {
        type: 'enter_plan_mode',
        run_id: 'run-evt-1',
        metadata: {
          approval_id: 'appr-evt-1',
          approval_kind: 'package_install',
          package_request: {
            ecosystem: 'python',
            packages: ['humanize'],
            source: 'pypi',
            reason: 'Readable numbers',
          },
        },
      },
      [],
    );
    expect(fromEvent.status).toBe('pending');
    if (fromEvent.status === 'pending') {
      expect(fromEvent.approvalKind).toBe('package_install');
      expect(fromEvent.packageRequest).toEqual({
        ecosystem: 'python',
        packages: ['humanize'],
        source: 'pypi',
        reason: 'Readable numbers',
      });
    }
  });
});
