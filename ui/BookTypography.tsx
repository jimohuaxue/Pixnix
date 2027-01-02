import { useState } from "react";
import "@fontsource/noto-serif-sc/400.css";
import "@fontsource/noto-sans-sc/400.css";
import "@fontsource/lxgw-wenkai/400.css";
import "@fontsource/ma-shan-zheng/400.css";

const families = [
  ["系统字体", "var(--sans)"], ["思源宋体", "'Noto Serif SC', serif"],
  ["思源黑体", "'Noto Sans SC', sans-serif"], ["霞鹜文楷", "'LXGW WenKai', serif"],
  ["马善政楷体", "'Ma Shan Zheng', cursive"], ["西文衬线", "var(--serif)"],
];
// Detect installed faces only. These names are not distributed as font files.
const local = [
  "宋体", "楷体", "仿宋", "华文中宋", "苹方-简", "微软雅黑", "Noto Serif CJK SC", "Noto Sans CJK SC",
  "方正宋三", "方正悠宋", "方正兰亭黑", "方正兰亭圆", "方正盛世楷书", "方正聚珍新仿",
  "仓耳今楷04", "仓耳今楷05", "仓耳玄三04", "仓耳玄三05", "仓耳云黑04", "仓耳云黑05", "仓耳明楷04", "仓耳明楷05",
  "仓耳状元楷", "仓耳兰楷", "仓耳玉楷", "仓耳华新", "京华老宋体", "寒蝉活宋体", "汉仪空山楷", "汇文正楷", "寒蝉正楷体", "AI楷",
];
const safe = (name:string) => /^[\p{L}\p{N} \-_.]{1,80}$/u.test(name);

export type Typography = { size: number; font: string; leading: number; spacing: number; margin: number };
export function fontFamily(name: string) {
  return families.find(f => f[0] === name)?.[1] || (safe(name) ? `'${name}', var(--serif)` : "var(--serif)");
}
export function loadTypography(size: number): Typography {
  const out = { size: Number(localStorage.getItem("book-size")) || size, font:"系统字体", leading:1.9, spacing:.85, margin:5 };
  try {
    const saved = JSON.parse(localStorage.getItem("book-type") || "{}");
    if (typeof saved.font === "string" && safe(saved.font)) out.font = saved.font;
    if (saved.leading >= 1.3 && saved.leading <= 2.6) out.leading = Number(saved.leading);
    if (saved.spacing >= 0 && saved.spacing <= 2) out.spacing = Number(saved.spacing);
    if (saved.margin >= 1 && saved.margin <= 12) out.margin = Number(saved.margin);
  } catch { /* Use the global reading size for a new profile. */ }
  out.size = Math.min(42, Math.max(12,out.size));
  return out;
}

export default function BookTypography({ value, change }: {
  value: Typography; change: (patch: Partial<Typography>) => void;
}) {
  const [custom, set] = useState("");
  const [message, warn] = useState("");
  const [available, add] = useState<string[]>(() => {
    const ctx = document.createElement("canvas").getContext("2d");
    if (!ctx) return [];
    const width = (name: string) => {
      ctx.font = `40px ${name}`;
      return ctx.measureText("山水有相逢 Qi12MW").width;
    };
    return local.filter(name => ["serif", "monospace"].some(f => width(`'${name}', ${f}`) !== width(f)));
  });
  async function useLocal() {
    const name = custom.trim();
    if (!safe(name)) return warn("请输入字体名称，不是文件路径。");
    try {
      const face = new FontFace(name, `local('${name}')`);
      await face.load();
      document.fonts.add(face);
      add(old => [...new Set([...old, name])]);
      change({font:name}); set(""); warn("");
    } catch { warn("未找到本机字体，请填写已安装的字体全名。"); }
  }
  function option(label: string) {
    return <button key={label} style={{fontFamily:fontFamily(label)}} aria-pressed={value.font===label}
      onClick={()=>change({font:label})}>{label}</button>;
  }
  function range(label: string, key: "size"|"leading"|"spacing"|"margin", min:number, max:number, step:number, unit:string) {
    return <label className="bookRange"><span>{label}</span><output>{value[key]}{unit}</output>
      <input type="range" aria-label={label} min={min} max={max} step={step} value={value[key]}
        onChange={e=>change({[key]:e.currentTarget.valueAsNumber})}/></label>;
  }
  return <div className="typeTools">
    {range("字号大小", "size", 12, 42, 1, " px")}
    <h4>内置字体</h4><div className="bookChoices">{families.map(([label])=>option(label))}</div>
    <h4>本机字体</h4>
    <div className="bookChoices">{available.map(option)}</div>
    <form className="row" onSubmit={e=>{e.preventDefault(); void useLocal();}}>
      <input className="grow" aria-label="本机字体名称" placeholder="已安装的字体名称" value={custom} onChange={e=>set(e.target.value)} />
      <button className="border" disabled={!custom.trim()}>使用</button>
    </form>
    {message && <p role="alert" className="error">{message}</p>}
    {range("行距", "leading", 1.3, 2.6, .1, " 倍")}
    {range("段距", "spacing", 0, 2, .05, " em")}
    {range("左右留白", "margin", 1, 12, 1, "%")}
  </div>;
}
