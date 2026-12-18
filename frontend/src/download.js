/** Small client-side file helpers for CSV / JSON exports. */

export function safeFilename(value) {
  return (
    String(value || "")
      .replace(/[^a-z0-9._-]+/gi, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 80) || "kangrinav"
  );
}

/** Trigger a browser download for a text payload. */
export function downloadFile(filename, text, mime = "text/plain") {
  const blob = new Blob([text], { type: `${mime};charset=utf-8` });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.rel = "noopener";
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** RFC-4180-style CSV. Rows are arrays of cells; numbers and nulls are fine. */
export function toCsv(rows) {
  const esc = (cell) => {
    if (cell == null) return "";
    const s = String(cell);
    return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  return `${rows.map((row) => row.map(esc).join(",")).join("\r\n")}\r\n`;
}
