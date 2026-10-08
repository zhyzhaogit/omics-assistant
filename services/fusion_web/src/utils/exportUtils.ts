/**
 * Client-facing bioinformatics figure and data export utilities.
 * Pure DOM/browser standard implementation, zero external runtime dependencies.
 */

export function downloadSvgElement(svgElement: SVGSVGElement, filename: string): void {
  if (!svgElement) return;

  const serializer = new XMLSerializer();
  let source = serializer.serializeToString(svgElement);

  // Ensure standard SVG XML namespaces are present
  if (!source.includes('xmlns="http://www.w3.org/2000/svg"')) {
    source = source.replace(/^<svg/, '<svg xmlns="http://www.w3.org/2000/svg"');
  }
  if (!source.includes('xmlns:xlink="http://www.w3.org/1999/xlink"')) {
    source = source.replace(/^<svg/, '<svg xmlns:xlink="http://www.w3.org/1999/xlink"');
  }

  // Prepend XML declaration
  const fullSvg = '<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n' + source;
  const blob = new Blob([fullSvg], { type: "image/svg+xml;charset=utf-8" });
  const url = URL.createObjectURL(blob);

  const downloadLink = document.createElement("a");
  downloadLink.href = url;
  downloadLink.download = filename.endsWith(".svg") ? filename : `${filename}.svg`;
  document.body.appendChild(downloadLink);
  downloadLink.click();
  document.body.removeChild(downloadLink);
  URL.revokeObjectURL(url);
}

export function downloadCsvString(csvContent: string, filename: string): void {
  if (!csvContent) return;

  const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);

  const downloadLink = document.createElement("a");
  downloadLink.href = url;
  downloadLink.download = filename.endsWith(".csv") ? filename : `${filename}.csv`;
  document.body.appendChild(downloadLink);
  downloadLink.click();
  document.body.removeChild(downloadLink);
  URL.revokeObjectURL(url);
}
