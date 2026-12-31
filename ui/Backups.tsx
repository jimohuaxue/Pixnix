import { useState, useEffect, type FormEvent } from "react";
import { Download, ShieldCheck, DatabaseBackup, RefreshCw } from "lucide-react";
import { api, fail, Busy, Modal } from "./core";

type Options = {
  available: boolean;
  remotes: { name: string; type: string }[];
};
type Receipt = { name: string; size: number; sha256: string };
const kinds = {
  local: "本地目录 / 同步盘 / 已挂载的 NAS",
  smb: "SMB / CIFS 共享",
  sftp: "SFTP",
  webdav: "WebDAV / Nextcloud / 坚果云",
  s3: "S3 / MinIO / R2 / OSS / COS",
  remote: "网盘与其他 rclone 连接",
};
type Kind = keyof typeof kinds;
const hints: Record<Kind, string> = {
  local:
    "选择服务器上的已有目录，填写绝对路径。同步盘的云端同步状态请在网盘客户端查看。",
  smb: "填写 SMB 共享名和其中的文件夹，例如 Papers/Pixnix。",
  sftp: "相对路径从登录目录开始。请先核实主机公钥并写入 data/known_hosts 或 ~/.ssh/known_hosts。密钥登录可使用已配置的 rclone 连接。",
  webdav: "填写完整的 WebDAV 根地址。建议使用服务商提供的应用专用密码。",
  s3: "请预先创建存储桶，目标目录以桶名开头。适用于支持路径式访问的 S3 兼容服务。",
  remote:
    "支持 OneDrive、Google Drive、Dropbox、Box、华为云盘等 rclone 可连接的存储。在本机完成授权后刷新连接列表。",
};

