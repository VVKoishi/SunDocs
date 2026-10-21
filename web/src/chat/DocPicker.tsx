import { CheckIcon, PlusIcon } from "lucide-react";
import { useEffect, useRef, useState, useSyncExternalStore, type FC } from "react";
import { cn } from "@/lib/utils";
import { MAX_REFERENCES, references } from "./references";

export const DOCS_URL = "/sun/docs";
const SEARCH_DELAY_MS = 200;

type Doc = { path: string; title: string; url: string };
type Status = "loading" | "ready" | "error";

/** 输入框左下角的 + ：搜索并选择要引用的文档（不限于当前页面），可以连续选多篇。 */
export const DocPicker: FC = () => {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [docs, setDocs] = useState<Doc[]>([]);
  const [status, setStatus] = useState<Status>("loading");
  const wrapper = useRef<HTMLDivElement>(null);
  const picked = useSyncExternalStore(references.subscribe, references.get);

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    setStatus("loading");
    const timer = setTimeout(async () => {
      try {
        const response = await fetch(`${DOCS_URL}?q=${encodeURIComponent(query)}`, { signal: controller.signal });
        const body = response.ok ? await response.json() : null;
        if (!Array.isArray(body?.docs)) throw new Error("bad response");
        setDocs(body.docs);
        setStatus("ready");
      } catch {
        if (!controller.signal.aborted) setStatus("error");
      }
    }, query ? SEARCH_DELAY_MS : 0);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [open, query]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: Event) => {
      if (!event.composedPath().includes(wrapper.current as EventTarget)) setOpen(false);
    };
    // 选择器打开时，焦点在哪里按 Esc 都只关选择器（捕获阶段先处理并 preventDefault，侧栏就不会跟着关）
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      setOpen(false);
    };
    document.addEventListener("pointerdown", onPointerDown);
    window.addEventListener("keydown", onKeyDown, true);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      window.removeEventListener("keydown", onKeyDown, true);
    };
  }, [open]);

  const toggle = (doc: Doc) => {
    if (picked.some((r) => r.url === doc.url)) references.remove(doc.url);
    else references.add({ url: doc.url, title: doc.title });
  };

  return (
    <div ref={wrapper} className="relative">
      <button
        type="button"
        aria-label="Add documents"
        title="Reference more documents"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="flex size-7 items-center justify-center rounded-full text-muted-foreground hover:bg-accent hover:text-foreground"
      >
        <PlusIcon className="size-4" />
      </button>
      {open && (
        <div className="absolute bottom-9 left-0 z-[70] flex w-72 flex-col gap-1 rounded-xl border bg-popover p-2 text-popover-foreground shadow-xl">
          <input
            autoFocus
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search documents..."
            aria-label="Search documents"
            className="w-full rounded-lg border bg-background px-2.5 py-1.5 text-sm outline-none focus:border-foreground/30"
          />
          <div role="listbox" aria-multiselectable="true" className="max-h-56 overflow-y-auto">
            {status === "error" && <p className="px-2 py-2 text-xs text-muted-foreground">Couldn't load documents</p>}
            {status === "ready" && docs.length === 0 && (
              <p className="px-2 py-2 text-xs text-muted-foreground">No matching documents</p>
            )}
            {docs.map((doc) => {
              const selected = picked.some((r) => r.url === doc.url);
              const full = !selected && picked.length >= MAX_REFERENCES;
              return (
                <button
                  key={doc.path}
                  type="button"
                  role="option"
                  aria-selected={selected}
                  disabled={full}
                  title={full ? `You can reference up to ${MAX_REFERENCES} documents` : doc.path}
                  onClick={() => toggle(doc)}
                  className={cn(
                    "flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-sm hover:bg-accent disabled:opacity-50",
                    selected && "bg-accent",
                  )}
                >
                  <span className="min-w-0 flex-1">
                    <span className="block truncate">{doc.title}</span>
                    <span className="block truncate text-xs text-muted-foreground">{doc.path}</span>
                  </span>
                  {selected && <CheckIcon className="size-4 shrink-0" />}
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
};
