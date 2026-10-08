import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ArtifactPreviewPanel, ArtifactTree } from './ArtifactTree';
import { useBiomniStore } from '../../store/useBiomniStore';

describe('ArtifactTree core result actions', () => {
  it('keeps replay access without rendering the retired dossier export control', () => {
    useBiomniStore.setState({
      artifacts: [],
      replayUrl: null,
    });

    render(<ArtifactTree />);
    expect(screen.getByRole('button', { name: '复现' })).toBeInTheDocument();
    expect(screen.queryByText('导出卷宗')).not.toBeInTheDocument();
  });

  it('keeps a clear partial-preview warning in volcano mode', async () => {
    const user = userEvent.setup();
    render(
      <ArtifactPreviewPanel
        preview={{
          kind: 'table',
          name: 'de.csv',
          columns: ['gene', 'log2FoldChange', 'padj'],
          rows: [['GENE1', '2.0', '0.01']],
          truncated: true,
        }}
      />,
    );
    await user.click(screen.getByRole('button', { name: '交互火山图' }));
    expect(screen.getByTestId('chart-preview-truncated-warning')).toHaveTextContent('仅基于当前预览');
    expect(screen.getByTestId('chart-preview-truncated-warning')).toHaveTextContent('不能代表完整结果');
  });
});