export default function Backups({ close }: { close: () => void }) {
  const [kind, pick] = useState<Kind>("local"),
    [options, load] = useState<Options>(),
    [message, error] = useState(""),
    [working, busy] = useState(false),
    [result, receipt] = useState<Receipt>(),
    [http, plain] = useState(false);
  async function refresh() {
    error("");
    try {
      load(await api<Options>("backups"));
    } catch (e) {
      error(fail(e));
    }
  }
  useEffect(() => {
    refresh();
  }, []);
  async function run(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (working) return;
    const form = e.currentTarget;
    const data = Object.fromEntries(new FormData(form));
    if (
      kind !== "local" &&
      !confirm(
        "即将把完整文献库（包括原稿、译文、批注和对话）发送到选定的存储。请核对目标与权限，确认继续？",
      )
    )
      return;
    busy(true);
    error("");
    receipt(undefined);
    try {
      const snapshot = await api<Receipt>("backups", {
        ...data,
        kind,
        allowHttp: data.allowHttp === "on",
        port: data.port ? Number(data.port) : null,
      });
      receipt(snapshot);
    } catch (e) {
      error(fail(e));
    } finally {
      const input = form.elements.namedItem("secret");
      if (input instanceof HTMLInputElement) input.value = "";
      busy(false);
    }
  }
  const service = kind === "sftp" || kind === "smb",
    url = kind === "webdav" || kind === "s3";
  return (
    <Modal title="备份文献库" close={() => !working && close()} wide>
      <div className="stack">
        <div className="row space wrap box">
          <div className="grow">
            <b>完整快照 · SQLite</b>
            <p className="note">
              含分类、标签、附件、批注、已保存的 Typst
              笔记、译文、对话和已添加的引用样式。模型密钥和存储配置不会打包。
            </p>
          </div>
          <a className="button border" href="/api/backup" download>
            <Download />
            下载到本机
          </a>
        </div>
        <label className="field">
          备份方式
          <select
            disabled={working}
            value={kind}
            onChange={(e) => {
              pick(e.target.value as Kind);
              error("");
              receipt(undefined);
              plain(false);
            }}
          >
            {Object.entries(kinds).map(([id, name]) => (
              <option key={id} value={id}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <form
          className="stack"
          key={kind}
          onSubmit={run}
          onChange={() => {
            receipt(undefined);
            error("");
          }}
        >
          <fieldset className="stack backupFields" disabled={working}>
            {kind === "remote" && (
              <>
                <div className="row">
                  <label className="field grow">
                    网盘连接
                    <select name="remote" required>
                      <option value="">选择已授权的连接</option>
                      {options?.remotes.map((r) => (
                        <option key={r.name} value={r.name}>
                          {r.name} · {r.type}
                        </option>
                      ))}
                    </select>
                  </label>
                  <button type="button" className="border" onClick={refresh}>
                    <RefreshCw />
                    刷新
                  </button>
                </div>
                <p className="note">
                  在项目目录运行{" "}
                  <code>.tools/rclone config --config ./data/rclone.conf</code>
                  ，按提示选择网盘并授权。设置了 PIXNIX_HOME 时请用它替换
                  ./data。切换文献库位置不会移动网盘配置。
                </p>
              </>
            )}
            {service && (
              <div className="grid">
                <label className="field">
                  主机名或 IP
                  <input name="host" required placeholder="nas.local" />
                </label>
                <label className="field">
                  端口
                  <input
                    name="port"
                    type="number"
                    min={1}
                    max={65535}
                    defaultValue={kind === "sftp" ? 22 : 445}
                  />
                </label>
              </div>
            )}
            {url && (
              <label className="field">
                服务地址
                <input
                  name="url"
                  type="url"
                  required
                  placeholder={
                    kind === "s3"
                      ? "https://s3.example.org"
                      : "https://dav.example.org/dav/"
                  }
                  onChange={(e) =>
                    plain(/^http:\/\//i.test(e.target.value.trim()))
                  }
                />
              </label>
            )}
            {http && (
              <label className="row error">
                <input name="allowHttp" type="checkbox" required />
                我了解 HTTP 明文传输的风险，确认使用此地址
              </label>
            )}
            {kind === "webdav" && (
              <label className="field">
                服务类型
                <select name="vendor">
                  {[
                    "other",
                    "nextcloud",
                    "owncloud",
                    "infinitescale",
                    "sharepoint",
                    "fastmail",
                    "rclone",
                  ].map((v) => (
                    <option key={v} value={v}>
                      {v === "other" ? "通用 WebDAV" : v}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {kind === "s3" && (
              <label className="field">
                区域
                <input name="region" placeholder="us-east-1" />
              </label>
            )}
            {kind === "smb" && (
              <label className="field">
                域或工作组
                <input name="domain" placeholder="WORKGROUP" />
              </label>
            )}
            {(service || url) && (
              <div className="grid">
                <label className="field">
                  {kind === "s3" ? "Access Key" : "用户名"}
                  <input
                    name="user"
                    autoComplete="off"
                    required={kind !== "webdav"}
                  />
                </label>
                <label className="field">
                  {kind === "s3" ? "Secret Key" : "密码 / 应用密码"}
                  <input
                    name="secret"
                    type={"pass" + "word"}
                    autoComplete="off"
                    required={kind === "sftp" || kind === "s3"}
                  />
                </label>
              </div>
            )}
            <label className="field">
              目标目录
              <input
                name="path"
                required
                placeholder={
                  kind === "local"
                    ? "/mnt/backup/Pixnix"
                    : kind === "s3"
                      ? "bucket/Pixnix"
                      : kind === "smb"
                        ? "Share/Pixnix"
                        : "Pixnix"
                }
              />
            </label>
            <p className="note">{hints[kind]}</p>
          </fieldset>
          {options && !options.available && kind !== "local" && (
            <p className="error">
              请先在项目目录运行 bash setup-backup.sh 安装 rclone。
            </p>
          )}
          <div className="row wrap foot">
            <div className="note grow">
              每次保留新版本，备份文件未加密。远程校验会下载一份副本。此处填写的密码仅用于本次传输。
            </div>
            <button
              className="primary"
              disabled={
                working ||
                (kind !== "local" &&
                  (!options?.available ||
                    (kind === "remote" && !options.remotes.length)))
              }
            >
              <DatabaseBackup />
              开始备份
            </button>
          </div>
          {working && <Busy text="正在生成、传输并回读快照…" />}
          {message && (
            <div className="error" role="alert">
              {message}
            </div>
          )}
          {result && (
            <div className="box note" role="status">
              <b className="row">
                <ShieldCheck />
                回读校验通过
              </b>
              {result.name} · {result.size.toLocaleString()} 字节
              <br />
              SHA-256　{result.sha256}
            </div>
          )}
        </form>
      </div>
    </Modal>
  );
}
