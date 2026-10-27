import { useEffect, useRef, useState, useSyncExternalStore, type FC, type ReactNode } from "react";
import { leafHeading } from "@/chat/adapter";
import { navigateInSite } from "@/chat/navigate";
import { parseSSE } from "@/chat/sse";
import { formatUsage, type Usage } from "@/chat/usage";
import { mintlifyPrimary } from "@/mintlify";
import { highlight, SEARCH_API, SEARCH_LIMIT, type SearchHit } from "./client";

type SearchState = { open: boolean; initialQuery?: string };

let state: SearchState = { open: false };
const listeners = new Set<() => void>();

function setState(next: SearchState) {
  state = next;
  for (const listener of listeners) listener();
}

export const searchModal = {
  get: () => state,
  subscribe: (listener: () => void) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  },
  open: (initialQuery?: string) => {
    if (!state.open) setState({ open: true, initialQuery });
  },
  close: () => setState({ open: false }),
};

const CHAT_API = "/sun/chat/api";
const RECENT_KEY = "sundocs-recent-searches";
const AI_WAIT_MS = 1000;

type Source = { n: number; title: string; heading: string; path: string; url: string };

function readRecent(): string[] {
  try {
    const parsed = JSON.parse(localStorage.getItem(RECENT_KEY) || "[]");
    return Array.isArray(parsed) ? parsed.filter((item) => typeof item === "string").slice(0, 6) : [];
  } catch {
    return [];
  }
}

function saveRecent(query: string) {
  const next = [query, ...readRecent().filter((item) => item !== query)].slice(0, 6);
  localStorage.setItem(RECENT_KEY, JSON.stringify(next));
}

function resultTitle(path: string): string {
  const parts = path.split("/").filter(Boolean);
  const rest = parts.length > 1 ? parts.slice(1) : parts;
  const last = rest.length - 1;
  rest[last] = (rest[last] || path).replace(/\.(md|mdx)$/i, "");
  return rest.join("/");
}

function sourceLabel(source: Source): string {
  const place = resultTitle(source.path);
  const parts = source.heading.split(" > ").map((part) => part.trim()).filter(Boolean);
  const file = place.split("/").pop();
  const rest = parts.filter((part, index) => !(index === 0 && (part === file || part === source.title)));
  return rest.length ? `${place} > ${rest.join(" > ")}` : place;
}

function onePerDocument(hits: SearchHit[]): SearchHit[] {
  const seen = new Set<string>();
  return hits.filter((hit) => (seen.has(hit.path) ? false : (seen.add(hit.path), true)));
}

function Rich({ text, sources, onOpen }: { text: string; sources: Source[]; onOpen: (source: Source) => void }): ReactNode {
  const parts = text.split(/(\[\d{1,3}\]|\*\*[^*]+\*\*)/g);
  return (
    <>
      {parts.map((part, index) => {
        const cite = /^\[(\d{1,3})\]$/.exec(part);
        if (cite) {
          const n = Number(cite[1]);
          const source = sources.find((item) => item.n === n);
          if (!source) return <span key={index}>{part}</span>;
          return (
            <button key={index} type="button" className="sun-search-cite" title={source.title} onClick={() => onOpen(source)}>
              {n}
            </button>
          );
        }
        if (part.startsWith("**") && part.endsWith("**")) return <strong key={index}>{part.slice(2, -2)}</strong>;
        return <span key={index}>{part}</span>;
      })}
    </>
  );
}

