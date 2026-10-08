import React from "react";
import { render, screen, fireEvent } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { MultiPanelFigureStudio } from "./MultiPanelFigureStudio";

describe("MultiPanelFigureStudio", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders Figure 1 by default with Panels A, B, and C", () => {
    render(<MultiPanelFigureStudio />);

    // Check main container and header
    expect(screen.getByTestId("multi-panel-figure-studio")).toBeInTheDocument();
    expect(screen.getAllByText(/Figure 1/i)[0]).toBeInTheDocument();
    expect(screen.getByText(/全局转录组药效重塑与双引擎共识全景/i)).toBeInTheDocument();

    // Check Panel badges
    expect(screen.getByText("样本 PCA 质控与配对药效位移向量")).toBeInTheDocument();
    expect(screen.getByText(/双引擎仲裁共识火山图/i)).toBeInTheDocument();
    expect(screen.getByText(/核心 Top 差异基因无监督聚类热图与样本表型分支/i)).toBeInTheDocument();

    // Check Landmark genes in Heatmap table
    expect(screen.getByText("CRISPLD2")).toBeInTheDocument();
    expect(screen.getByText("VCAM1")).toBeInTheDocument();
  });

  it("switches to Figure 2 when clicking Figure 2 button", () => {
    render(<MultiPanelFigureStudio />);

    const fig2Btn = screen.getByTestId("switch-fig2-btn");
    fireEvent.click(fig2Btn);

    expect(screen.getAllByText(/Figure 2/i)[0]).toBeInTheDocument();
    expect(screen.getByText(/生物学通路拓扑、成药性评价与 MIQE 分子验证/i)).toBeInTheDocument();

    // Check Figure 2 panels
    expect(screen.getAllByText(/功能通路富集气泡图/i)[0]).toBeInTheDocument();
    expect(screen.getAllByText(/标志成药靶点转化潜能评估矩阵/i)[0]).toBeInTheDocument();
    expect(screen.getAllByText(/MIQE 合规正交 qPCR 验证实验体系规格/i)[0]).toBeInTheDocument();
  });

  it("calls onOpenValidation when clicking a target validation button in Figure 2", () => {
    const onOpenValidation = vi.fn();
    render(<MultiPanelFigureStudio onOpenValidation={onOpenValidation} />);

    // Switch to Figure 2
    fireEvent.click(screen.getByTestId("switch-fig2-btn"));

    // Find and click validation buttons
    const valButtons = screen.getAllByTitle(/跳转至分子验证向导/i);
    expect(valButtons.length).toBeGreaterThan(0);
    fireEvent.click(valButtons[0]);

    expect(onOpenValidation).toHaveBeenCalledWith("CRISPLD2");
  });

  it("triggers window.print when clicking Print / PDF button", () => {
    const printSpy = vi.spyOn(window, "print").mockImplementation(() => {});
    render(<MultiPanelFigureStudio />);

    const printBtn = screen.getByTestId("print-figure-btn");
    fireEvent.click(printBtn);

    expect(printSpy).toHaveBeenCalledTimes(1);
    printSpy.mockRestore();
  });

  it("copies caption to clipboard and changes button state", async () => {
    const writeTextSpy = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, {
      clipboard: {
        writeText: writeTextSpy,
      },
    });

    render(<MultiPanelFigureStudio />);

    const copyBtn = screen.getByTestId("copy-caption-btn");
    fireEvent.click(copyBtn);

    expect(writeTextSpy).toHaveBeenCalled();
    expect(await screen.findByText(/已复制学术图例/i)).toBeInTheDocument();
  });

  it("switches caption language between bilingual, zh, and en", () => {
    render(<MultiPanelFigureStudio />);

    const zhBtn = screen.getByRole("button", { name: "中文报告" });
    fireEvent.click(zhBtn);
    expect(screen.getByText(/人原代气道平滑肌细胞（HASM）地塞米松处理后的全局转录组重塑/i)).toBeInTheDocument();

    const enBtn = screen.getByRole("button", { name: "English (Publication)" });
    fireEvent.click(enBtn);
    expect(screen.getByText(/Global transcriptomic remodeling and dual-engine consensus/i)).toBeInTheDocument();
  });
});
