import React, { useEffect, useMemo, useRef, useState } from "react";
import { Bot, MessageCircle, Mic, Square, Loader2, Send, X } from "lucide-react";
import ReactMarkdown from "react-markdown";
import { useLocation } from "react-router-dom";
import { api } from "@/api/client";
import { useVoiceInput } from "@/hooks/useVoiceInput";

const SESSION_KEY = "ssas_chat_session_id";

const welcomeMessage = {
  role: "assistant",
  content:
    "您好，我是 **AI-SSAS 安全分析助理**。您可以詢問系統操作、軌跡資料、交通衝突，或 TTC、PET、DRAC 等安全指標。",
};

function createSessionId() {
  if (window.crypto?.randomUUID) return `ssas-${window.crypto.randomUUID()}`;
  return `ssas-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

function getSessionId() {
  const existing = window.localStorage.getItem(SESSION_KEY);
  if (existing) return existing;
  const created = createSessionId();
  window.localStorage.setItem(SESSION_KEY, created);
  return created;
}

function MessageContent({ content }) {
  return (
    <ReactMarkdown
      skipHtml
      components={{
        a: ({ children, href }) => (
          <a href={href} target="_blank" rel="noopener noreferrer">
            {children}
          </a>
        ),
      }}
    >
      {content}
    </ReactMarkdown>
  );
}

export default function ChatWidget() {
  const location = useLocation();
  const isProjectResult = /^\/sites\/[^/]+\/projects\/[^/]+\/?$/.test(location.pathname);
  const [open, setOpen] = useState(false);
  const [input, setInput] = useState("");
  const [messages, setMessages] = useState([welcomeMessage]);
  const [sending, setSending] = useState(false);
  const sessionId = useMemo(getSessionId, []);
  const endRef = useRef(null);
  const inputRef = useRef(null);
  const voice = useVoiceInput(open, (text) => {
    setInput((current) => current ? `${current}${/\s$/.test(current) ? "" : " "}${text}` : text);
    inputRef.current?.focus();
  });

  useEffect(() => {
    if (!open) return;
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, sending, open]);

  useEffect(() => {
    if (open) window.setTimeout(() => inputRef.current?.focus(), 120);
  }, [open]);

  async function sendMessage() {
    const message = input.trim();
    if (!message || sending || voice.busy) return;

    setMessages((current) => [...current, { role: "user", content: message }]);
    setInput("");
    setSending(true);

    try {
      const result = await api.chat.send({
        message,
        session_id: sessionId,
        page_path: `${location.pathname}${location.search}`,
      });
      const answer = result.reply || result.answer || result.message || "已收到您的問題。";
      setMessages((current) => [...current, { role: "assistant", content: answer }]);
    } catch (error) {
      setMessages((current) => [
        ...current,
        {
          role: "assistant",
          content: error.message || "AI 服務目前無法回覆，請稍後再試。",
          error: true,
        },
      ]);
    } finally {
      setSending(false);
    }
  }

  function handleKeyDown(event) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      sendMessage();
    }
  }

  return (
    <aside className={`ssas-chat-widget ${open ? "ssas-chat-widget--open" : ""}`}>
      {open && (
        <section className="ssas-chat-panel" aria-label="AI-SSAS 安全分析助理聊天視窗">
          <header className="ssas-chat-header">
            <div className="ssas-chat-heading">
              <span className="ssas-chat-heading-icon" aria-hidden="true">
                <Bot size={22} />
              </span>
              <div>
                <h2>AI-SSAS 安全分析助理</h2>
                <p><span aria-hidden="true" />線上服務</p>
              </div>
            </div>
            <button type="button" className="ssas-chat-close" onClick={() => setOpen(false)} aria-label="關閉聊天視窗">
              <X size={20} />
            </button>
          </header>

          <div className="ssas-chat-messages" aria-live="polite">
            {messages.map((message, index) => (
              <div className={`ssas-chat-row ssas-chat-row--${message.role}`} key={`${message.role}-${index}`}>
                {message.role === "assistant" && (
                  <span className="ssas-chat-avatar" aria-hidden="true"><Bot size={18} /></span>
                )}
                <div className={`ssas-chat-message ${message.error ? "ssas-chat-message--error" : ""}`}>
                  <MessageContent content={message.content} />
                </div>
              </div>
            ))}
            {sending && (
              <div className="ssas-chat-row ssas-chat-row--assistant">
                <span className="ssas-chat-avatar" aria-hidden="true"><Bot size={18} /></span>
                <div className="ssas-chat-message ssas-chat-message--loading">
                  <span /><span /><span />
                  <em>正在分析</em>
                </div>
              </div>
            )}
            <div ref={endRef} />
          </div>

          <div className="ssas-chat-voice-status" role="status" aria-live="polite">
            {voice.status === "permission" && "請允許瀏覽器使用麥克風…"}
            {voice.status === "recording" && "錄音中，點停止即可辨識。"}
            {voice.status === "transcribing" && "正在辨識國語／臺語，完成後會填入輸入框。"}
            {voice.error && <span className="text-red-600">{voice.error}</span>}
            {voice.busy && <button type="button" onClick={voice.cancel}>取消語音輸入</button>}
          </div>
          <form className="ssas-chat-composer" onSubmit={(event) => { event.preventDefault(); sendMessage(); }}>
            <textarea
              ref={inputRef}
              value={input}
              rows={2}
              placeholder="輸入您的問題…"
              aria-label="輸入聊天訊息"
              onChange={(event) => setInput(event.target.value)}
              onKeyDown={handleKeyDown}
            />
            <button
              type="button"
              className={`ssas-chat-mic ${voice.status === "recording" ? "ssas-chat-mic--recording" : ""}`}
              onClick={voice.status === "recording" ? voice.stop : voice.start}
              disabled={sending || ["permission", "transcribing"].includes(voice.status)}
              aria-label={voice.status === "recording" ? "停止錄音並辨識" : "語音輸入（國語／臺語）"}
              title={voice.status === "recording" ? "停止錄音並辨識" : "語音輸入（國語／臺語）"}
              aria-pressed={voice.status === "recording"}
            >
              {voice.status === "recording" ? <Square size={18} /> : voice.busy ? <Loader2 size={18} className="animate-spin" /> : <Mic size={18} />}
            </button>
            <button type="submit" disabled={sending || voice.busy || !input.trim()} aria-label="傳送訊息">
              <Send size={18} />
              <span>傳送</span>
            </button>
          </form>
          <p className="ssas-chat-notice">AI 回覆僅供分析輔助，重要判斷請核對原始資料。</p>
        </section>
      )}

      <div className="ssas-chat-launcher">
        {!open && !isProjectResult && <div className="ssas-chat-tip">需要協助嗎？問問 AI-SSAS</div>}
        <button
          type="button"
          className="ssas-chat-toggle"
          onClick={() => setOpen((current) => !current)}
          aria-label={open ? "收起 AI-SSAS 安全分析助理" : "開啟 AI-SSAS 安全分析助理"}
          aria-expanded={open}
        >
          {open ? <X size={24} /> : <MessageCircle size={27} />}
        </button>
      </div>
    </aside>
  );
}
