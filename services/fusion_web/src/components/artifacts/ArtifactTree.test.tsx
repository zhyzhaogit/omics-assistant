import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { ArtifactTree } from './ArtifactTree';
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
});
