import { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";

declare global {
  interface Window {
    pixnixDesktop?: {
      version: string;
      check(): Promise<string>;
      onProgress(fn: (percent: number) => void): () => void;
    };
  }
}

export default function DesktopUpdates() {
  const desk = window.pixnixDesktop;
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  useEffect(() => desk?.onProgress(percent => setMessage(`正在下载更新 · ${percent}%`)), [desk]);
  if (!desk) return null;
  async function check() {
    if (!desk || busy) return;
    setBusy(true);
    setMessage("正在检查 GitHub 稳定版本…");
    try {
      setMessage(await desk.check());
    } catch {
      setMessage("检查失败，请稍后重试。");
    } finally {
      setBusy(false);
    }
  }
  return <section>
    <div className="row space wrap">
      <h3>Pixnix 桌面版 · {desk.version}</h3>
      <button className="border" onClick={check} disabled={busy}>
        <RefreshCw className={busy ? "spin" : ""}/>检查更新
      </button>
    </div>
    <small role="status">{message || "只在点击时连接 GitHub 检查稳定版。确认后才下载安装包，不发送文献和设置。"}</small>
  </section>;
}
