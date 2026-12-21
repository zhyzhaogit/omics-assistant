export const SANDBOX_HTML_CSP =
  "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:;";

const CSP_META_TAG = `<meta http-equiv="Content-Security-Policy" content="${SANDBOX_HTML_CSP}" />`;

export function wrapSandboxedHtmlDoc(html: string): string {
  if (/<head(?:\s[^>]*)?>/i.test(html)) {
    return html.replace(/<head(?:\s[^>]*)?>/i, (match) => `${match}${CSP_META_TAG}`);
  }
  return `<!doctype html><html><head>${CSP_META_TAG}</head><body>${html}</body></html>`;
}
