import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import {
  ChatStream,
  deriveActionTitle,
  extractCodeContent,
  extractArtifactFilenames,
} from './ChatStream';
import { useBiomniStore } from '../../store/useBiomniStore';

describe('ChatStream Timeline Interleaving', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('renders a continuous timeline with interleaved assistant messages and collapsible trace blocks', () => {
    useBiomniStore.setState({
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
      expect(title).toBe('🔢 生成模拟 Bulk RNA-seq 表达矩阵');
    });

    it('extracts leading code comment when no plan step matches', () => {
      const code = '# 1. 模拟 1000 个基因在 6 个样本中的 Count 表达矩阵\nimport numpy as np';
      const title = deriveActionTitle({ rawContent: code });
      expect(title).toBe('🔢 1. 模拟 1000 个基因在 6 个样本中的 Count 表达矩阵');
    });

    it('identifies PyDESeq2 differential expression via bioinformatics heuristics', () => {
      const code = 'from pydeseq2.dds import DeseqDataSet\nfrom pydeseq2.ds import DeseqStats\ndds = DeseqDataSet(...)';
      const title = deriveActionTitle({ rawContent: code });
      expect(title).toBe('🧬 差异表达分析：运行 PyDESeq2 负二项模型拟合');
    });

    it('identifies Volcano plot via bioinformatics heuristics', () => {
      const code = 'import matplotlib.pyplot as plt\nplt.scatter(log2fc, -np.log10(pvalue))\nplt.savefig("volcano_plot.png")';
      const title = deriveActionTitle({ rawContent: code });
      expect(title).toBe('📊 绘制差异表达火山图 (Volcano Plot)');
    });

    it('falls back cleanly to tool language without technical protocol terms', () => {
      const title = deriveActionTitle({ toolName: 'execute_python' });
      expect(title).toBe('🐍 Python 数据计算与建模');
    });
  });

  describe('Initial State & Loading Handling', () => {
    it('renders conversation loading skeleton during initial load without flashing quick start', () => {
      useBiomniStore.setState({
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
      useBiomniStore.setState({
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
      useBiomniStore.setState({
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
});
