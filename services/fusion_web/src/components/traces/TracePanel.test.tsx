import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { Accordion } from '../ui/accordion';
import { TracePanel } from './TracePanel';

describe('TracePanel syntax highlighting and line numbers', () => {
  it('hides code & logs by default, leads with outcome summary, and reveals syntax-highlighted python code on demand', () => {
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

    // Researcher-first outcome summary is shown immediately; code & raw logs are collapsed by default
    expect(screen.getByTestId('trace-step-outcome')).toHaveTextContent('1200 rows');
    expect(screen.queryByTestId('trace-code-block')).not.toBeInTheDocument();
    expect(screen.queryByTestId('trace-stdout-block')).not.toBeInTheDocument();

    // Clicking "查看代码" reveals syntax-highlighted code with line numbers
    fireEvent.click(screen.getByTestId('trace-code-toggle'));
    const codeBlock = screen.getByTestId('trace-code-block');
    expect(codeBlock).toBeInTheDocument();
    const lineNumbers = screen.getAllByTestId('trace-code-line-number');
    expect(lineNumbers.map((el) => el.textContent)).toEqual(['1', '2', '3']);
    expect(codeBlock.querySelector('.hljs-keyword')).not.toBeNull();
    expect(codeBlock.textContent).toContain('summarize');

    // Clicking "查看执行日志" reveals raw stdout block
    fireEvent.click(screen.getByTestId('trace-logs-toggle'));
    expect(screen.getByTestId('trace-stdout-block')).toHaveTextContent('1200 rows');
  });

  it('renders R code blocks with line numbers and syntax highlighting when user opens code disclosure', () => {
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

    expect(screen.queryByTestId('trace-code-block')).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId('trace-code-toggle'));
    const lineNumbers = screen.getAllByTestId('trace-code-line-number');
    expect(lineNumbers.map((el) => el.textContent)).toEqual(['1', '2']);
    expect(screen.getByTestId('trace-code-block').querySelector('.hljs-')).toBeNull();
    expect(screen.getByTestId('trace-code-block').querySelector('[class*="hljs-"]')).not.toBeNull();
    expect(screen.queryByTestId('trace-retry-button')).not.toBeInTheDocument();
  });

  it('renders one-click retry button on failed trace cards and respects retryDisabled', () => {
    const onRetry = vi.fn();
    const { rerender } = render(
      <Accordion type="multiple" value={['trace-fail-1']} onValueChange={() => {}}>
        <TracePanel
          trace={{
            id: 'trace-fail-1',
            title: 'Execute Python',
            status: 'failed',
            duration: '1.2s',
            details: 'ValueError: invalid threshold',
          }}
          focused={false}
          setRef={() => {}}
          onRetry={onRetry}
          retryDisabled={false}
        />
      </Accordion>,
    );

    const retryBtn = screen.getByTestId('trace-retry-button');
    expect(retryBtn).not.toBeDisabled();
    fireEvent.click(retryBtn);
    expect(onRetry).toHaveBeenCalledTimes(1);

    rerender(
      <Accordion type="multiple" value={['trace-fail-1']} onValueChange={() => {}}>
        <TracePanel
          trace={{
            id: 'trace-fail-1',
            title: 'Execute Python',
            status: 'failed',
            duration: '1.2s',
            details: 'ValueError: invalid threshold',
          }}
          focused={false}
          setRef={() => {}}
          onRetry={onRetry}
          retryDisabled={true}
        />
      </Accordion>,
    );
    expect(screen.getByTestId('trace-retry-button')).toBeDisabled();
  });

  it('shows stderr immediately on unrecovered failures and preserves stdout inside opt-in logs disclosure', () => {
    render(
      <Accordion type="multiple" value={['trace-both-1']} onValueChange={() => {}}>
        <TracePanel
          trace={{
            id: 'trace-both-1',
            title: 'Run PyDESeq2',
            status: 'failed',
            duration: '2.4s',
            details: 'fallback details',
            language: 'python',
            codeLineCount: 2,
            code: 'print("Loaded 1000 genes")\ndf.bad_attr()',
            stdout: 'Loaded 1000 genes\nFitting dispersion...',
            stderr: "Traceback (most recent call last):\nAttributeError: 'DataFrame' object has no attribute 'bad_attr'",
          }}
          focused={false}
          setRef={() => {}}
        />
      </Accordion>,
    );

    // Unrecovered failure shows STDERR immediately while keeping raw STDOUT & code collapsed until requested
    const stderrBlock = screen.getByTestId('trace-stderr-block');
    expect(stderrBlock).toHaveTextContent("AttributeError: 'DataFrame' object has no attribute 'bad_attr'");
    expect(screen.queryByTestId('trace-stdout-block')).not.toBeInTheDocument();

    fireEvent.click(screen.getByTestId('trace-logs-toggle'));
    const stdoutBlock = screen.getByTestId('trace-stdout-block');
    expect(stdoutBlock).toHaveTextContent('Loaded 1000 genes');
    expect(stdoutBlock).toHaveTextContent('Fitting dispersion...');
    // stderr appears prominently BEFORE stdout in DOM order
    expect(
      stderrBlock.compareDocumentPosition(stdoutBlock) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it('shows subtle amber recovered badge, concise recovery summary, hides retry banner, and keeps code/logs collapsed until clicked', () => {
    const onRetry = vi.fn();
    render(
      <Accordion type="multiple" value={['trace-rec-1']} onValueChange={() => {}}>
        <TracePanel
          trace={{
            id: 'trace-rec-1',
            title: 'First attempt',
            status: 'failed',
            duration: '1.1s',
            details: 'AttributeError: old API',
            code: 'dds.old_method()',
            stdout: 'Step started',
            stderr: 'AttributeError: old API',
          }}
          recovered={true}
          focused={false}
          setRef={() => {}}
          onRetry={onRetry}
        />
      </Accordion>,
    );

    const badge = screen.getByTestId('trace-recovered-badge');
    expect(badge).toBeInTheDocument();
    expect(badge.textContent).toMatch(/已自动恢复|Recovered/);
    expect(screen.queryByTestId('trace-retry-button')).not.toBeInTheDocument();
    expect(screen.queryByText(/执行失败/)).not.toBeInTheDocument();
    // Outcome summary explains the recovered issue without dumping raw code/logs by default
    expect(screen.getByTestId('trace-step-outcome')).toHaveTextContent('AttributeError: old API');
    expect(screen.queryByTestId('trace-stderr-block')).not.toBeInTheDocument();
    expect(screen.queryByTestId('trace-stdout-block')).not.toBeInTheDocument();

    // Expanding logs shows BOTH stderr and stdout
    fireEvent.click(screen.getByTestId('trace-logs-toggle'));
    expect(screen.getByTestId('trace-stderr-block')).toHaveTextContent('AttributeError: old API');
    expect(screen.getByTestId('trace-stdout-block')).toHaveTextContent('Step started');
  });

  it('renders human-readable 401 error summary, tucks raw JSON in disclosure, and hides retry banner when retryable=false', () => {
    const onRetry = vi.fn();
    const rawJson = JSON.stringify(
      {
        type: 'error',
        content: "Error code: 401 - {'error': {'message': 'Encountered invalidated oauth token for user'}}",
        metadata: { error_code: 'runtime_error', retryable: false },
      },
      null,
      2,
    );

    render(
      <Accordion type="multiple" value={['trace-401']} onValueChange={() => {}}>
        <TracePanel
          trace={{
            id: 'trace-401',
            title: '执行出错',
            status: 'failed',
            duration: '0.0s',
            eventType: 'error',
            rawContent: "Error code: 401 - {'error': {'message': 'Encountered invalidated oauth token for user'}}",
            metadata: { error_code: 'runtime_error', retryable: false },
            details: rawJson,
          }}
          focused={false}
          setRef={() => {}}
          onRetry={onRetry}
        />
      </Accordion>,
    );

    const summary = screen.getByTestId('trace-error-summary');
    expect(summary).toHaveTextContent('模型服务鉴权失败 (401)');
    expect(summary).toHaveTextContent('更新后端 .env');
    const techDetails = screen.getByTestId('trace-error-technical-details');
    expect(techDetails).not.toHaveAttribute('open');
    expect(techDetails).toHaveTextContent('invalidated oauth token');
    // Respects retryable: false — no misleading retry CTA
    expect(screen.queryByTestId('trace-retry-button')).not.toBeInTheDocument();
  });

  it('renders muted superseded styling and hides retry banner when superseded=true', () => {
    const onRetry = vi.fn();
    render(
      <Accordion type="multiple" value={['trace-old-err']} onValueChange={() => {}}>
        <TracePanel
          trace={{
            id: 'trace-old-err',
            title: '执行出错',
            status: 'failed',
            duration: '0.0s',
            eventType: 'error',
            rawContent: 'Upstream request timed out (504)',
            metadata: { retryable: true },
            details: '{"type":"error","content":"Upstream request timed out (504)"}',
          }}
          superseded={true}
          focused={false}
          setRef={() => {}}
          onRetry={onRetry}
        />
      </Accordion>,
    );

    expect(screen.getByTestId('trace-superseded-badge')).toHaveTextContent('上次失败');
    expect(screen.queryByTestId('trace-retry-button')).not.toBeInTheDocument();
  });
});
