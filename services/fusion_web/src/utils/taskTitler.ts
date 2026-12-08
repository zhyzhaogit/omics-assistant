/**
 * Instant placeholder task title helper for Omics Assistant.
 * Extracts a clean, prefix-stripped first clause from raw user prompts for
 * immediate optimistic display before the backend async LLM title completes.
 */

const CONVERSATIONAL_PREFIXES = [
  // Chinese prefixes
  /^(?:请(?:直接|帮我|协助|指导|完成|执行|进行|做|对)?|帮我(?:做一下|分析一下|运行一下|执行一下)?|麻烦(?:帮我)?|我想(?:要)?|需要(?:对|进行)?|进行一次|执行一次|开始一次|关于|针对)\s*/i,
  /^(?:任务[:：]|要求[:：]|分析目标[:：]|[0-9]+[、.．:]\s*)+/i,
  // English prefixes
  /^(?:please\s+(?:help\s+me\s+)?(?:to\s+)?(?:do|run|perform|execute|analyze|generate|create)?|can\s+you\s+(?:please\s+)?(?:help\s+me\s+)?|could\s+you|i\s+want\s+to|i\s+need\s+to|run\s+a|perform\s+a|analyze\s+the|workflow\s+for)\s+/i,
];

export function summarizeTaskTitle(
  rawPrompt: string | null | undefined,
  fallbackTitle = "未命名分析任务",
): string {
  if (!rawPrompt || !rawPrompt.trim()) return fallbackTitle;

  let cleaned = rawPrompt.replace(/\s+/g, " ").trim();
  for (const prefix of CONVERSATIONAL_PREFIXES) {
    cleaned = cleaned.replace(prefix, "").trim();
  }

  const firstSentence = cleaned.split(/[。！？!?\n]/)[0]?.trim() || cleaned;
  const trimmedSentence = firstSentence.replace(/[,，;；:：.\s]+$/, "");
  if (!trimmedSentence) return fallbackTitle;

  const hasCjk = /[\u4e00-\u9fff]/.test(trimmedSentence);
  const maxLen = hasCjk ? 36 : 64;
  if (trimmedSentence.length <= maxLen) {
    return trimmedSentence;
  }
  return `${trimmedSentence.slice(0, maxLen - 1).replace(/[,，;；:：.\s]+$/, "")}…`;
}
