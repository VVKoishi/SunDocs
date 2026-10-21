import { useEffect, useState, useSyncExternalStore, type FC } from "react";
import { mintlifyPrimary } from "../mintlify";
import { chatRuntime } from "./runtime";
import { suggestions } from "./suggestions";
import { useSidebar } from "./useSidebar";

/** 点击建议问题：直接作为问题发送（带上当前页面，和手动输入一样）。 */
export function askSuggestion(text: string): void {
  const composer = chatRuntime.get()?.thread.composer;
  if (!composer) return;
  composer.setText(text);
  composer.send();
}

const STAGGER_MS = 70;

/** 建议问题出现时的入场：整块高度从 0 展开（输入框平滑上移，不是一下子被顶上去），每一条再依次淡入上浮。 */
const Reveal: FC<{ items: string[] }> = ({ items }) => {
  const [entered, setEntered] = useState(false);
  useEffect(() => {
    const frame = requestAnimationFrame(() => setEntered(true));
    return () => cancelAnimationFrame(frame);
  }, []);
  return (
    <section
      aria-label="Suggestions"
      data-state={entered ? "entered" : "entering"}
      className="grid transition-[grid-template-rows,opacity] duration-300 ease-out motion-reduce:transition-none data-[state=entered]:grid-rows-[1fr] data-[state=entered]:opacity-100 data-[state=entering]:grid-rows-[0fr] data-[state=entering]:opacity-0"
    >
      <div className="min-h-0 overflow-hidden">
        <div className="flex flex-col gap-2 px-1 pb-1">
          <h3 className="sun-rise text-sm text-foreground">
            Suggestions
          </h3>
          <ul className="flex flex-col gap-1">
            {items.map((item, index) => (
              <li
                key={item}
                className="sun-rise"
                style={{ animationDelay: `${(index + 1) * STAGGER_MS}ms` }}
              >
                <button
                  type="button"
                  onClick={() => askSuggestion(item)}
                  className="w-full rounded-md py-1 text-left text-sm hover:underline"
                  style={{ color: mintlifyPrimary() }}
                >
                  {item}
                </button>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
};

/** 新对话页输入框上方的建议问题；生成成功后才显示。 */
export const Suggestions: FC = () => {
  const { page, pageDismissed } = useSidebar();
  const state = useSyncExternalStore(suggestions.subscribe, suggestions.get);

  useEffect(() => {
    if (!pageDismissed) suggestions.load(page.path);
  }, [page.path, pageDismissed]);

  if (pageDismissed || state.status !== "ready" || state.path !== page.path || state.items.length === 0) return null;
  // 换页后建议内容变了就重新入场
  return <Reveal key={`${state.path}:${state.items.join("|")}`} items={state.items} />;
};
