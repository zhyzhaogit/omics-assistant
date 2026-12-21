import { describe, it, expect, vi, beforeEach } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';
import {
  ChatStream,
  compactToolInvocationTraces,
  deriveActionTitle,
  extractCodeContent,
  extractArtifactFilenames,
} from './ChatStream';
import { reduceTraceEvents } from '../../store/reducers/traceReducer';
import { useOmicsStore } from '../../store/useOmicsStore';

describe('ChatStream Timeline Interleaving', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('renders a continuous timeline with interleaved assistant messages and collapsible trace blocks', () => {
    useOmicsStore.setState({
      messages: [
        {
          id: 'user-1',
          role: 'user',
          content: '请开始差异表达分析。',
          createdAt: '2026-09-08T20:00:00Z',
        },
        {
          id: 'asst-1',
          role: 'assistant',
          content: '第一步：准备模拟数据。',
          createdAt: '2026-09-08T20:00:05Z',
        },
        {
          id: 'asst-2',
          role: 'assistant',
          content: '第二步：模拟数据已完成，正在运行 DESeq2。',
          createdAt: '2026-09-08T20:00:15Z',
        },
        {
          id: 'asst-3',
          role: 'assistant',
          content: '分析全部完成！已生成结果 `de_results.csv`。',
          createdAt: '2026-09-08T20:00:25Z',
        },
      ],
      traces: [
        {
          id: 'trace-1',
          title: '生成模拟 counts 矩阵',
          status: 'completed',
          duration: '1.2s',
          details: 'counts.csv written with 1000 rows',
          createdAt: '2026-09-08T20:00:10Z', // Occurs after asst-1, before asst-2
          stepId: 'step-1',
        },
        {
          id: 'trace-2',
          title: '运行 PyDESeq2 计算',
          status: 'completed',
          duration: '4.5s',
          details: '12 significant DEGs found',
          createdAt: '2026-09-08T20:00:20Z', // Occurs after asst-2, before asst-3
          stepId: 'step-2',
        },
      ],
      focusedStepId: null,
    });

    const { container } = render(<ChatStream />);

    // 验证所有元素均在 DOM 中，并按照真实时间顺序交织出现
    const userEl = screen.getByText('请开始差异表达分析。');
    const msg1El = screen.getByText('第一步：准备模拟数据。');
    const trace1El = screen.getByText('生成模拟 counts 矩阵');
    const msg2El = screen.getByText('第二步：模拟数据已完成，正在运行 DESeq2。');
    const trace2El = screen.getByText('运行 PyDESeq2 计算');
    const msg3El = screen.getByText(/分析全部完成/);

    expect(userEl).toBeInTheDocument();
    expect(msg1El).toBeInTheDocument();
    expect(trace1El).toBeInTheDocument();
    expect(msg2El).toBeInTheDocument();
    expect(trace2El).toBeInTheDocument();
    expect(msg3El).toBeInTheDocument();

    // 验证相对 DOM 节点顺序：msg1 -> trace1 -> msg2 -> trace2 -> msg3
    const orderComparison1 = msg1El.compareDocumentPosition(trace1El);
    expect(orderComparison1 & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    const orderComparison2 = trace1El.compareDocumentPosition(msg2El);
    expect(orderComparison2 & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    const orderComparison3 = msg2El.compareDocumentPosition(trace2El);
    expect(orderComparison3 & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    const orderComparison4 = trace2El.compareDocumentPosition(msg3El);
    expect(orderComparison4 & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    // 验证默认折叠：详情文本不可见
    expect(screen.queryByText('counts.csv written with 1000 rows')).not.toBeInTheDocument();
    expect(screen.queryByText('12 significant DEGs found')).not.toBeInTheDocument();

    // 验证可单独展开某一个折叠块：只点击 trace1
    fireEvent.click(trace1El);
    expect(screen.getByText('counts.csv written with 1000 rows')).toBeInTheDocument();
    // trace2 依然保持折叠！
    expect(screen.queryByText('12 significant DEGs found')).not.toBeInTheDocument();

    // 点击 trace2 展开 trace2
    fireEvent.click(trace2El);
    expect(screen.getByText('12 significant DEGs found')).toBeInTheDocument();
  });

  describe('extractCodeContent', () => {
    it('extracts code from XML execute tags', () => {
      const xml = '<execute>\nimport pandas as pd\ndf = pd.read_csv("data.csv")\n</execute>';
      expect(extractCodeContent(xml)).toBe('import pandas as pd\ndf = pd.read_csv("data.csv")');
    });

    it('extracts code from JSON arguments payload', () => {
      const json = JSON.stringify({ code: 'import numpy as np\nprint("hello")' });
      expect(extractCodeContent(json)).toBe('import numpy as np\nprint("hello")');
    });

    it('handles raw code scripts directly', () => {
      const script = 'print("raw python code")';
      expect(extractCodeContent(script)).toBe('print("raw python code")');
    });
  });

  describe('extractArtifactFilenames', () => {
    it('extracts valid artifact filenames and filters out code and config files', () => {
      const text = 'Saved plot to results/volcano_plot.png and expression matrix to data/counts.csv and model.rds. Also referenced index.ts and package.json.';
      const artifacts = extractArtifactFilenames(text);
      expect(artifacts).toContain('volcano_plot.png');
      expect(artifacts).toContain('counts.csv');
      expect(artifacts).toContain('model.rds');
      expect(artifacts).not.toContain('index.ts');
      expect(artifacts).not.toContain('package.json');
    });
  });

  describe('deriveActionTitle', () => {
    it('prioritizes associated plan step title', () => {
      const planSteps = [
        { id: 'todo-1', description: '生成模拟 Bulk RNA-seq 表达矩阵' },
      ];
      const title = deriveActionTitle(
        { stepId: 'todo-1', rawContent: '# Step 1: code here' },
        planSteps
      );
      expect(title).toBe('生成模拟 Bulk RNA-seq 表达矩阵');
    });

    it('extracts leading code comment when no plan step matches', () => {
      const code = '# 1. 模拟 1000 个基因在 6 个样本中的 Count 表达矩阵\nimport numpy as np';
      const title = deriveActionTitle({ rawContent: code });
      expect(title).toBe('1. 模拟 1000 个基因在 6 个样本中的 Count 表达矩阵');
    });

    it('identifies PyDESeq2 differential expression via bioinformatics heuristics', () => {
      const code = 'from pydeseq2.dds import DeseqDataSet\nfrom pydeseq2.ds import DeseqStats\ndds = DeseqDataSet(...)';
      const title = deriveActionTitle({ rawContent: code });
      expect(title).toBe('差异表达分析：运行 PyDESeq2 负二项模型拟合');
    });

    it('identifies Volcano plot via bioinformatics heuristics', () => {
      const code = 'import matplotlib.pyplot as plt\nplt.scatter(log2fc, -np.log10(pvalue))\nplt.savefig("volcano_plot.png")';
      const title = deriveActionTitle({ rawContent: code });
      expect(title).toBe('绘制差异表达火山图 (Volcano Plot)');
    });

    it('falls back cleanly to tool language without technical protocol terms', () => {
      const title = deriveActionTitle({ toolName: 'execute_python' });
      expect(title).toBe('Python 数据计算与建模');
    });
  });

  describe('Initial State & Loading Handling', () => {
    it('renders conversation loading skeleton during initial load without flashing quick start', () => {
      useOmicsStore.setState({
        messages: [],
        traces: [],
        isLoading: true,
        sessions: [],
        hasSeenOnboarding: false,
      });
      render(<ChatStream />);
      expect(screen.getByTestId('chat-loading-skeleton')).toBeInTheDocument();
      expect(screen.getByText('正在加载对话记录…')).toBeInTheDocument();
      expect(screen.queryByTestId('onboarding-guide')).not.toBeInTheDocument();
    });

    it('renders clean empty workspace state when customer has seen onboarding', () => {
      useOmicsStore.setState({
        messages: [],
        traces: [],
        isLoading: false,
        sessions: [],
        hasSeenOnboarding: true,
      });
      render(<ChatStream />);
      expect(screen.getByTestId('empty-workspace-state')).toBeInTheDocument();
      expect(screen.getByText('开始新的生物信息分析')).toBeInTheDocument();
      expect(screen.queryByTestId('onboarding-guide')).not.toBeInTheDocument();
    });

    it('renders onboarding guide for brand new customer with 0 sessions', () => {
      useOmicsStore.setState({
        messages: [],
        traces: [],
        isLoading: false,
        sessions: [],
        hasSeenOnboarding: false,
      });
      render(<ChatStream />);
      expect(screen.getByTestId('onboarding-guide')).toBeInTheDocument();
      expect(screen.queryByTestId('empty-workspace-state')).not.toBeInTheDocument();
    });
  });

  describe('P1-3 Turn-Grouped Traces, Concurrency Isolation, Jump-to-Step & Durable Stop Proof', () => {
    it('isolates parallel tool_call_id calls in the same runId without clobbering code, stdout, or duration', () => {
      const rawTraces = reduceTraceEvents([
        {
          event: {
            type: 'tool_call_started',
            run_id: 'run-par',
            content: '# Python QC step\nimport pandas as pd\nprint("py ok")',
            metadata: { tool_name: 'execute_python', language: 'python', tool_call_id: 'call-py', step_id: 'step-py' },
            timestamp: '2026-09-08T10:00:00.000Z',
          },
          createdAt: '2026-09-08T10:00:00.000Z',
        },
        {
          event: {
            type: 'tool_call_started',
            run_id: 'run-par',
            content: '# R DESeq2 step\nlibrary(DESeq2)\ncat("r ok")',
            metadata: { tool_name: 'execute_r', language: 'r', tool_call_id: 'call-r', step_id: 'step-r' },
            timestamp: '2026-09-08T10:00:01.000Z',
          },
          createdAt: '2026-09-08T10:00:01.000Z',
        },
        {
          event: {
            type: 'tool_result',
            run_id: 'run-par',
            content: 'Saved deg_r.csv',
            metadata: { tool_name: 'execute_r', tool_call_id: 'call-r', step_id: 'step-r', ok: true },
            timestamp: '2026-09-08T10:00:04.000Z',
          },
          createdAt: '2026-09-08T10:00:04.000Z',
        },
        {
          event: {
            type: 'tool_result',
            run_id: 'run-par',
            content: 'Saved qc_py.png',
            metadata: { tool_name: 'execute_python', tool_call_id: 'call-py', step_id: 'step-py', ok: true },
            timestamp: '2026-09-08T10:00:06.000Z',
          },
          createdAt: '2026-09-08T10:00:06.000Z',
        },
      ]);

      const compacted = compactToolInvocationTraces(rawTraces, undefined, (k) => k);
      expect(compacted).toHaveLength(2);
      expect(compacted[0].title).toBe('Python QC step');
      expect(compacted[0].durationMs).toBe(6000);
      expect(compacted[0].duration).toBe('6.0s');
      expect(compacted[0].artifactNames).toContain('qc_py.png');
      expect(compacted[0].artifactNames).not.toContain('deg_r.csv');

      expect(compacted[1].title).toBe('R DESeq2 step');
      expect(compacted[1].durationMs).toBe(3000);
      expect(compacted[1].duration).toBe('3.0s');
      expect(compacted[1].artifactNames).toContain('deg_r.csv');
      expect(compacted[1].artifactNames).not.toContain('qc_py.png');
    });

    it('collapses consecutive completed traces into a single turn summary card by default and expands on click', () => {
      useOmicsStore.setState({
        locale: 'zh',
        messages: [
          { id: 'u1', role: 'user', content: '运行全套分析', createdAt: '2026-09-08T10:00:00Z' },
          { id: 'a1', role: 'assistant', content: '全部分析完成。', createdAt: '2026-09-08T10:01:00Z' },
        ],
        traces: [
          {
            id: 't1',
            title: '读取表达矩阵',
            status: 'completed',
            duration: '2.0s',
            durationMs: 2000,
            language: 'python',
            artifactNames: ['qc_summary.csv'],
            details: 'step 1 detail',
            createdAt: '2026-09-08T10:00:05Z',
            stepId: 'step-1',
          },
          {
            id: 't2',
            title: '拟合 DESeq2 模型',
            status: 'completed',
            duration: '40s',
            durationMs: 40_000,
            language: 'r',
            artifactNames: ['deseq2_results.csv', 'volcano.png'],
            details: 'step 2 detail',
            createdAt: '2026-09-08T10:00:10Z',
            stepId: 'step-2',
          },
        ],
        focusedStepId: null,
      });

      render(<ChatStream />);

      const group = screen.getByTestId('turn-trace-group');
      expect(group).toHaveAttribute('data-expanded', 'false');
      expect(group).toHaveTextContent('已完成 2 步');
      expect(group).toHaveTextContent('Python ×1 / R ×1');
      expect(group).toHaveTextContent('耗时 42s');
      expect(group).toHaveTextContent('产出 3 文件');

      // Individual step titles hidden while collapsed
      expect(screen.queryByText('读取表达矩阵')).not.toBeInTheDocument();

      // Clicking summary expands the group
      fireEvent.click(screen.getByTestId('turn-trace-group-toggle'));
      expect(group).toHaveAttribute('data-expanded', 'true');
      expect(screen.getByText('读取表达矩阵')).toBeInTheDocument();
      expect(screen.getByText('拟合 DESeq2 模型')).toBeInTheDocument();
    });

    it('auto-expands a turn group and step when a step is running or failed', () => {
      useOmicsStore.setState({
        locale: 'zh',
        messages: [
          { id: 'u1', role: 'user', content: '运行分析', createdAt: '2026-09-08T10:00:00Z' },
        ],
        traces: [
          {
            id: 't-ok',
            title: '加载数据',
            status: 'completed',
            duration: '1.0s',
            durationMs: 1000,
            language: 'python',
            details: 'loaded ok',
            createdAt: '2026-09-08T10:00:02Z',
            stepId: 's-ok',
          },
          {
            id: 't-fail',
            title: '运行 R 脚本',
            status: 'failed',
            duration: '3.2s',
            durationMs: 3200,
            language: 'r',
            details: 'Error: DESeq2 package missing',
            createdAt: '2026-09-08T10:00:05Z',
            stepId: 's-fail',
          },
        ],
        focusedStepId: null,
      });

      render(<ChatStream />);

      const group = screen.getByTestId('turn-trace-group');
      expect(group).toHaveAttribute('data-expanded', 'true');
      expect(screen.getByText('运行 R 脚本')).toBeInTheDocument();
      // Failed step content is auto-expanded!
      expect(screen.getByText('Error: DESeq2 package missing')).toBeInTheDocument();
    });

    it('auto-expands a collapsed turn group and scrolls to the target step when focusedStepId is set', () => {
      const scrollSpy = vi.fn();
      Element.prototype.scrollIntoView = scrollSpy;

      useOmicsStore.setState({
        locale: 'zh',
        messages: [
          { id: 'u1', role: 'user', content: '画火山图', createdAt: '2026-09-08T10:00:00Z' },
          { id: 'a1', role: 'assistant', content: '完成。', createdAt: '2026-09-08T10:00:30Z' },
        ],
        traces: [
          {
            id: 't-1',
            title: '统计检验',
            status: 'completed',
            duration: '2.0s',
            durationMs: 2000,
            language: 'python',
            details: 'stats detail',
            createdAt: '2026-09-08T10:00:05Z',
            stepId: 'step-stats',
          },
          {
            id: 't-2',
            title: '导出火山图',
            status: 'completed',
            duration: '1.5s',
            durationMs: 1500,
            language: 'python',
            artifactNames: ['volcano.png'],
            details: 'saved volcano.png successfully',
            createdAt: '2026-09-08T10:00:10Z',
            stepId: 'step-plot',
          },
        ],
        focusedStepId: 'step-plot',
      });

      render(<ChatStream />);

      expect(screen.getByTestId('turn-trace-group')).toHaveAttribute('data-expanded', 'true');
      expect(screen.getByText('导出火山图')).toBeInTheDocument();
      expect(screen.getByText('saved volcano.png successfully')).toBeInTheDocument();
      expect(scrollSpy).toHaveBeenCalled();
    });

    it('renders Durable Stop Proof receipt prominently when a run is cancelled', () => {
      useOmicsStore.setState({
        locale: 'zh',
        messages: [
          { id: 'u1', role: 'user', content: '长耗时任务', createdAt: '2026-09-08T10:00:00Z' },
        ],
        traces: [
          {
            id: 't-stop',
            title: '运行已安全终止',
            status: 'failed',
            duration: '—',
            details: 'Cancelled by user.',
            eventType: 'run_cancelled',
            runId: 'run-cancel-42',
            createdAt: '2026-09-08T10:00:12Z',
            stopProof: {
              runId: 'run-cancel-42',
              cancelledBy: 'user',
              accepted: true,
              terminated: true,
              namespaceReset: true,
              summary: 'Run cancelled by user.',
            },
          },
        ],
        focusedStepId: null,
      });

      render(<ChatStream />);

      const card = screen.getByTestId('durable-stop-proof-card');
      expect(card).toBeInTheDocument();
      expect(card).toHaveTextContent('持久停止证明');
      expect(card).toHaveTextContent('进程组已确认终止');
      expect(card).toHaveTextContent('Python 命名空间已重置');
    });

    it('jumps from focusStepForArtifact to a compacted multi-event trace even when step_id is absent (default A1 flow)', () => {
      const scrollSpy = vi.fn();
      Element.prototype.scrollIntoView = scrollSpy;

      // Build realistic A1 event sequence with NO step_id across two invocations in one turn
      const rawTraces = reduceTraceEvents([
        {
          event: {
            type: 'tool_call_started',
            run_id: 'run-a1',
            content: '# Load counts matrix\nimport pandas as pd\ndf = pd.read_csv("counts.csv")',
            metadata: { tool_name: 'execute_python', language: 'python', action_id: 'act-1' },
            timestamp: '2026-09-08T10:00:01.000Z',
          },
          createdAt: '2026-09-08T10:00:01.000Z',
        },
        {
          event: {
            type: 'execution_completed',
            run_id: 'run-a1',
            metadata: { action_id: 'act-1', ok: true, exit_code: 0 },
            timestamp: '2026-09-08T10:00:03.000Z',
          },
          createdAt: '2026-09-08T10:00:03.000Z',
        },
        {
          event: {
            type: 'tool_call_started',
            run_id: 'run-a1',
            content: '# Plot volcano figure\nimport matplotlib.pyplot as plt\nplt.savefig("volcano_deg.png")',
            metadata: { tool_name: 'execute_python', language: 'python', action_id: 'act-2' },
            timestamp: '2026-09-08T10:00:05.000Z',
          },
          createdAt: '2026-09-08T10:00:05.000Z',
        },
        {
          event: {
            type: 'execution_stdout',
            run_id: 'run-a1',
            content: 'Wrote volcano_deg.png',
            metadata: { action_id: 'act-2' },
            timestamp: '2026-09-08T10:00:06.000Z',
          },
          createdAt: '2026-09-08T10:00:06.000Z',
        },
        {
          event: {
            type: 'execution_completed',
            run_id: 'run-a1',
            metadata: { action_id: 'act-2', ok: true, exit_code: 0 },
            timestamp: '2026-09-08T10:00:08.000Z',
          },
          createdAt: '2026-09-08T10:00:08.000Z',
        },
        {
          event: {
            type: 'artifact_created',
            run_id: 'run-a1',
            content: 'volcano_deg.png',
            metadata: { action_id: 'act-2', filename: 'volcano_deg.png', path: '.artifacts/run-a1/abc123/volcano_deg.png' },
            timestamp: '2026-09-08T10:00:09.000Z',
          },
          createdAt: '2026-09-08T10:00:09.000Z',
        },
      ]);

      useOmicsStore.setState({
        locale: 'zh',
        messages: [
          { id: 'u1', role: 'user', content: '生成火山图', createdAt: '2026-09-08T10:00:00Z' },
          { id: 'a1', role: 'assistant', content: '已生成 volcano_deg.png', createdAt: '2026-09-08T10:00:12Z' },
        ],
        traces: rawTraces,
        focusedStepId: null,
      });

      const { rerender } = render(<ChatStream />);

      // Initially the 2-step turn group is collapsed
      expect(screen.getByTestId('turn-trace-group')).toHaveAttribute('data-expanded', 'false');

      // Locate generating step via store action with NO step_id anywhere
      const matchedId = useOmicsStore.getState().focusStepForArtifact({
        id: 'art-volcano',
        filename: 'volcano_deg.png',
        path: '.artifacts/run-a1/abc123/volcano_deg.png',
      });
      expect(matchedId).toBeTruthy();

      rerender(<ChatStream />);

      expect(screen.getByTestId('turn-trace-group')).toHaveAttribute('data-expanded', 'true');
      const plotTitle = screen.getByText('Plot volcano figure');
      const focusedItem = plotTitle.closest('[data-focused="true"]');
      expect(focusedItem).not.toBeNull();
      expect(screen.getByText('Wrote volcano_deg.png')).toBeInTheDocument();
      expect(scrollSpy).toHaveBeenCalled();

      // Also verify focusing directly on an absorbed child trace ID (e.g. artifact_created) still matches via sourceTraceIds
      const artifactTrace = rawTraces.find((tr) => tr.eventType === 'artifact_created');
      expect(artifactTrace).toBeDefined();
      useOmicsStore.getState().setFocusedStepId(artifactTrace!.id);
      rerender(<ChatStream />);
      expect(screen.getByText('Plot volcano figure').closest('[data-focused="true"]')).not.toBeNull();
    });
  });

  describe('Phase 3 Tweak-Rerun, Failed Retry, and Conditional Governance Banner', () => {
    it('prefills composer on user hover tweak-rerun and retries failed trace turns linearly', () => {
      const originalPrefill = useOmicsStore.getState().prefillComposer;
      const originalRetry = useOmicsStore.getState().retryMessage;
      const prefillComposer = vi.fn();
      const retryMessage = vi.fn().mockResolvedValue(undefined);

      useOmicsStore.setState({
        locale: 'zh',
        isStreaming: false,
        governance: null,
        prefillComposer,
        retryMessage,
        messages: [
          {
            id: 'u-deg',
            role: 'user',
            content: '请用 padj < 0.05 运行 DESeq2 并绘制火山图',
            createdAt: '2026-12-08T10:00:00Z',
          },
        ],
        traces: [
          {
            id: 'tr-1',
            title: '加载表达矩阵',
            status: 'completed',
            duration: '0.8s',
            details: 'Loaded counts.csv',
            createdAt: '2026-12-08T10:00:02Z',
          },
          {
            id: 'tr-2',
            title: '执行 DESeq2 差异分析',
            status: 'failed',
            duration: '1.5s',
            details: 'RuntimeError: low replicate count',
            createdAt: '2026-12-08T10:00:04Z',
          },
        ],
      });

      try {
        const { rerender } = render(<ChatStream />);

        // No governance banner when governance is null
        expect(screen.queryByTestId('governance-caveat-banner')).not.toBeInTheDocument();

        // Hover tweak-rerun button calls prefillComposer with user prompt
        const tweakBtn = screen.getByTestId('tweak-rerun-button');
        expect(tweakBtn).toHaveTextContent('微调重跑');
        fireEvent.click(tweakBtn);
        expect(prefillComposer).toHaveBeenCalledWith('请用 padj < 0.05 运行 DESeq2 并绘制火山图');

        // Failed trace group header retry + failed trace card retry both call retryMessage
        const groupRetryBtn = screen.getByTestId('turn-retry-button');
        expect(groupRetryBtn).toHaveTextContent('重新运行');
        fireEvent.click(groupRetryBtn);
        expect(retryMessage).toHaveBeenCalledWith('请用 padj < 0.05 运行 DESeq2 并绘制火山图');

        const traceRetryBtn = screen.getByTestId('trace-retry-button');
        fireEvent.click(traceRetryBtn);
        expect(retryMessage).toHaveBeenCalledTimes(2);

        // Retry buttons are disabled while streaming
        act(() => {
          useOmicsStore.setState({ isStreaming: true });
        });
        rerender(<ChatStream />);
        expect(screen.getByTestId('turn-retry-button')).toBeDisabled();
        expect(screen.getByTestId('trace-retry-button')).toBeDisabled();

        // Governance caveat banner renders cleanly when governance flags caveats
        act(() => {
          useOmicsStore.setState({
            governance: {
              analysis_run_id: 'run-gov-chat',
              contract: { primary_question: 'DEG' },
              manifest: null,
              validation_results: [
                {
                  gate_type: 'statistical',
                  check_name: 'biological_replication',
                  passed: false,
                  severity: 'WARN',
                  message: 'Sample size underpowered',
                },
              ],
              claims: [],
            },
          });
        });
        rerender(<ChatStream />);
        expect(screen.getByTestId('governance-caveat-banner')).toHaveTextContent('Sample size underpowered');
      } finally {
        act(() => {
          useOmicsStore.setState({
            prefillComposer: originalPrefill,
            retryMessage: originalRetry,
            isStreaming: false,
            governance: null,
          });
        });
      }
    });
  });

  it('settles an unfinished trace when the owning run is terminal without an assistant reply', () => {
    useOmicsStore.setState({
      locale: 'zh',
      isStreaming: false,
      activeRunId: null,
      runs: [
        { id: 'run-cancelled', status: 'failed', rawStatus: 'cancelled', startedAt: '2026-12-16T10:00:00Z' },
      ],
      messages: [
        { id: 'u-cancelled', role: 'user', content: '运行分析', createdAt: '2026-12-16T10:00:00Z' },
      ],
      traces: [
        {
          id: 'trace-cancelled',
          runId: 'run-cancelled',
          title: '下载队列数据',
          status: 'in_progress',
          eventType: 'execution_started',
          duration: '—',
          details: '等待下载',
          createdAt: '2026-12-16T10:00:05Z',
        },
      ],
    });

    const { container } = render(<ChatStream />);

    const cancelledStep = container.querySelector('[data-terminal-outcome="cancelled"]');
    expect(cancelledStep).toBeInTheDocument();
    expect(cancelledStep).not.toHaveTextContent('执行中');
    expect(screen.getByText('随运行终止')).toBeInTheDocument();
    fireEvent.click(cancelledStep!.querySelector('button')!);
    expect(screen.getByText('该步骤随运行一同终止，未完成。')).toBeInTheDocument();
  });

  it('keeps retry available for a real failed step beside a cancelled unfinished step', () => {
    const retryMessage = vi.fn().mockResolvedValue(undefined);
    useOmicsStore.setState({
      locale: 'zh',
      isStreaming: false,
      activeRunId: null,
      retryMessage,
      runs: [
        { id: 'run-mixed', status: 'failed', rawStatus: 'cancelled', startedAt: '2026-12-16T10:00:00Z' },
      ],
      messages: [
        { id: 'u-mixed', role: 'user', content: '运行分析', createdAt: '2026-12-16T10:00:00Z' },
      ],
      traces: [
        {
          id: 'trace-cancelled-mixed',
          runId: 'run-mixed',
          title: '下载队列数据',
          status: 'in_progress',
          eventType: 'tool_call_started',
          duration: '—',
          details: '等待下载',
          createdAt: '2026-12-16T10:00:05Z',
        },
        {
          id: 'trace-failed-mixed',
          runId: 'run-mixed',
          title: '校验数据',
          status: 'failed',
          eventType: 'execution_completed',
          duration: '1s',
          details: 'ValueError: invalid input',
          metadata: { retryable: true },
          createdAt: '2026-12-16T10:00:06Z',
        },
      ],
    });

    render(<ChatStream />);

    expect(screen.getByTestId('turn-trace-group')).toHaveTextContent('执行失败');
    expect(screen.getByText('随运行终止')).toBeInTheDocument();
    const retryButton = screen.getByTestId('turn-retry-button');
    expect(retryButton).toBeEnabled();
    fireEvent.click(retryButton);
    expect(retryMessage).toHaveBeenCalledWith('运行分析');
  });

  describe('Trace stderr preservation, self-heal UX, and centered scroll-to-bottom', () => {
    it('preserves both stdout and stderr separately on compacted failed traces without duplication', () => {
      const rawTraces = reduceTraceEvents([
        {
          event: {
            type: 'tool_call_started',
            run_id: 'run-err',
            content: '# Fit model\nprint("Loaded counts")\ndf.missing_method()',
            metadata: { tool_name: 'execute_python', language: 'python', action_id: 'act-err' },
            timestamp: '2026-12-08T10:00:01.000Z',
          },
          createdAt: '2026-12-08T10:00:01.000Z',
        },
        {
          event: {
            type: 'execution_stdout',
            run_id: 'run-err',
            content: 'Loaded counts\n',
            metadata: { action_id: 'act-err', stream: 'stdout' },
            timestamp: '2026-12-08T10:00:02.000Z',
          },
          createdAt: '2026-12-08T10:00:02.000Z',
        },
        {
          event: {
            type: 'execution_stderr',
            run_id: 'run-err',
            content: "AttributeError: 'DataFrame' object has no attribute 'missing_method'\n",
            metadata: { action_id: 'act-err', stream: 'stderr' },
            timestamp: '2026-12-08T10:00:02.500Z',
          },
          createdAt: '2026-12-08T10:00:02.500Z',
        },
        {
          event: {
            type: 'execution_completed',
            run_id: 'run-err',
            metadata: { action_id: 'act-err', ok: false, exit_code: 1 },
            timestamp: '2026-12-08T10:00:03.000Z',
          },
          createdAt: '2026-12-08T10:00:03.000Z',
        },
        {
          event: {
            type: 'tool_result',
            run_id: 'run-err',
            content: 'Loaded counts\n',
            metadata: {
              action_id: 'act-err',
              tool_name: 'executor',
              stderr: "AttributeError: 'DataFrame' object has no attribute 'missing_method'\n",
              ok: false,
              exit_code: 1,
            },
            timestamp: '2026-12-08T10:00:03.100Z',
          },
          createdAt: '2026-12-08T10:00:03.100Z',
        },
      ]);

      const compacted = compactToolInvocationTraces(rawTraces, undefined, (k) => k);
      expect(compacted).toHaveLength(1);
      expect(compacted[0].status).toBe('failed');
      expect(compacted[0].stdout).toBe('Loaded counts\n');
      expect(compacted[0].stderr).toBe(
        "AttributeError: 'DataFrame' object has no attribute 'missing_method'\n",
      );
    });

    it('keeps self-healed turns collapsed by default with calm summary and no retry banner', () => {
      useOmicsStore.setState({
        locale: 'zh',
        isStreaming: false,
        messages: [
          { id: 'u-heal', role: 'user', content: '运行 DESeq2', createdAt: '2026-12-08T10:00:00Z' },
          { id: 'a-heal', role: 'assistant', content: '差异表达分析已完成。', createdAt: '2026-12-08T10:00:20Z' },
        ],
        traces: [
          {
            id: 't-fail-healed',
            title: '首次拟合（参数报错）',
            status: 'failed',
            duration: '1.2s',
            durationMs: 1200,
            language: 'python',
            code: 'print("Loading")\ndds.bad()',
            stdout: 'Loading',
            stderr: 'AttributeError: bad',
            details: 'AttributeError: bad',
            createdAt: '2026-12-08T10:00:02Z',
          },
          {
            id: 't-ok-healed',
            title: '修正 API 并重新拟合',
            status: 'completed',
            duration: '3.0s',
            durationMs: 3000,
            language: 'python',
            code: 'dds.deseq2()',
            stdout: 'Completed 12 DEGs',
            details: 'Completed 12 DEGs',
            createdAt: '2026-12-08T10:00:08Z',
          },
        ],
        focusedStepId: null,
      });

      render(<ChatStream />);

      // Group is collapsed by default with calm completed summary + self-heal count
      const group = screen.getByTestId('turn-trace-group');
      expect(group).toHaveAttribute('data-expanded', 'false');
      expect(group).toHaveAttribute('data-recovered', 'true');
      expect(group).toHaveTextContent('已完成 2 步');
      expect(group).toHaveTextContent('自动重试 1 次');
      expect(group).not.toHaveTextContent('失败');
      expect(screen.queryByTestId('turn-retry-button')).not.toBeInTheDocument();

      // Manually expanding the group reveals the failed step with amber recovered badge, still collapsed itself (not auto-expanded)
      fireEvent.click(screen.getByTestId('turn-trace-group-toggle'));
      expect(group).toHaveAttribute('data-expanded', 'true');
      expect(screen.getByTestId('trace-recovered-badge')).toHaveTextContent('已自动恢复');
      expect(screen.queryByTestId('trace-retry-button')).not.toBeInTheDocument();
      // Step content was NOT auto-expanded
      expect(screen.queryByTestId('trace-stderr-block')).not.toBeInTheDocument();

      // Manually expanding the recovered failed step shows concise outcome summary, with raw logs opt-in and no retry banner
      fireEvent.click(screen.getByText('首次拟合（参数报错）'));
      expect(screen.getByTestId('trace-step-outcome')).toHaveTextContent('AttributeError: bad');
      expect(screen.queryByTestId('trace-stderr-block')).not.toBeInTheDocument();
      expect(screen.queryByTestId('trace-retry-button')).not.toBeInTheDocument();
      fireEvent.click(screen.getByTestId('trace-logs-toggle'));
      expect(screen.getByTestId('trace-stderr-block')).toHaveTextContent('AttributeError: bad');
      expect(screen.getByTestId('trace-stdout-block')).toHaveTextContent('Loading');
    });

    it('treats a failed trace group as recovered when the turn already has a completed assistant reply', () => {
      useOmicsStore.setState({
        locale: 'zh',
        isStreaming: false,
        messages: [
          { id: 'u-reply', role: 'user', content: '分析数据', createdAt: '2026-12-08T10:00:00Z' },
          { id: 'a-reply', role: 'assistant', content: '已完成并给出最终结论。', createdAt: '2026-12-08T10:00:15Z' },
        ],
        traces: [
          {
            id: 't-r1',
            title: '步骤一',
            status: 'completed',
            duration: '1.0s',
            durationMs: 1000,
            language: 'python',
            details: 'ok',
            createdAt: '2026-12-08T10:00:02Z',
          },
          {
            id: 't-r2',
            title: '步骤二（最终已由助手回复收尾）',
            status: 'failed',
            duration: '0.8s',
            durationMs: 800,
            language: 'python',
            details: 'minor warning',
            createdAt: '2026-12-08T10:00:05Z',
          },
        ],
        focusedStepId: null,
      });

      render(<ChatStream />);

      const group = screen.getByTestId('turn-trace-group');
      expect(group).toHaveAttribute('data-expanded', 'false');
      expect(group).toHaveAttribute('data-recovered', 'true');
      expect(group).toHaveTextContent('已完成 2 步');
      expect(group).toHaveTextContent('自动重试 1 次');
      expect(screen.queryByTestId('turn-retry-button')).not.toBeInTheDocument();
    });

    it('centers scroll-to-bottom-button horizontally so it never overlaps right-aligned actions', () => {
      useOmicsStore.setState({
        locale: 'zh',
        messages: [
          { id: 'u-scroll', role: 'user', content: '长对话测试', createdAt: '2026-12-08T10:00:00Z' },
          { id: 'a-scroll', role: 'assistant', content: '结果输出。', createdAt: '2026-12-08T10:00:05Z' },
        ],
        traces: [],
      });

      const { container } = render(<ChatStream />);
      const scrollViewport = container.querySelector('.overflow-auto') as HTMLDivElement;
      expect(scrollViewport).not.toBeNull();

      Object.defineProperty(scrollViewport, 'scrollHeight', { value: 2000, configurable: true });
      Object.defineProperty(scrollViewport, 'clientHeight', { value: 600, configurable: true });
      Object.defineProperty(scrollViewport, 'scrollTop', { value: 100, writable: true, configurable: true });

      fireEvent.scroll(scrollViewport);

      const scrollBtn = screen.getByTestId('scroll-to-bottom-button');
      expect(scrollBtn).toBeInTheDocument();
      expect(scrollBtn.className).toContain('left-1/2');
      expect(scrollBtn.className).toContain('-translate-x-1/2');
      expect(scrollBtn.className).toContain('bottom-4');
      expect(scrollBtn.className).not.toContain('right-5');
    });

    it('settles dangling orphan in_progress tool_call_started traces once the turn has a completed reply', () => {
      const rawTraces = reduceTraceEvents([
        {
          event: {
            type: 'tool_call_started',
            run_id: 'run-orphan',
            content: 'import inspect\nprint(inspect.signature(DeseqStats.results))',
            metadata: { tool_name: 'legacy_execute' },
            timestamp: '2026-12-08T10:00:01.000Z',
          },
          createdAt: '2026-12-08T10:00:01.000Z',
        },
        {
          event: {
            type: 'execution_started',
            run_id: 'run-orphan',
            content: 'import inspect\nprint(inspect.signature(DeseqStats.results))',
            metadata: { language: 'python', action_id: 'act-fail' },
            timestamp: '2026-12-08T10:00:02.000Z',
          },
          createdAt: '2026-12-08T10:00:02.000Z',
        },
        {
          event: {
            type: 'execution_stdout',
            run_id: 'run-orphan',
            content: 'PyDESeq2 version: 0.5.4\n',
            metadata: { action_id: 'act-fail', stream: 'stdout' },
            timestamp: '2026-12-08T10:00:02.500Z',
          },
          createdAt: '2026-12-08T10:00:02.500Z',
        },
        {
          event: {
            type: 'execution_stderr',
            run_id: 'run-orphan',
            content: "AttributeError: type object 'DeseqStats' has no attribute 'results'\n",
            metadata: { action_id: 'act-fail', stream: 'stderr' },
            timestamp: '2026-12-08T10:00:02.600Z',
          },
          createdAt: '2026-12-08T10:00:02.600Z',
        },
        {
          event: {
            type: 'execution_completed',
            run_id: 'run-orphan',
            metadata: { action_id: 'act-fail', ok: false, exit_code: 1 },
            timestamp: '2026-12-08T10:00:02.700Z',
          },
          createdAt: '2026-12-08T10:00:02.700Z',
        },
        {
          // Orphan legacy_execute placeholder with no execution_completed
          event: {
            type: 'tool_call_started',
            run_id: 'run-orphan',
            content: '...',
            metadata: { tool_name: 'legacy_execute' },
            timestamp: '2026-12-08T10:00:02.800Z',
          },
          createdAt: '2026-12-08T10:00:02.800Z',
        },
        {
          event: {
            type: 'tool_call_started',
            run_id: 'run-orphan',
            content: '# Final analysis\nprint("done")',
            metadata: { tool_name: 'legacy_execute' },
            timestamp: '2026-12-08T10:00:05.000Z',
          },
          createdAt: '2026-12-08T10:00:05.000Z',
        },
        {
          event: {
            type: 'execution_completed',
            run_id: 'run-orphan',
            metadata: { action_id: 'act-ok', ok: true, exit_code: 0 },
            timestamp: '2026-12-08T10:00:06.000Z',
          },
          createdAt: '2026-12-08T10:00:06.000Z',
        },
      ]);

      useOmicsStore.setState({
        locale: 'zh',
        isStreaming: false,
        messages: [
          { id: 'u-orphan', role: 'user', content: '跑差异分析', createdAt: '2026-12-08T10:00:00Z' },
          { id: 'a-orphan', role: 'assistant', content: '分析已完成。', createdAt: '2026-12-08T10:00:10Z' },
        ],
        traces: rawTraces,
        focusedStepId: null,
      });

      render(<ChatStream />);

      const group = screen.getByTestId('turn-trace-group');
      expect(group).toHaveAttribute('data-expanded', 'false');
      expect(group).toHaveAttribute('data-recovered', 'true');
      expect(group).toHaveTextContent('自动重试 1 次');
      expect(group).not.toHaveTextContent('执行中');
      expect(screen.queryByTestId('turn-retry-button')).not.toBeInTheDocument();
    });

    it('auto-collapses superseded turn errors once a newer turn begins and hides trace toolbar when only standalone errors exist', () => {
      const errorTrace = {
        id: 'err-turn-1',
        title: '执行出错',
        status: 'failed' as const,
        duration: '0.0s',
        eventType: 'error',
        rawContent: "Error code: 401 - {'error': {'message': 'Encountered invalidated oauth token'}}",
        metadata: { error_code: 'runtime_error', retryable: false },
        details: JSON.stringify({
          type: 'error',
          content: "Error code: 401 - {'error': {'message': 'Encountered invalidated oauth token'}}",
          metadata: { error_code: 'runtime_error', retryable: false },
        }),
        createdAt: '2026-12-08T10:00:02Z',
      };

      useOmicsStore.setState({
        locale: 'zh',
        isStreaming: false,
        messages: [
          { id: 'u-1', role: 'user', content: '你能帮我找数据吗', createdAt: '2026-12-08T10:00:00Z' },
        ],
        traces: [errorTrace],
        focusedStepId: null,
      });

      const { rerender } = render(<ChatStream />);

      // Standalone error without code/tool execution should NOT show the 4-button trace toolbar
      expect(screen.queryByTestId('trace-toolbar')).not.toBeInTheDocument();
      // In single-turn view, the latest unrecovered error is expanded with human-readable diagnosis & no retry CTA
      expect(screen.getByTestId('trace-error-summary')).toHaveTextContent('模型服务鉴权失败 (401)');
      expect(screen.queryByTestId('trace-retry-button')).not.toBeInTheDocument();

      // User starts Turn 2 (now streaming): Turn 1 error auto-collapses and yields focus
      act(() => {
        useOmicsStore.setState({
          isStreaming: true,
          messages: [
            { id: 'u-1', role: 'user', content: '你能帮我找数据吗', createdAt: '2026-12-08T10:00:00Z' },
            { id: 'u-2', role: 'user', content: '你能帮我找数据吗', createdAt: '2026-12-08T10:01:00Z' },
            {
              id: 'a-2',
              role: 'assistant',
              content: '',
              isPending: true,
              pendingLabel: '正在生成回答…',
              createdAt: '2026-12-08T10:01:01Z',
            },
          ],
          traces: [errorTrace],
        });
      });
      rerender(<ChatStream />);

      expect(screen.queryByTestId('trace-error-summary')).not.toBeInTheDocument();
      expect(screen.getByTestId('trace-superseded-badge')).toHaveTextContent('上次失败');
      expect(screen.getByText('正在生成回答…')).toBeInTheDocument();
    });

    it('derives concrete non-repetitive step titles, avoids find_spec PyDESeq2 false positives, attaches orphan artifact_created events, and computes real wall-clock duration', () => {
      const rawTraces = reduceTraceEvents([
        {
          event: {
            type: 'tool_call_started',
            run_id: 'run-geo',
            content:
              'import requests\nbase="https://ftp.ncbi.nlm.nih.gov/geo/series/GSE52nnn/GSE52778/"\nfiles=["matrix/GSE52778_series_matrix.txt.gz","soft/GSE52778_family.soft.gz"]\nopen("GSE52778_series_matrix.txt.gz","wb").write(b"x")',
            metadata: { tool_name: 'legacy_execute' },
            timestamp: '2026-12-08T15:41:59.621Z',
          },
          createdAt: '2026-12-08T15:41:59.621Z',
        },
        {
          event: {
            type: 'execution_completed',
            run_id: 'run-geo',
            metadata: { action_id: 'act-1', ok: true, duration_ms: 0 },
            timestamp: '2026-12-08T15:42:01.003Z',
          },
          createdAt: '2026-12-08T15:42:01.003Z',
        },
        {
          // Arrives after invocation closed, with no action_id
          event: {
            type: 'artifact_created',
            run_id: 'run-geo',
            metadata: { name: 'GSE52778_series_matrix.txt.gz' },
            timestamp: '2026-12-08T15:42:01.006Z',
          },
          createdAt: '2026-12-08T15:42:01.006Z',
        },
        {
          event: {
            type: 'tool_call_started',
            run_id: 'run-geo',
            content:
              'import requests, importlib.util\nprint("Step 2: validating matrix type and DESeq2 feasibility")\nftp_index=requests.get("https://ftp.ncbi.nlm.nih.gov/geo/series/GSE52nnn/GSE52778/suppl/").text\nhas_pydeseq2 = importlib.util.find_spec("pydeseq2") is not None',
            metadata: { tool_name: 'legacy_execute' },
            timestamp: '2026-12-08T15:42:55.360Z',
          },
          createdAt: '2026-12-08T15:42:55.360Z',
        },
        {
          event: {
            type: 'execution_completed',
            run_id: 'run-geo',
            metadata: { action_id: 'act-2', ok: true },
            timestamp: '2026-12-08T15:42:56.140Z',
          },
          createdAt: '2026-12-08T15:42:56.140Z',
        },
      ]);

      const compacted = compactToolInvocationTraces(rawTraces, undefined, (k) => k);
      // Orphan artifact_created was attached to step 1 instead of becoming a fake "生成结果文件" step
      expect(compacted).toHaveLength(2);
      expect(compacted[0].title).toContain('GSE52778');
      expect(compacted[0].title).toContain('下载');
      expect(compacted[0].artifactNames).toContain('GSE52778_series_matrix.txt.gz');
      expect(compacted[0].durationMs).toBeGreaterThan(1000);
      expect(compacted[0].duration).toBe('1.4s');

      // find_spec("pydeseq2") must NOT be misclassified as running PyDESeq2 model fitting
      expect(compacted[1].title).toContain('校验');
      expect(compacted[1].title).not.toContain('负二项模型拟合');
      expect(compacted[1].duration).toBe('0.8s');
    });

    it('drops legacy "..." placeholder tool_call_started, uses real wall-clock span over 1ms buffered diff, and never credits source-code filenames as step artifacts', () => {
      const rawTraces = reduceTraceEvents([
        {
          event: {
            type: 'tool_call_started',
            run_id: 'run-km',
            content:
              '# 整理突变-OS队列并绘图\nfiles = ["km_tp53.png", "egfr_kras_fisher.csv", "tp53_logrank.csv"]\nimport numpy as np\nnp.math.erfc(1)',
            metadata: { tool_name: 'legacy_execute' },
            timestamp: '2026-12-08T16:21:10.780Z',
          },
          createdAt: '2026-12-08T16:21:10.780Z',
        },
        {
          // Buffered execution_started emitted right before completion (1ms apart)
          event: {
            type: 'execution_started',
            run_id: 'run-km',
            content: '# 整理突变-OS队列并绘图',
            metadata: { action_id: 'act-km-1', language: 'python' },
            timestamp: '2026-12-08T16:21:35.783Z',
          },
          createdAt: '2026-12-08T16:21:35.783Z',
        },
        {
          event: {
            type: 'execution_stderr',
            run_id: 'run-km',
            content: "AttributeError: module 'numpy' has no attribute 'math'\n",
            metadata: { action_id: 'act-km-1', stream: 'stderr' },
            timestamp: '2026-12-08T16:21:35.784Z',
          },
          createdAt: '2026-12-08T16:21:35.784Z',
        },
        {
          event: {
            type: 'execution_completed',
            run_id: 'run-km',
            metadata: { action_id: 'act-km-1', ok: false, exit_code: 1 },
            timestamp: '2026-12-08T16:21:35.785Z',
          },
          createdAt: '2026-12-08T16:21:35.785Z',
        },
        {
          // Legacy ghost placeholder from pre-fix self-healing directive
          event: {
            type: 'tool_call_started',
            run_id: 'run-km',
            content: '...',
            metadata: { tool_name: 'legacy_execute' },
            timestamp: '2026-12-08T16:21:35.786Z',
          },
          createdAt: '2026-12-08T16:21:35.786Z',
        },
      ]);

      const compacted = compactToolInvocationTraces(rawTraces, undefined, (k) => k);
      expect(compacted).toHaveLength(1);
      expect(compacted[0].title).toBe('整理突变-OS队列并绘图');
      // Uses real 25s span from tool_call_started to execution_completed, not the 2ms buffered diff
      expect(compacted[0].durationMs).toBeGreaterThan(20_000);
      expect(compacted[0].duration).toBe('25s');
      // Failed step must NOT falsely claim source-code filenames as produced artifacts
      expect(compacted[0].artifactNames).toEqual([]);
    });
  });
});
