import { SparklesIcon } from "lucide-react";
import { useEffect, useState, type FC } from "react";
import { findContentRoot } from "@/mintlify";
import { selectionQuote, type SelectionQuote } from "./selection";

const DEBOUNCE_MS = 150;
const OFFSET = 8;
const BUTTON_HEIGHT = 32;

export const SelectionButton: FC<{ onAsk: (quote: string) => void }> = ({ onAsk }) => {
  const [quote, setQuote] = useState<SelectionQuote | null>(null);

  useEffect(() => {
    let timer: number | undefined;
    const onChange = () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => setQuote(selectionQuote(window.getSelection(), findContentRoot())), DEBOUNCE_MS);
    };
    const hide = () => setQuote(null);
    document.addEventListener("selectionchange", onChange);
    window.addEventListener("scroll", hide, true);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("selectionchange", onChange);
      window.removeEventListener("scroll", hide, true);
    };
  }, []);

  if (!quote) return null;
  const { rect } = quote;
  const above = rect.top - BUTTON_HEIGHT - OFFSET;
  const top = above >= 0 ? above : rect.bottom + OFFSET;
  const left = Math.min(Math.max(rect.left + rect.width / 2, 48), window.innerWidth - 48);

  return (
    <button
      type="button"
      aria-label="Ask AI"
      onMouseDown={(event) => event.preventDefault()}
      onClick={() => {
        onAsk(quote.text);
        window.getSelection()?.removeAllRanges();
        setQuote(null);
      }}
      className="fixed z-[61] inline-flex h-8 -translate-x-1/2 items-center gap-1.5 rounded-full border bg-background px-3 text-xs whitespace-nowrap text-foreground shadow-lg transition-colors hover:bg-accent"
      style={{ top, left }}
    >
      <SparklesIcon className="size-3.5" />
      Ask AI
    </button>
  );
};
