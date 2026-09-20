import React, { useEffect, useMemo, useRef, useState } from "react";
import { Bot, MessageCircle, Send, X } from "lucide-react";
import ReactMarkdown from "react-markdown";
import { useLocation } from "react-router-dom";
import { api } from "@/api/client";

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

  useEffect(() => {
    if (!open) return;
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, sending, open]);

  useEffect(() => {
    if (open) window.setTimeout(() => inputRef.current?.focus(), 120);
  }, [open]);

  async function sendMessage() {
    const message = input.trim();
    if (!message || sending) return;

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
    if (event.key === "Enter" && !event.shiftKey) {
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
            <button type="submit" disabled={sending || !input.trim()} aria-label="傳送訊息">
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
