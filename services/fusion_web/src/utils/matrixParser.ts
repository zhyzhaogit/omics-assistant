export interface ParsedSample {
  sampleId: string;
  donor: string;
  condition: "control" | "treated";
  cellType?: string;
}

export interface MatrixParseResult {
  success: boolean;
  matrixType: "counts_matrix" | "sample_sheet" | "unknown";
  samples: ParsedSample[];
  error?: string;
}

const CONTROL_PATTERN = /(ctrl|control|con|mock|veh|dmso|0h|wt|baseline|untreat|normal|health)/i;
const TREATED_PATTERN = /(treat|dex|stim|drug|lps|ifn|il1|ko|kd|18h|mut|case|active)/i;
const DONOR_PATTERNS = [
  /([A-Z]\d{4,})/i,             // e.g. N61311, GSM12345
  /(donor[-_]?\d+)/i,          // e.g. Donor_1, donor-2
  /(patient[-_]?\d+)/i,        // e.g. Patient1, Patient_3
  /(subject[-_]?\d+)/i,        // e.g. Subject_1
  /(d\d+)(?:_|-|$)/i,          // e.g. D1, D2
];

function splitCsvLine(line: string, delimiter: string): string[] {
  const result: string[] = [];
  let current = "";
  let inQuotes = false;

  for (let i = 0; i < line.length; i++) {
    const char = line[i];
    if (char === '"') {
      inQuotes = !inQuotes;
    } else if (char === delimiter && !inQuotes) {
      result.push(current.trim().replace(/^["']|["']$/g, ""));
      current = "";
    } else {
      current += char;
    }
  }
  result.push(current.trim().replace(/^["']|["']$/g, ""));
  return result;
}

function detectDelimiter(firstLine: string): string {
  const tabCount = (firstLine.match(/\t/g) || []).length;
  const commaCount = (firstLine.match(/,/g) || []).length;
  return tabCount > commaCount ? "\t" : ",";
}

function inferCondition(text: string, fallbackToControl: boolean): "control" | "treated" {
  if (CONTROL_PATTERN.test(text)) return "control";
  if (TREATED_PATTERN.test(text)) return "treated";
  return fallbackToControl ? "control" : "treated";
}

function extractDonor(sampleId: string, defaultDonor: string): string {
  for (const regex of DONOR_PATTERNS) {
    const match = sampleId.match(regex);
    if (match && match[1]) {
      return match[1].toUpperCase();
    }
  }
  return defaultDonor;
}

export function parseSampleMatrixContent(content: string): MatrixParseResult {
  if (!content || !content.trim()) {
    return { success: false, matrixType: "unknown", samples: [], error: "文件内容为空" };
  }

  const lines = content.split(/\r?\n/).filter((l) => l.trim().length > 0);
  if (lines.length === 0) {
    return { success: false, matrixType: "unknown", samples: [], error: "文件缺少有效行" };
  }

  const delimiter = detectDelimiter(lines[0]);
  const headers = splitCsvLine(lines[0], delimiter);

  // Check if this is a sample sheet (metadata table)
  const isSampleCol = (h: string) => /^(sample_id|sampleid|sample_name|sample|run_accession|run|id|specimen)$/i.test(h);
  const isConditionCol = (h: string) => /^(condition|group|treatment|status|phenotype|arm)$/i.test(h);
  const isDonorCol = (h: string) => /^(donor|patient|subject|individual|pair|batch)$/i.test(h);

  const sampleIdx = headers.findIndex(isSampleCol);
  const conditionIdx = headers.findIndex(isConditionCol);
  const donorIdx = headers.findIndex(isDonorCol);

  if (sampleIdx !== -1 && conditionIdx !== -1 && lines.length > 1) {
    // Process as sample sheet
    const parsedSamples: ParsedSample[] = [];
    for (let i = 1; i < lines.length; i++) {
      const row = splitCsvLine(lines[i], delimiter);
      const rawId = row[sampleIdx]?.trim();
      if (!rawId) continue;

      const rawCondition = row[conditionIdx]?.trim() || "";
      const condition = inferCondition(rawCondition, i % 2 === 1);
      const rawDonor = donorIdx !== -1 ? row[donorIdx]?.trim() : "";
      const donor = rawDonor || extractDonor(rawId, `Donor_${i}`);

      parsedSamples.push({
        sampleId: rawId,
        condition,
        donor,
      });
    }

    if (parsedSamples.length < 2) {
      return { success: false, matrixType: "sample_sheet", samples: [], error: "样本元数据表中样本数量不足 2 例" };
    }

    return {
      success: true,
      matrixType: "sample_sheet",
      samples: parsedSamples,
    };
  }

  // Otherwise, process as counts matrix (first column is gene/feature, subsequent columns are samples)
  if (headers.length < 3) {
    return {
      success: false,
      matrixType: "unknown",
      samples: [],
      error: "矩阵列数过少，至少需要 1 个基因标识列和 2 个样本表达列",
    };
  }

  const sampleCols = headers.slice(1).filter((h) => h.length > 0);
  const halfCount = Math.ceil(sampleCols.length / 2);

  const parsedSamples: ParsedSample[] = sampleCols.map((colName, index) => {
    let condition: "control" | "treated";
    if (CONTROL_PATTERN.test(colName)) {
      condition = "control";
    } else if (TREATED_PATTERN.test(colName)) {
      condition = "treated";
    } else {
      condition = index < halfCount ? "control" : "treated";
    }

    // Try extracting donor from sample column name
    const donor = extractDonor(colName, `Donor_${(index % halfCount) + 1}`);

    return {
      sampleId: colName,
      donor,
      condition,
    };
  });

  return {
    success: true,
    matrixType: "counts_matrix",
    samples: parsedSamples,
  };
}
