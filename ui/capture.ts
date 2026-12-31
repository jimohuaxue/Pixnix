import type { Paper } from "./core";

export type Capture = Partial<Paper> & { pdf?: string };

function clean(value: string) {
  try {
    const u = new URL(value);
    if (!/^https?:$/.test(u.protocol) || u.username || u.password) return "";
    u.search = u.hash = "";
    return u.href;
  } catch { return ""; }
}

// Anyone can construct a fragment: never accept IDs, project membership, actions,
// HTML, file contents or settings. History cleanup happens before any API call.
export function takeCapture(): Capture | null {
  const prefix = "#/capture/";
  if (!location.hash.startsWith(prefix)) return null;
  const encoded = location.hash.slice(prefix.length);
  history.replaceState(null, "", "#/library");
  if (encoded.length > 120000) throw Error("采集内容过长");
  const data = JSON.parse(decodeURIComponent(encoded));
  if (!data || typeof data !== "object" || Array.isArray(data)) throw Error("无效题录");
  const text = (field: string, limit: number) => typeof data[field] === "string"
    ? data[field].trim().replace(/\s+/g, " ").slice(0, limit) : "";
  const url = clean(text("url", 2048));
  if (!url) throw Error("来源网址无效");
  const pdf = clean(text("pdf", 2048));
  return {
    itemType: data.itemType === "conference" || data.itemType === "preprint" ? data.itemType : "journal",
    publisher: text("publisher",400), archive: text("archive",100), eprint: text("eprint",100),
    title: text("title", 2000), authors: text("authors", 4000), journal: text("journal", 400),
    year: text("year", 4), volume: text("volume", 80), issue: text("issue", 80), pages: text("pages", 100),
    doi: text("doi", 512), url, pdf: pdf.startsWith("https://") ? pdf : "",
  };
}
