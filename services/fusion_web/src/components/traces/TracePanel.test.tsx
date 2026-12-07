import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { Accordion } from '../ui/accordion';
import { TracePanel } from './TracePanel';

describe('TracePanel syntax highlighting and line numbers', () => {
  it('renders python code blocks with lightweight syntax highlighting and line numbers', () => {
    render(
      <Accordion type="multiple" value={['trace-py-1']} onValueChange={() => {}}>
        <TracePanel
          trace={{
            id: 'trace-py-1',
            title: 'Run DEG analysis',
            status: 'completed',
            duration: '2.1s',
            durationMs: 2100,
            details: 'Done',
            language: 'python',
            codeLineCount: 3,
            code: 'import pandas as pd\ndef summarize(df):\n    return len(df)',
            stdout: '1200 rows',
          }}
          focused={false}
          setRef={() => {}}
        />
      </Accordion>,
    );

    const codeBlock = screen.getByTestId('trace-code-block');
    expect(codeBlock).toBeInTheDocument();
    const lineNumbers = screen.getAllByTestId('trace-code-line-number');
    expect(lineNumbers.map((el) => el.textContent)).toEqual(['1', '2', '3']);
    expect(codeBlock.querySelector('.hljs-keyword')).not.toBeNull();
    expect(codeBlock.textContent).toContain('summarize');
  });

  it('renders R code blocks with line numbers and syntax highlighting', () => {
    render(
      <Accordion type="multiple" value={['trace-r-1']} onValueChange={() => {}}>
        <TracePanel
          trace={{
            id: 'trace-r-1',
            title: 'DESeq2 fit',
            status: 'completed',
            duration: '4.0s',
            details: '',
            toolName: 'r-base',
            code: 'library(DESeq2)\nres <- results(dds)',
          }}
          focused={false}
          setRef={() => {}}
        />
      </Accordion>,
    );

    const lineNumbers = screen.getAllByTestId('trace-code-line-number');
    expect(lineNumbers.map((el) => el.textContent)).toEqual(['1', '2']);
    expect(screen.getByTestId('trace-code-block').querySelector('.hljs-')).toBeNull();
    expect(screen.getByTestId('trace-code-block').querySelector('[class*="hljs-"]')).not.toBeNull();
  });
});
