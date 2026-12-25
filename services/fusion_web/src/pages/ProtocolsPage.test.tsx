import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fusionClient } from "../api/fusionClient";
import { TableArtifactPreview } from "../components/artifacts/ArtifactPreviewContent";
import { MoleculeStudioModal } from "../components/modals/MoleculeStudioModal";
import { useOmicsStore } from "../store/useOmicsStore";
import { useUiStore } from "../store/uiStore";
import { ProtocolsPage } from "./ProtocolsPage";

describe("Phase 3 Workstation UI (Protocols Hub, RDKit Studio & Virtualized Table)", () => {
	beforeEach(() => {
		vi.restoreAllMocks();
		useUiStore.setState({
			moleculeStudioOpen: false,
			toasts: [],
		});
		useOmicsStore.setState({
			locale: "zh",
			activeProjectId: "proj-p3",
			activeSessionId: "sess-p3",
			composerDraft: "",
			artifactAnchors: [],
			projects: [{ id: "proj-p3", title: "NSCLC Multi-Omics Cohort" }],
		});
	});

	it("renders Protocols Hub catalog, updates parameters, and launches executable playbook", async () => {
		vi.spyOn(fusionClient, "listProtocols").mockResolvedValue([
			{
				id: "dual_engine_consensus_deg",
				modality: "bulk_rna_seq",
				title_zh: "双引擎一致性转录组差异分析 (PyDESeq2 + R)",
				title_en: "Dual-Engine Consensus DEG (PyDESeq2 + R)",
				summary_zh: "跨 Python 与 R 双独立统计引擎并行检验。",
				summary_en: "Cross-validates Bulk RNA-seq across Python and R.",
				runtimes: ["python", "r"],
				qc_gates: [
					"count_matrix_integrity",
					"dual_engine_consensus_concordance",
				],
				parameters: [
					{
						key: "fdr_threshold",
						label_zh: "FDR 显著性阈值",
						label_en: "FDR Cutoff",
						type: "number",
						default: 0.05,
					},
					{
						key: "min_count",
						label_zh: "最小计数",
						label_en: "Minimum count",
						type: "number",
						default: 10,
					},
				],
				stages: [
					{
						id: "s1",
						language: "python",
						title_zh: "样本质控与 Python 建模",
						title_en: "Sample QC & Python Modeling",
					},
					{
						id: "s2",
						language: "r",
						title_zh: "R 独立引擎建模",
						title_en: "Independent R Engine Modeling",
					},
				],
			},
		]);
		const launchSpy = vi
			.spyOn(fusionClient, "launchProtocol")
			.mockResolvedValue({
				protocol_id: "dual_engine_consensus_deg",
				project_id: "proj-p3",
				session_id: "sess-launched-1",
				run_id: "run-launched-1",
				status: "running",
			});
		const switchSession = vi.fn().mockResolvedValue(undefined);
		const ensureRunStreamAttached = vi.fn();
		useOmicsStore.setState({ switchSession, ensureRunStreamAttached });

		render(
			<MemoryRouter initialEntries={["/app/protocols"]}>
				<ProtocolsPage />
			</MemoryRouter>,
		);

		expect(
			await screen.findByTestId("protocol-card-dual_engine_consensus_deg"),
		).toHaveTextContent("双引擎一致性转录组差异分析 (PyDESeq2 + R)");
		fireEvent.change(screen.getByTestId("protocol-param-fdr_threshold"), {
			target: { value: "0.01" },
		});
		expect(screen.getByTestId("protocol-param-fdr_threshold")).toHaveValue(
			0.01,
		);
		fireEvent.click(screen.getByTestId("protocol-launch-button"));

		await waitFor(() => {
			expect(launchSpy).toHaveBeenCalledWith(
				"dual_engine_consensus_deg",
				expect.objectContaining({
					project_id: "proj-p3",
					use_demo_cohort: true,
					parameters: { fdr_threshold: 0.01, min_count: 10 },
				}),
			);
		});
	});

	it("preserves edits on reselection and resets shared fields when switching protocols", async () => {
		const protocols = ["first", "second"].map((id, index) => ({
			id,
			modality: "bulk_rna_seq",
			title_zh: id,
			title_en: id,
			summary_zh: "",
			summary_en: "",
			stages: [],
			runtimes: [],
			qc_gates: [],
			parameters: [
				{
					key: "fdr_threshold",
					label_zh: "FDR",
					label_en: "FDR",
					type: "number" as const,
					default: index ? 0.1 : 0.05,
				},
				{
					key: "constructor",
					label_zh: "方法",
					label_en: "Method",
					type: "string" as const,
					default: "auto",
				},
			],
		}));
		vi.spyOn(fusionClient, "listProtocols").mockResolvedValue(protocols);
		const launch = vi.spyOn(fusionClient, "launchProtocol").mockResolvedValue({
			protocol_id: "second",
			project_id: "proj-p3",
			session_id: "sess-test",
			run_id: "run-test",
			status: "running",
		});
		useOmicsStore.setState({
			switchSession: vi.fn(),
			ensureRunStreamAttached: vi.fn(),
		});
		render(
			<MemoryRouter>
				<ProtocolsPage />
			</MemoryRouter>,
		);
		const first = await screen.findByTestId("protocol-card-first");
		const second = screen.getByTestId("protocol-card-second");
		const threshold = () => screen.getByTestId("protocol-param-fdr_threshold");
		fireEvent.change(threshold(), { target: { value: "0.01" } });
		fireEvent.click(first);
		expect(threshold()).toHaveValue(0.01);
		fireEvent.click(second);
		expect(threshold()).toHaveValue(0.1);
		fireEvent.click(first);
		expect(threshold()).toHaveValue(0.05);
		fireEvent.click(second);
		fireEvent.click(screen.getByTestId("protocol-launch-button"));
		await waitFor(() =>
			expect(launch).toHaveBeenCalledWith(
				"second",
				expect.objectContaining({
					parameters: { fdr_threshold: 0.1, constructor: "auto" },
				}),
			),
		);
	});

	it("validates SMILES via RDKit Studio, renders 2D SVG, and attaches molecule chip to composer", async () => {
		vi.spyOn(fusionClient, "inspectMolecule").mockResolvedValue({
			name: "Osimertinib",
			smiles: "COc1cc...",
			canonical_smiles: "COc1cc(N(C)CCN(C)C)c(NC(=O)C=C)cc1",
			molecular_formula: "C28H33N7O2",
			valid: true,
			mw: 499.62,
			clogp: 4.51,
			hbd: 2,
			hba: 7,
			tpsa: 87.55,
			rotatable_bonds: 10,
			qed: 0.42,
			lipinski_violations: 0,
			lipinski_pass: true,
			svg: '<svg viewBox="0 0 100 100"><script>window.__xss=1</script><circle cx="50" cy="50" r="20" /></svg>',
		});

		useUiStore.setState({ moleculeStudioOpen: true });
		const { container } = render(<MoleculeStudioModal />);

		expect(await screen.findByTestId("molecule-result-card")).toHaveTextContent(
			"C28H33N7O2",
		);
		const svgImg = screen.getByTestId("molecule-2d-svg");
		expect(svgImg.tagName).toBe("IMG");
		expect(svgImg.getAttribute("src")).toContain(
			"data:image/svg+xml;charset=utf-8,",
		);
		expect(container.querySelector("script")).toBeNull();

		fireEvent.click(screen.getByTestId("molecule-attach-btn"));
		expect(useOmicsStore.getState().artifactAnchors).toHaveLength(1);
		expect(useOmicsStore.getState().composerDraft).toContain("Osimertinib");
	});

	it("virtualizes large 5,000-row result tables so DOM stays bounded", () => {
		const bigRows = Array.from({ length: 5000 }, (_, i) => [
			`GENE_${i}`,
			String((i % 10) - 5),
			"0.001",
		]);
		const { container } = render(
			<TableArtifactPreview
				name="large_deg.csv"
				columns={["gene", "log2FoldChange", "padj"]}
				rows={bigRows}
				expanded={true}
			/>,
		);

		expect(screen.getByTestId("virtual-table-row-counter")).toHaveTextContent(
			"5000 / 5000",
		);
		const renderedRows = container.querySelectorAll("tbody tr");
		// Only visible window + 2 virtual spacer rows should be mounted (< 60 vs 5000!)
		expect(renderedRows.length).toBeLessThan(60);
	});
});