export const SearchModal: FC = () => {
  const { open, initialQuery } = useSyncExternalStore(searchModal.subscribe, searchModal.get);
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<SearchHit[]>([]);
  const [active, setActive] = useState(0);
  const [answer, setAnswer] = useState("");
  const [sources, setSources] = useState<Source[]>([]);
  const [aiState, setAiState] = useState<"idle" | "wait" | "run" | "done" | "error">("idle");
  const [aiError, setAiError] = useState("");
  const [usage, setUsage] = useState<Usage | null>(null);
  const [answerOpen, setAnswerOpen] = useState(false);
  const [recent, setRecent] = useState<string[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);
  const shownRef = useRef<SearchHit[]>([]);
  const activeRef = useRef(0);
  shownRef.current = onePerDocument(hits);
  activeRef.current = active;

  useEffect(() => {
    if (!open) return;
    if (initialQuery) setQuery(initialQuery);
    setRecent(readRecent());
    const frame = window.requestAnimationFrame(() => inputRef.current?.focus());
    const onKey = (event: KeyboardEvent) => {
      if (event.isComposing || event.key === "Process") return;
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        searchModal.close();
        return;
      }
      const list = shownRef.current;
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        if (!list.length) return;
        event.preventDefault();
        event.stopPropagation();
        setActive((index) => {
          const current = Math.min(index, list.length - 1);
          return event.key === "ArrowDown" ? Math.min(list.length - 1, current + 1) : Math.max(0, current - 1);
        });
        return;
      }
      if (event.key !== "Enter" || !list.length) return;
      const target = event.composedPath()[0];
      if (target instanceof HTMLButtonElement || target instanceof HTMLAnchorElement) return;
      event.preventDefault();
      event.stopPropagation();
      const hit = list[Math.min(activeRef.current, list.length - 1)];
      searchModal.close();
      const leaf = hit.heading ? leafHeading(hit.heading) : "";
      window.setTimeout(() => navigateInSite(hit.url, undefined, leaf || undefined), 50);
    };
    window.addEventListener("keydown", onKey, true);
    return () => {
      window.cancelAnimationFrame(frame);
      window.removeEventListener("keydown", onKey, true);
    };
  }, [open, initialQuery]);

  useEffect(() => {
    const q = query.trim();
    if (!q) {
      setHits([]);
      return;
    }
    const ac = new AbortController();
    const timer = window.setTimeout(() => {
      void fetch(`${SEARCH_API}?q=${encodeURIComponent(q)}&limit=${SEARCH_LIMIT}`, { signal: ac.signal })
        .then((response) => response.json())
        .then((body: { hits?: SearchHit[] }) => {
          setHits(body.hits ?? []);
          setActive(0);
        })
        .catch(() => {
          if (!ac.signal.aborted) setHits([]);
        });
    }, 300);
    return () => {
      window.clearTimeout(timer);
      ac.abort();
    };
  }, [query]);

  useEffect(() => {
    const q = query.trim();
    setAnswer("");
    setSources([]);
    setUsage(null);
    setAnswerOpen(false);
    setAiError("");
    if (!q) {
      setAiState("idle");
      return;
    }
    setAiState("wait");
    const ac = new AbortController();
    const timer = window.setTimeout(() => {
      setAiState("run");
      void (async () => {
        try {
          const response = await fetch(CHAT_API, {
            method: "POST",
            headers: { "content-type": "application/json" },
            body: JSON.stringify({
              question: `按资料整理「${q}」的相关要点。`,
              history: [],
              channel: "search",
            }),
            signal: ac.signal,
          });
          if (!response.ok || !response.body) {
            const detail = await response.json().catch(() => null);
            throw new Error(typeof detail?.error === "string" ? detail.error : "回答失败");
          }
          let text = "";
          for await (const event of parseSSE(response.body)) {
            if (ac.signal.aborted) return;
            if (event.event === "sources" && Array.isArray(event.data?.sources)) setSources(event.data.sources);
            if (event.event === "usage" && event.data && typeof event.data.model === "string") setUsage(event.data);
            if (event.event === "delta" && typeof event.data?.text === "string") {
              text += event.data.text;
              setAnswer(text);
            }
          }
          if (!ac.signal.aborted) {
            setAiState("done");
            saveRecent(q);
            setRecent(readRecent());
          }
        } catch (error) {
          if (ac.signal.aborted) return;
          setAiState("error");
          setAiError(error instanceof Error ? error.message : "回答失败");
        }
      })();
    }, AI_WAIT_MS);
    return () => {
      window.clearTimeout(timer);
      ac.abort();
    };
  }, [query]);

  useEffect(() => {
    const button = inputRef.current?.closest(".sun-search-panel")?.querySelectorAll<HTMLButtonElement>(".sun-search-hits button")[active];
    button?.scrollIntoView?.({ block: "nearest" });
  }, [active, hits]);

  if (!open) return null;
  const shownHits = onePerDocument(hits);
  const linkColor = mintlifyPrimary();
