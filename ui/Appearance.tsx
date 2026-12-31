import { useSyncExternalStore } from "react";
import { Check, Monitor, Moon, Sun, SunMoon } from "lucide-react";

const themes = [
  ["light", "浅色", Sun],
  ["dark", "深色", Moon],
  ["system", "跟随系统", Monitor],
] as const;

type Theme = (typeof themes)[number][0];
type PaperTone = "original" | "night" | "follow";
const key = "pixnix.theme";
const paperKey = "pixnix.pdfPaper";
const system = matchMedia("(prefers-color-scheme: dark)");
const listeners = new Set<() => void>();

function read(key: string) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function readAppearance() {
  const theme = read(key);
  const paper = read(paperKey);
  return {
    theme: theme === "light" || theme === "dark" ? theme : "system",
    paper: paper === "night" || paper === "follow" ? paper : "original",
  } as const;
}

let appearance = readAppearance();
function apply() {
  const { theme, paper } = appearance;
  const dark = theme === "system" ? system.matches : theme === "dark";
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  document.documentElement.dataset.paper = paper === "follow" ? (dark ? "night" : "original") : paper;
  document.querySelector('meta[name="theme-color"]')
    ?.setAttribute("content", dark ? "#151517" : "#ffffff");
  listeners.forEach((notify) => notify());
}

// Set the palette before the first React render, without remounting the reader.
apply();
system.addEventListener("change", apply);
window.addEventListener("storage", (event) => {
  if (event.key !== key && event.key !== paperKey && event.key !== null) return;
  appearance = readAppearance();
  apply();
});

function subscribe(notify: () => void) {
  listeners.add(notify);
  return () => { listeners.delete(notify); };
}

function choose(value: { theme: Theme } | { paper: PaperTone }) {
  appearance = { ...appearance, ...value };
  try {
    if ("theme" in value) localStorage.setItem(key, value.theme);
    else localStorage.setItem(paperKey, value.paper);
  } catch { /* Keep this tab usable even when browser storage is unavailable. */ }
  apply();
}

export function PaperSelector() {
  const paper = useSyncExternalStore(subscribe, () => appearance.paper);
  return (
    <label className="paperTone" title="PDF 纸张 · 核对图表颜色请用原色">
      <SunMoon aria-hidden="true" />
      <select
        aria-label="PDF 纸张"
        value={paper}
        onChange={(e) => choose({ paper: e.target.value as PaperTone })}
      >
        <option value="original">原色</option>
        <option value="night">夜间</option>
        <option value="follow">跟随界面</option>
      </select>
    </label>
  );
}

export default function Appearance() {
  const current = useSyncExternalStore(subscribe, () => appearance.theme);
  return (
    <section className="appearance">
      <div className="row space wrap">
        <h3>外观</h3>
        <small>即刻生效，仅保存在此浏览器</small>
      </div>
      <div className="themeChoices" role="group" aria-label="界面主题">
        {themes.map(([id, name, Icon]) => (
          <button type="button" key={id} aria-pressed={current === id} onClick={() => choose({ theme: id })}>
            <Icon aria-hidden="true" />
            {name}
            {current === id && <Check className="small" aria-hidden="true" />}
          </button>
        ))}
      </div>
      <div className="row space wrap">
        <div className="grow">
          <h3>PDF 纸张</h3>
          <small>夜间模式会改变图表配色。核对颜色时，请切回原色。</small>
        </div>
        <PaperSelector />
      </div>
    </section>
  );
}
