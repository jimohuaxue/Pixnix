import { api, bookFile, fail, type Paper, type Suggestion } from "./core";
export async function importFiles(
  files: File[],
  folder: string,
  busy: (s: string) => void,
  attachment?: { pid: string; part: string; label: string; source: string; expectedMain?: string },
  tags: string[] = [],
  project?: string,
  bookCollection = "",
) {
  let count = 0,
    skip = 0,
    last = "";
  const failures: string[] = [];
  const suggestions: Suggestion[] = [];
  for (const f of files) {
    try {
      busy("正在导入 " + f.name);
      const data = new FormData();
      data.append("file", f);
      if (bookFile(f.name)) data.append("bookCollection", bookCollection);
      else data.append("collection", folder);
      if (project) data.append("project", project);
      for (const t of tags) data.append("tags", t);
      if (attachment) {
        data.append("pid", attachment.pid);
        data.append("part", attachment.part);
        data.append("label", attachment.label);
        data.append("source", attachment.source);
        if (attachment.expectedMain) data.append("expectedMain", attachment.expectedMain);
      }
      if (!attachment && /\.(bib|ris)$/i.test(f.name)) {
        const r = await api<{ ids: string[]; skipped: number; suggestions: Omit<Suggestion, "filename">[] }>("import", data);
        for (const offer of r.suggestions || []) suggestions.push({ ...offer, filename: f.name });
        count += r.ids.length;
        skip += r.skipped;
      } else {
        const p = await api<Paper>("files", data);
        last = p.id;
        count++;
      }
    } catch (e) {
      failures.push(f.name + "：" + fail(e));
    }
    if (attachment) break;
  }
  const info = `已添加 ${count} 项` + (skip ? `，跳过 ${skip} 项重复记录` : "");
  return { info, count, failures, last, suggestions };
}
