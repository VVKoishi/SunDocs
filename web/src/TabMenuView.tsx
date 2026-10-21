import { useEffect, useRef, useState, type FC } from "react";
import { cn } from "@/lib/utils";
import { navigateInSite } from "./chat/navigate";
import { onRouteChange } from "./mintlify";
import { activeItem, loadNav, menuFor, setTabOpen, tabElementOf, type NavTab } from "./tabMenu";

const CLOSE_DELAY_MS = 180;

type Open = { tab: NavTab; left: number; top: number };

/** 鼠标移到有多个目录的顶部标签页上时，弹出目录预览；点其中一项直达该目录的第一篇文档。 */
export const TabMenu: FC = () => {
  const [open, setOpen] = useState<Open | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const tabEl = useRef<HTMLElement | null>(null);
  const pending = useRef<HTMLElement | null>(null);

  const cancelClose = () => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
  };
  const close = () => {
    cancelClose();
    setTabOpen(tabEl.current, false);
    tabEl.current = null;
    setOpen(null);
  };
  const scheduleClose = () => {
    cancelClose();
    timer.current = setTimeout(close, CLOSE_DELAY_MS);
  };

  useEffect(() => {
    const onOver = (event: MouseEvent) => {
      const el = tabElementOf(event.target);
      if (!el) return;
      cancelClose();
      pending.current = el;
      if (tabEl.current === el) return;
      void loadNav().then((tabs) => {
        if (pending.current !== el) return; // 数据回来前鼠标已经移开
        const tab = menuFor(tabs, el);
        if (!tab) return;
        setTabOpen(tabEl.current, false);
        tabEl.current = el;
        setTabOpen(el, true);
        const rect = el.getBoundingClientRect();
        setOpen({ tab, left: rect.left, top: rect.bottom });
      });
    };
    const onOut = (event: MouseEvent) => {
      if (!tabElementOf(event.target)) return;
      pending.current = null;
      if (tabEl.current) scheduleClose();
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") close();
    };
    document.addEventListener("mouseover", onOver);
    document.addEventListener("mouseout", onOut);
    window.addEventListener("keydown", onKey);
    window.addEventListener("scroll", close, true);
    const offRoute = onRouteChange(close);
    return () => {
      document.removeEventListener("mouseover", onOver);
      document.removeEventListener("mouseout", onOut);
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("scroll", close, true);
      offRoute();
      cancelClose();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (!open) return null;
  const current = activeItem(open.tab.items, location.pathname);
  const maxLeft = Math.max(8, window.innerWidth - 8 - 440);
  return (
    <div
      role="menu"
      aria-label={open.tab.tab}
      onMouseEnter={cancelClose}
      onMouseLeave={scheduleClose}
      className="fixed z-[61] pt-1"
      style={{ left: Math.min(open.left - 8, maxLeft), top: open.top - 2 }}
    >
      <div className="grid max-h-[70vh] w-max max-w-[calc(100vw-16px)] min-w-[320px] grid-cols-1 gap-x-2 gap-y-1 overflow-y-auto rounded-2xl border bg-background p-2 shadow-xl sm:grid-cols-2">
        {open.tab.items.map((item) => (
          <button
            key={item.name}
            type="button"
            role="menuitem"
            title={item.name}
            onClick={() => {
              close();
              navigateInSite(item.href);
            }}
            className={cn(
              "flex min-w-0 max-w-[280px] flex-col items-start rounded-xl px-3 py-2 text-left hover:bg-accent",
              item === current && "bg-accent",
            )}
          >
            <span className="w-full truncate text-sm font-semibold text-foreground">{item.name}</span>
            <span className="w-full truncate text-sm text-muted-foreground">{item.description}</span>
          </button>
        ))}
      </div>
    </div>
  );
};
