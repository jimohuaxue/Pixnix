import { useState, useRef, useEffect } from "react";
import {
  ChevronUp,
  ChevronDown,
  ArrowUp,
  Trash2,
  Copy,
  X,
  Sparkles,
  MessageCircle,
  Settings2,
  CornerUpLeft,
} from "lucide-react";
import {
  useDesk,
  api,
  modelTarget,
  modelHint,
  fail,
  Busy,
  type Chat,
  type Doc,
  type Mark,
  type Paper,
} from "./core";
import { Text } from "./Text";
import Split from "./Split";
import { PdfTurn } from "./PdfChat";
import type { Destination } from "./PdfPages";
export default function ChatBox({
  paper,
  doc,
  current,
  selection,
  clear,
  update,
  goto,
  jumpPdf,
}: {
  paper: Paper;
  doc: Doc;
  current: () => string;
  selection: Mark | null;
  clear: () => void;
  update: (turn?: Chat) => void;
  goto: (doc: string, id: string) => void;
  jumpPdf: (doc:string, dest:Destination) => void;
}) {
  const { cfg, toast, pop } = useDesk(),
    [open, toggle] = useState(false),
    [question, set] = useState(""),
    [pending, wait] = useState(""),
    [err, error] = useState("");
  const input = useRef<HTMLTextAreaElement>(null),
    log = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (selection) {
      toggle(true);
      input.current?.focus();
    }
  }, [selection]);
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [pending, paper.chats.length, open]);
  async function send() {
    const text = question.trim();
    if (!text || pending) return;
    if (!cfg.configured) return toast(modelHint(cfg));
    if (!confirm(`发送至 ${cfg.active} · ${cfg.base}\n将发送问题、论文标题、选文或当前段落、相关片段和近期对话。可能产生费用。${cfg.base.startsWith("http:") ? "当前连接为 HTTP 明文。" : ""}\n确认发送？`)) return;
    toggle(true);
    wait(text);
    set("");
    error("");
    try {
      const turn = await api<Chat>("ask", {
        ...modelTarget(cfg),
        question: text,
        doc: doc.id,
        block: selection?.block || current(),
        quote: selection?.quote || "",
      });
      update(turn);
      clear();
    } catch (e) {
      set(text);
      error(fail(e));
    } finally {
      wait("");
    }
  }
  async function erase() {
    if (confirm("清空这篇论文的全部对话？")) {
      try {
        await api("papers/" + paper.id + "/chats", undefined, "DELETE");
        update();
      } catch (e) {
        toast(fail(e));
      }
    }
  }
  const chats = paper.chats;
  return (
    <div className={"chatdock " + (open ? "expanded" : "")}>
      {open && (
        <>
          <Split name="chat" />
          <div className="row chathead">
            <Sparkles />
            <b>论文对话</b>
            <button className="light" onClick={() => pop({ kind: "settings" })}>
              {cfg.active}
              <Settings2 className="small" />
            </button>
            <div className="grow" />
            <button
              title="清空对话"
              disabled={!chats.length || !!pending}
              onClick={erase}
            >
              <Trash2 />
            </button>
            <button title="收起对话" onClick={() => toggle(false)}>
              <ChevronDown />
            </button>
          </div>
          <div className="transcript scroll" ref={log}>
            {!chats.length && !pending && !err && (
              <div className="chatempty">
                <b>{selection ? "围绕选中内容提问" : "想从哪里开始？"}</b>
                <div className="row wrap">
                  {[
                    "概括这段的核心观点",
                    "解释这里的专业术语",
                    "这段的结论有哪些前提？",
                  ].map((q) => (
                    <button
                      className="border"
                      key={q}
                      onClick={() => {
                        set(q);
                        input.current?.focus();
                      }}
                    >
                      {q}
                    </button>
                  ))}
                </div>
                <p className="note">
                  {cfg.configured ? "发送前会确认所用的 API 和资料范围。" : modelHint(cfg)}
                </p>
              </div>
            )}
            {chats.map((t) => t.pdfSources ? <PdfTurn key={t.id} turn={t} jump={jumpPdf}/> : (
              <div key={t.id} className="turn">
                {t.quote && (
                  <button
                    className="quoteline"
                    onClick={() => goto(t.doc, t.block)}
                  >
                    <CornerUpLeft />
                    <span className="truncate">{t.quote}</span>
                  </button>
                )}
                <div className="question">{t.question}</div>
                <div className="answer">
                  <Text value={t.answer} />
                </div>
                <div className="row wrap tight note">
                  <span>{t.model} · 上下文</span>
                  {t.sources.map((id) => (
                    <button
                      key={id}
                      onClick={() => goto(t.doc, id)}
                      className="tag"
                    >
                      {paper.docs
                        .find((d) => d.id === t.doc)
                        ?.blocks.find((b) => b.id === id)?.label || id}
                    </button>
                  ))}
                  <button
                    title="复制回答"
                    onClick={() =>
                      navigator.clipboard
                        .writeText(t.answer)
                        .then(() => toast("已复制回答"))
                    }
                  >
                    <Copy className="small" />
                  </button>
                </div>
              </div>
            ))}
            {pending && (
              <>
                <div className="question">{pending}</div>
                <Busy text="正在阅读相关段落…" />
              </>
            )}
            {err && <div className="error">{err}</div>}
          </div>
        </>
      )}
      {selection && (
        <div className="row quotechip">
          <span className="grow truncate">{selection.quote}</span>
          <button title="移除选文" onClick={clear}>
            <X />
          </button>
        </div>
      )}
      <div className="row composer">
        <button
          className="chatmark"
          title={open ? "隐藏对话" : "展开对话"}
          onClick={() => toggle(!open)}
        >
          <Sparkles />
          <span className="notphone">问 AI</span>
        </button>
        <span className="sep" />
        <textarea
          rows={1}
          ref={input}
          value={question}
          onChange={(e) => set(e.target.value)}
          onKeyDown={(e) => {
            if (
              e.key === "Enter" &&
              !e.shiftKey &&
              !e.nativeEvent.isComposing
            ) {
              e.preventDefault();
              send();
            }
          }}
          placeholder="就这篇论文提问…"
          disabled={!!pending}
        />
        {!open && (
          <button
            className="chatcount"
            title="对话记录"
            onClick={() => toggle(true)}
          >
            <MessageCircle />
            {chats.length || <span className="desk">对话记录</span>}
            <ChevronUp className="small" />
          </button>
        )}
        <button
          title="发送"
          className="primary send"
          disabled={!question.trim() || !!pending}
          onClick={send}
        >
          <ArrowUp />
        </button>
      </div>
    </div>
  );
}
