import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { ChatStream } from './ChatStream';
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
});
