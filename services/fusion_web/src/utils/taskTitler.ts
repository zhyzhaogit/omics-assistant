/**
 * Smart Task Title Summarizer for Omics Assistant
 * Extracts concise, domain-relevant titles from user prompts
 * instead of raw conversational text or awkward long string slicing.
 */

const CONVERSATIONAL_PREFIXES = [
  // Chinese prefixes
  /^(?:请(?:帮我|协助|指导|完成|执行|进行|做|对)?|帮我(?:做一下|分析一下|运行一下|执行一下)?|麻烦(?:帮我)?|我想(?:要)?|需要(?:对|进行)?|进行一次|执行一次|开始一次|关于|针对)\s*/i,
  /^(?:任务[:：]|要求[:：]|分析目标[:：]|[0-9]+[、.．:]\s*)+/i,
  // English prefixes
  /^(?:please\s+(?:help\s+me\s+)?(?:to\s+)?(?:do|run|perform|execute|analyze|generate|create)?|can\s+you\s+(?:please\s+)?(?:help\s+me\s+)?|could\s+you|i\s+want\s+to|i\s+need\s+to|run\s+a|perform\s+a|analyze\s+the|workflow\s+for)\s+/i,
];

const NEGATED_KEYWORD_SEGMENTS = [
  /(?:不要|请勿|不得|避免|无需|不应|不能|不可)(?:假设|使用|采用|执行|推断|运行|认为)?[^,，。！？!?\n;；]*/gi,
  /(?:不是|并非)[^,，。！？!?\n;；]*/gi,
  /(?:do\s+not|don't|should\s+not|must\s+not)(?:\s+(?:assume|use|run|infer|treat))?[^,，。！？!?\n;；]*/gi,
  /without(?:\s+(?:assuming|using|running|inferring|treating))?[^,，。！？!?\n;；]*/gi,
  /(?:not|no)\s+[^,，。！？!?\n;；]*/gi,
];

interface DomainPattern {
  keywords: string[][]; // Array of keyword groups; all groups must have at least 1 match
  title: string;
}

const DOMAIN_PATTERNS: DomainPattern[] = [
  {
    keywords: [
      ["metabolome", "metabolomic", "metabolomics", "代谢组"],
      ["比较", "差异", "treated", "control", "fold change", "log2", "丰度"],
    ],
    title: "代谢组丰度比较分析",
  },
  // 1. Bulk RNA-seq / DESeq2
  {
    keywords: [
      ["deseq2", "deseq", "pydeseq2", "差异表达", "deg", "degs", "differential expression"],
      ["bulk", "rna-seq", "rnaseq", "转录组", "counts", "表达量", "表达矩阵"],
    ],
    title: "Bulk RNA-seq DESeq2 差异表达分析",
  },
  {
    keywords: [["deseq2", "pydeseq2", "deseq"], ["火山图", "volcano", "热图", "heatmap"]],
    title: "DESeq2 差异表达与可视化分析",
  },
  {
    keywords: [["deseq2", "pydeseq2"]],
    title: "DESeq2 差异基因表达分析",
  },
  {
    keywords: [["差异表达", "差异基因", "deg分析", "deg "]],
    title: "转录组差异基因表达分析",
  },

  // 2. Single-cell RNA-seq
  {
    keywords: [
      ["单细胞", "scrna", "scrnaseq", "single-cell", "single cell", "scanpy", "seurat", "anndata"],
      ["聚类", "降维", "cluster", "clustering", "umap", "tsne", "marker"],
    ],
    title: "单细胞 RNA-seq 降维聚类分析",
  },
  {
    keywords: [["单细胞", "scrna", "scrnaseq", "single-cell", "scanpy", "seurat"]],
    title: "单细胞转录组数据处理与分析",
  },

  // 3. Clinical & Survival Analysis
  {
    keywords: [
      ["生存分析", "survival", "kaplan-meier", "km", "cox", "log-rank", "logrank"],
    ],
    title: "临床队列 Kaplan-Meier 生存分析",
  },

  // 4. CRISPR & Primer Design
  {
    keywords: [["crispr", "cas9", "grna", "sgrna", "靶点", "引物", "primer"]],
    title: "CRISPR 靶点识别与引物设计",
  },

  // 5. Pathway & Functional Enrichment
  {
    keywords: [["gsea", "enrichr", "clusterprofiler", "kegg", "go富集", "通路富集", "功能富集", "ora"]],
    title: "基因功能与生物通路富集分析",
  },

  // 6. Protein & Structure
  {
    keywords: [["alphafold", "esmfold", "分子对接", "docking", "蛋白质结构", "pdb结构"]],
    title: "蛋白质三维结构预测与分子对接",
  },

  // 7. Genomic Mutations & Variants
  {
    keywords: [["wgs", "wes", "全外显子", "全基因组", "突变谱", "变异检测", "vcf", "maf", "tcga"]],
    title: "基因组变异检测与突变谱分析",
  },

  // 8. Metagenomics & 16S
  {
    keywords: [["16s", "宏基因组", "metagenome", "metagenomic", "metagenomics", "微生物多样性", "菌群"]],
    title: "微生物多样性与宏基因组分析",
  },

  // 9. Sequencing QC & Alignment
  {
    keywords: [["fastqc", "trimmomatic", "hisat2", "star", "bwa", "质控", "测序比对"]],
    title: "高通量测序数据质控与序列比对",
  },
];

function matchesKeyword(text: string, keyword: string): boolean {
  const normalizedKeyword = keyword.toLowerCase();

  // Chinese and other non-ASCII phrases are naturally delimited by their script.
  if (/[^\x00-\x7F]/.test(normalizedKeyword)) {
    return text.includes(normalizedKeyword);
  }

  const escapedKeyword = normalizedKeyword.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return new RegExp(`(?:^|[^A-Za-z0-9])${escapedKeyword}(?=$|[^A-Za-z0-9])`).test(text);
}

export function summarizeTaskTitle(rawPrompt: string | null | undefined, fallbackTitle = "未命名分析任务"): string {
  if (!rawPrompt || !rawPrompt.trim()) return fallbackTitle;

  // Normalize spaces
  let cleaned = rawPrompt.replace(/\s+/g, " ").trim();

  // Strip leading conversational phrases
  for (const prefix of CONVERSATIONAL_PREFIXES) {
    cleaned = cleaned.replace(prefix, "").trim();
  }

  const lower = NEGATED_KEYWORD_SEGMENTS.reduce(
    (text, pattern) => text.replace(pattern, " "),
    cleaned,
  ).toLowerCase();

  // Check domain patterns
  for (const pattern of DOMAIN_PATTERNS) {
    const matchesAllGroups = pattern.keywords.every((group) =>
      group.some((kw) => matchesKeyword(lower, kw))
    );
    if (matchesAllGroups) {
      return pattern.title;
    }
  }

  // Fallback: extract the first clause / sentence
  const sentenceDelimiter = /[。！？!?\n]/;
  const firstSentence = cleaned.split(sentenceDelimiter)[0]?.trim() || cleaned;

  // Clean trailing punctuation
  const trimmedSentence = firstSentence.replace(/[,，;；:：\s]+$/, "");

  // If concise enough, return directly
  if (trimmedSentence.length >= 4 && trimmedSentence.length <= 28) {
    return trimmedSentence;
  }

  // If longer than 28 chars, try taking first sub-clause before comma
  if (trimmedSentence.length > 28) {
    const clauseDelimiter = /[,，;；]/;
    const firstClause = trimmedSentence.split(clauseDelimiter)[0]?.trim();
    if (firstClause && firstClause.length >= 6 && firstClause.length <= 26) {
      return firstClause;
    }
    return `${trimmedSentence.slice(0, 24)}...`;
  }

  return trimmedSentence || fallbackTitle;
}