function openInDoc(url: string, heading?: string) {
  const leaf = heading ? leafHeading(heading) : "";
  searchModal.close();
  // 等搜索层卸掉、焦点回到页面之后再滚，否则关面板会把滚动位置拉回去
  window.setTimeout(() => navigateInSite(url, undefined, leaf || undefined), 50);
}

  return (
    <div className="sun-search-backdrop" onMouseDown={() => searchModal.close()}>
      <div
        className="sun-search-panel"
        role="dialog"
        aria-label="搜索"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <div className="sun-search-bar">
          <input
            ref={inputRef}
            className="sun-search-input"
            value={query}
            placeholder="搜索文档"
            aria-label="搜索"
            onChange={(event) => setQuery(event.target.value)}
          />
          {query ? (
            <button type="button" className="sun-search-clear" onClick={() => setQuery("")}>
              清除
            </button>
          ) : null}
          <button type="button" className="sun-search-clear" onClick={() => searchModal.close()} aria-label="关闭">
            ×
          </button>
        </div>
        <div className="sun-search-body">
          {!query.trim() && recent.length > 0 ? (
            <section className="sun-search-recent">
              <h3>搜索历史</h3>
              {recent.map((item) => (
                <button key={item} type="button" onClick={() => setQuery(item)}>
                  {item}
                </button>
              ))}
            </section>
          ) : null}
          {query.trim() ? (
            <section className={answerOpen ? "sun-search-ai" : "sun-search-ai is-collapsed"}>
              <div className="sun-search-ai-head">
                <span className="sun-search-ai-label">{formatUsage(usage ?? undefined) ?? (aiState === "error" ? aiError : "正在根据文档整理答案")}</span>
              </div>
              <div className="sun-search-ai-body">
                {answer ? (
                  <div className="sun-search-answer">
                    <Rich text={answer} sources={sources} onOpen={(source) => openInDoc(source.url, source.heading)} />
                    {aiState === "run" ? <span className="sun-search-caret" /> : null}
                  </div>
                ) : null}
                {sources.length > 0 ? (
                  <ol className="sun-search-refs">
                    {sources.map((source) => (
                      <li key={`${source.n}-${source.path}`}>
                        <button
                          type="button"
                          style={{ color: linkColor }}
                          onClick={() => openInDoc(source.url, source.heading)}
                        >
                          {source.n}. {sourceLabel(source)}
                        </button>
                      </li>
                    ))}
                  </ol>
                ) : null}
              </div>
              {answer || sources.length > 0 ? (
                <button type="button" className="sun-search-fold" style={{ color: linkColor }} onClick={() => setAnswerOpen((value) => !value)}>
                  {answerOpen ? "收起" : "展开"}
                  <span aria-hidden="true">{answerOpen ? " ∧" : " ∨"}</span>
                </button>
              ) : null}
            </section>
          ) : null}
          {shownHits.length > 0 ? (
            <ul className="sun-search-hits">
              {shownHits.map((hit, index) => (
                <li key={hit.path}>
                  <button type="button" className={index === active ? "is-active" : ""} onMouseEnter={() => setActive(index)} onClick={() => openInDoc(hit.url, hit.heading)}>
                    <strong dangerouslySetInnerHTML={{ __html: highlight(resultTitle(hit.path), query) }} />
                    {hit.heading ? <span className="sun-search-anchor" dangerouslySetInnerHTML={{ __html: highlight(hit.heading, query) }} /> : null}
                    <p dangerouslySetInnerHTML={{ __html: highlight(hit.snippet, query) }} />
                  </button>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
        <div className="sun-search-footer">
          <span>↑↓ 切换</span>
          <span>Enter 打开</span>
          <span>Esc 关闭</span>
        </div>
      </div>
    </div>
  );
};
